"""Arrêt robuste des QThread — traite le timeout de wait() au lieu de l'ignorer.

Stratégie en 3 temps (docs/26) :
1. quit() + wait(timeout)                          → cas nominal
2. si échec et `debloquer` fourni : l'appeler      → tue ce qui bloque le thread
   (ex. MoteurTranscription.terminer) puis re-wait
3. si toujours vivant : dé-parenter le thread et le fuir volontairement
   (référence module) — un leak à l'exit vaut mieux qu'un SIGABRT.
   La référence ne suffit pas à la sortie : Python détruit aussi les objets des modules,
   donc le QThread en marche. `sortir()` termine alors le process sans finalisation.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from typing import Callable, NoReturn

from PySide6.QtCore import QThread

logger = logging.getLogger(__name__)

# Threads abandonnés (étape 3) — la référence les garde vivants côté Python pour que
# Shiboken ne détruise jamais un QThread qui tourne encore. Jamais purgé : par
# construction on n'arrive ici qu'à l'arrêt de l'app ou sur un worker gelé.
_threads_fuites: list[tuple] = []

# QThread SANS parent Qt, vivants tant qu'ils tournent (protégés via proteger_thread).
_threads_vivants: list[tuple] = []


def arreter_thread(
    thread: QThread | None,
    timeout_ms: int,
    debloquer: Callable[[], None] | None = None,
    timeout_deblocage_ms: int = 5_000,
    garder: tuple = (),
) -> bool:
    """Arrête `thread` proprement ; True si le thread est fini au retour.

    `garder` : objets à maintenir vivants avec le thread s'il est fui (typiquement
    le worker qui a été moveToThread() — sinon son wrapper Python peut être GC'd
    et son C++ détruit pendant que le thread l'exécute → SIGSEGV).
    """
    if thread is None:
        return True
    # On ne teste PAS `isRunning()` avant d'attendre : `QThread::isRunning()` repasse
    # à False dès que `run()` retourne, AVANT que `QThreadPrivate::finish()` ait fini
    # de vider ses DeferredDelete (destruction du worker `deleteLater()` — côté thread
    # worker, donc appel Shiboken/Python). Sauter le `wait()` dans cette fenêtre laisse
    # le thread principal repartir pendant que le thread worker touche encore Shiboken
    # → SIGSEGV concurrent. `quit()+wait()` sur un thread déjà terminé est un no-op
    # instantané ; en pleine fenêtre de finalisation, il bloque jusqu'au vrai bout.
    thread.quit()
    if thread.wait(timeout_ms):
        return True
    if debloquer is not None:
        logger.warning("Thread toujours vivant après %d ms — déblocage forcé", timeout_ms)
        try:
            debloquer()
        except Exception:
            logger.exception("Échec du déblocage forcé")
        if thread.wait(timeout_deblocage_ms):
            return True
    logger.error(
        "Thread impossible à arrêter — fuite volontaire (leak > SIGABRT, docs/26)")
    thread.setParent(None)
    _threads_fuites.append((thread, garder))
    return False


def proteger_thread(thread: QThread, *garder: object) -> None:
    """Enregistre (thread, worker…) dans un registre module tant que le thread
    tourne — pour les QThread SANS parent Qt : le registre remplace le parent
    comme garantie de survie des wrappers Python. Auto-retiré sur `finished`.

    À appeler depuis le thread principal. Le worker est alors détruit là aussi, une fois
    le thread réellement fini : ne JAMAIS ajouter `thread.finished.connect(
    worker.deleteLater)`, qui le détruit dans le thread mourant — il y attend le GIL en
    tenant un verrou interne de Qt, et l'app se fige si l'UI attend ce verrou (mesuré le
    2026-12-16, cf. `core/reunion.py`)."""
    entree = (thread, garder)
    _threads_vivants.append(entree)
    # La lambda ne capture qu'un identifiant : elle vit aussi longtemps que `thread`, donc
    # capturer l'entrée formait un cycle à travers Qt, que le GC ne voit pas — plus rien
    # n'était libéré. `thread` (thread principal) en est le contexte : elle s'y exécute.
    cle = id(entree)
    thread.finished.connect(lambda: _retirer(cle))


def _retirer(cle: int) -> None:
    for i, entree in enumerate(_threads_vivants):
        if id(entree) == cle:
            # `finished` précède de peu la fin réelle du thread.
            entree[0].wait()
            del _threads_vivants[i]
            return


def arreter_threads_proteges(timeout_ms: int = 1_000) -> None:
    """À la fermeture : arrête les threads de `proteger_thread` encore en vol (test de
    connexion, téléchargement d'un modèle…), que personne d'autre n'attend. `timeout_ms`
    est le budget TOTAL : un serveur muet peut retenir une requête Mistral 10 minutes,
    la sortie n'attend pas sa réponse (cf. `sortir`)."""
    fin = time.monotonic() + timeout_ms / 1000
    deja_fuis = {id(thread) for thread, _garder in _threads_fuites}
    for thread, garder in list(_threads_vivants):
        if id(thread) not in deja_fuis:
            reste_ms = max(0, int((fin - time.monotonic()) * 1000))
            arreter_thread(thread, reste_ms, garder=garder)


def sortir(code: int) -> NoReturn:
    """Fin du process, tous les arrêts propres étant faits. Si un thread tourne encore,
    la finalisation de Python détruirait son QThread → « Destroyed while thread is still
    running », SIGABRT : on sort sans elle, journal vidé."""
    if any(thread.isRunning() for thread, _garder in _threads_fuites + _threads_vivants):
        logger.warning("Sortie avec un traitement encore en vol — sans finalisation")
        logging.shutdown()
        for flux in (sys.stdout, sys.stderr):
            try:
                flux.flush()
            except Exception:  # noqa: BLE001 — flux absent (app figée sans console)
                pass
        os._exit(code)
    sys.exit(code)
