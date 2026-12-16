"""Lancement de ffmpeg — un seul point de passage, **stderr compris**.

Trois diagnostics terrain ont buté sur le même angle mort : `subprocess.run(...,
check=True, capture_output=True)` lève une `CalledProcessError` qui ne porte que la
commande et le code de sortie, et tous les appelants journalisent `exc`. Le message
de ffmpeg — la seule chose qui dise ce qu'il reproche — était donc systématiquement
perdu :

- **2026-09-02**, `exit 8` : muxer `segment` absent du ffmpeg embarqué, CR d'une
  réunion de 1 h 52 perdu (docs/42 §10.4). Rien dans « 8 » ne suggère un composant
  manquant ; ffmpeg disait « Unrecognized option ».
- **2026-09-07**, `exit 244` : expression `aselect` trop imbriquée (docs/42 §10.2).
  244 n'est documenté nulle part — c'est `AVERROR(ENOMEM)` rendu en octet non signé,
  et il a fallu rejouer la commande à la main pour lire « Cannot allocate memory ».

D'où ce module : les codes de sortie de ffmpeg sont des `AVERROR` négatifs repliés
sur un octet, ils ne se lisent pas ; le texte, lui, se lit. Le résumé est borné parce
que ffmpeg réémet l'expression de filtre fautive dans son message (3 ko mesurés),
alors que l'information tient dans les dernières lignes.
"""
from __future__ import annotations

import subprocess
import tempfile
import threading
import unicodedata
from typing import Callable, Iterable

#: Nombre de lignes de stderr conservées (les dernières : ffmpeg y met son verdict).
MAX_LIGNES_STDERR = 5
#: Longueur au-delà de laquelle une ligne — ou un argument de la commande — est tronquée.
MAX_CAR_LIGNE = 200


class ErreurFfmpeg(RuntimeError):
    """Échec d'une commande ffmpeg, avec le résumé de stderr dans le message."""


def abreger(texte: str) -> str:
    """Tronque `texte` en annonçant ce qui a été retiré."""
    if len(texte) <= MAX_CAR_LIGNE:
        return texte
    return f"{texte[:MAX_CAR_LIGNE]}… (+{len(texte) - MAX_CAR_LIGNE} car.)"


def resumer_stderr(flux: bytes | str | None) -> str:
    """Dernières lignes de stderr, chacune tronquée — journalisables telles quelles."""
    if not flux:
        return "aucune sortie d'erreur"
    texte = flux.decode("utf-8", "replace") if isinstance(flux, bytes) else flux
    lignes = [ligne.strip() for ligne in texte.splitlines() if ligne.strip()]
    if not lignes:
        return "aucune sortie d'erreur"
    return " | ".join(abreger(ligne) for ligne in lignes[-MAX_LIGNES_STDERR:])


def executer(exe: str, *args: str) -> None:
    """Lance `exe` avec `args` et lève `ErreurFfmpeg` en cas d'échec.

    Aucun argument implicite : chaque appelant garde la maîtrise de sa commande
    (`-y`, `-loglevel`…), qui reste ainsi reproductible telle qu'elle apparaît dans
    le message d'erreur."""
    commande = [exe, *args]
    try:
        subprocess.run(
            commande,
            check=True, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.CalledProcessError as exc:
        raise ErreurFfmpeg(
            f"ffmpeg code {exc.returncode} : {resumer_stderr(exc.stderr)}"
            f" — commande : {' '.join(abreger(a) for a in commande)}"
        ) from exc


# ── Commande longue : suivie et annulable (import d'un fichier audio, #24) ──────

#: Fin de stderr conservée en mémoire : un fichier abîmé peut produire une ligne
#: d'erreur par trame décodée.
_MAX_STDERR = 256 * 1024


class OperationAnnulee(Exception):
    """L'utilisateur a renoncé (ou l'app se ferme) : ce n'est pas un échec."""


class Annulation:
    """Jeton partagé entre le thread qui convertit et celui qui peut renoncer.

    `demander()` tue ffmpeg immédiatement — l'attente d'une ligne de progression ne
    suffirait pas, ffmpeg peut rester muet sur un disque réseau qui ne répond plus.
    `clore()` ferme la porte : après lui il est trop tard pour annuler, ce qui évite
    qu'un « Annuler » cliqué à la dernière milliseconde laisse croire à un import
    abandonné alors qu'il est fait."""

    def __init__(self) -> None:
        self._verrou = threading.Lock()
        self._demandee = False
        self._close = False
        self._processus: subprocess.Popen | None = None

    @property
    def demandee(self) -> bool:
        with self._verrou:
            return self._demandee

    def demander(self) -> bool:
        """Annule et rend True — ou False s'il est trop tard (`clore()` déjà passé)."""
        with self._verrou:
            if self._close:
                return False
            self._demandee = True
            if self._processus is not None:
                self._processus.kill()
            return True

    def clore(self) -> bool:
        """Fin de la période annulable. False si l'annulation a été demandée avant."""
        with self._verrou:
            if self._demandee:
                return False
            self._close = True
            return True

    def _suivre(self, processus: subprocess.Popen | None) -> None:
        with self._verrou:
            self._processus = processus
            if processus is not None and self._demandee:
                processus.kill()


def masquer(texte: str, secrets: Iterable[str]) -> str:
    """Remplace chaque secret par « <fichier> ». Les deux formes Unicode sont
    cherchées : macOS rend des noms décomposés (« e » + accent)."""
    formes = {unicodedata.normalize(f, secret)
              for secret in secrets if secret for f in ("NFC", "NFD")}
    for forme in sorted(formes, key=len, reverse=True):
        texte = texte.replace(forme, "<fichier>")
    return texte


def _lancer(commande: list[str], annulation: Annulation,
            sur_ligne: Callable[[str], None] | None = None) -> tuple[int, str]:
    """(code de sortie, stderr). Lève `OperationAnnulee` si `annulation` a été demandée.

    stderr va dans un fichier temporaire : un `PIPE` que personne ne lit se remplit et
    bloque ffmpeg pour toujours."""
    if annulation.demandee:
        raise OperationAnnulee
    with tempfile.TemporaryFile() as erreurs:
        processus = subprocess.Popen(
            commande, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=erreurs,
            encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        annulation._suivre(processus)
        try:
            for ligne in processus.stdout:
                if sur_ligne is not None:
                    sur_ligne(ligne.strip())
            code = processus.wait()
        finally:
            annulation._suivre(None)
            if processus.poll() is None:     # `sur_ligne` a levé
                processus.kill()
                processus.wait()
            processus.stdout.close()
        if annulation.demandee:
            raise OperationAnnulee
        taille = erreurs.seek(0, 2)
        erreurs.seek(max(0, taille - _MAX_STDERR))
        return code, erreurs.read().decode("utf-8", "replace")


def executer_suivi(exe: str, *args: str, annulation: Annulation,
                   sur_ligne: Callable[[str], None] | None = None,
                   secrets: Iterable[str] = ()) -> None:
    """Comme `executer`, pour une commande longue : chaque ligne de stdout est passée à
    `sur_ligne` (`-progress pipe:1`) et `annulation` peut tuer ffmpeg à tout moment.

    `secrets` : textes masqués dans l'`ErreurFfmpeg` — le nom d'un fichier importé peut
    contenir un nom de client, et ce message part au journal."""
    commande = [exe, *args]
    code, stderr = _lancer(commande, annulation, sur_ligne)
    if code != 0:
        secrets = tuple(secrets)
        raise ErreurFfmpeg(
            f"ffmpeg code {code} : {resumer_stderr(masquer(stderr, secrets))}"
            f" — commande : {' '.join(abreger(masquer(a, secrets)) for a in commande)}")


def lire_entete(exe: str, source: str, *, annulation: Annulation) -> str:
    """Description d'un fichier (durée, flux, métadonnées) telle que ffmpeg l'écrit sur
    stderr. `ffprobe` n'est pas embarqué. Le code de sortie est **ignoré** : sans fichier
    de sortie, cette commande finit toujours en erreur."""
    _code, stderr = _lancer([exe, "-hide_banner", "-nostdin", "-i", source], annulation)
    return stderr
