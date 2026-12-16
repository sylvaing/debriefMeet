from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.fakes.adapters import (
    DemarrageAutoFake,
    MicroFake,
    MoteurFake,
    PressePapiersFake,
    RaccourcisFake,
    SystemeFake,
)


def pytest_sessionfinish(session):
    """Vide le presse-papiers offscreen tant que l'interpréteur est vivant.

    Le plugin Qt « offscreen » garde le contenu du presse-papiers dans une variable
    statique de QtGui, détruite par `exit()` APRÈS la finalisation de Python. Si ce
    contenu est un `QMimeData` créé côté Python (`copier_fichier`, `copier_riche`),
    son destructeur touche un objet Python disparu : SIGSEGV après le rapport, donc
    code 139 malgré des tests tous verts. Un texte posé par `setText` est un objet
    purement C++, sans danger — seul compte le DERNIER contenu posé.

    Limité à « offscreen » : sur une vraie plateforme, ce serait vider le
    presse-papiers de l'utilisateur.
    """
    qtgui = sys.modules.get("PySide6.QtGui")  # pas d'import de Qt si aucun test n'en use
    if qtgui is None or qtgui.QGuiApplication.instance() is None:
        return
    if qtgui.QGuiApplication.platformName() == "offscreen":
        qtgui.QGuiApplication.clipboard().clear()


@pytest.fixture(scope="session")
def qapp(qapp):
    """`qapp` de pytest-qt, avec les polices de l'app sous Windows « offscreen ».

    Ce plugin n'y voit aucune police : Qt mesure alors chaque caractère comme un carré
    de la taille de la police (29 caractères en 10 px = 290 px au lieu d'environ 130),
    et tout test de mise en page échoue sans que l'app soit en cause. On charge donc
    IBM Plex, comme l'app au démarrage.
    """
    if sys.platform == "win32" and qapp.platformName() == "offscreen":
        from debrief_meet.ui.polices import charger_polices

        charger_polices(qapp)
    return qapp


def _forcer_mode(monkeypatch, valeur: str) -> None:
    """Épingle le mode de transcription (docs/45) directement sur l'état module.

    `monkeypatch.setattr` (auto-restauré) et non `initialiser()` : pas de dépendance à
    l'env ni à une config, pas d'`importlib.reload` — dangereux avec Qt (docs/26).
    """
    from debrief_meet.core import mode_transcription

    monkeypatch.setattr(mode_transcription, "_mode", valeur)


@pytest.fixture
def sounddevice_dispo():
    """Module `sounddevice` importé, ou test sauté si PortAudio ne s'initialise pas.

    `pytest.importorskip` ne suffit PAS : sur une machine sans serveur audio (le
    conteneur LXC de build, docs/49 §6.2), l'import lui-même lève une
    `sounddevice.PortAudioError` (« PulseAudio_Initialize: Can't connect to server »)
    — pas une `ImportError`. Les tests concernés ne testent de toute façon que de la
    logique au-dessus de `query_devices`, qu'ils bouchonnent ; ils tournent en entier
    sur le Mac et la VM Windows.

    L'application, elle, n'a pas besoin de cette garde : tous ses imports de
    `sounddevice` sont paresseux et `CaptureMicroSounddevice.disponible()` attrape
    déjà `Exception` — un poste dont le démon audio n'est pas encore levé (démarrage
    auto en début de session) obtient False, pas un crash.
    """
    try:
        import sounddevice as sd
    except Exception as exc:  # noqa: BLE001 — PortAudioError n'est pas une ImportError
        pytest.skip(f"sounddevice indisponible sur cette machine : {exc}")
    return sd


@pytest.fixture
def mode_local(monkeypatch):
    """Épingle le mode local — pour les tests dont le SUJET est une fonctionnalité
    absente en distant (moteur local, diarization)."""
    _forcer_mode(monkeypatch, "local")


@pytest.fixture
def mode_distant(monkeypatch):
    """Mode distant pour la durée du test. Les vues lisent le mode à leur
    CONSTRUCTION — construire le widget dans le test, après cette fixture."""
    _forcer_mode(monkeypatch, "distant")


@pytest.fixture(autouse=True)
def _mode_par_defaut(request):
    """Épingle « local » pour toute la suite, sauf pour les tests qui demandent
    `mode_distant`.

    Le défaut runtime est « distant » (docs/45) : sans cet épinglage global, tout
    module construisant des widgets gatés basculerait silencieusement en comportement
    distant. « local » reproduit l'ancien défaut (« complete ») sous lequel la suite a
    été écrite. Les tests restent déterministes quel que soit `DEBRIEFMEET_MODE`
    (override réservé à `make run`) ; le comportement distant est couvert par les
    tests `mode_distant` explicites.
    """
    if "mode_distant" not in request.fixturenames:
        request.getfixturevalue("mode_local")


@pytest.fixture(autouse=True)
def _arret_propre_orchestrateurs(monkeypatch):
    """Joint les QThread des orchestrateurs avant le GC de fin de test.

    Problème : un orchestrateur créé en variable locale d'un test est
    garbage-collecté dès que la fonction retourne. S'il a un QThread de
    transcription encore en cours (thread.quit() est asynchrone), Qt détruit
    ce thread enfant pendant qu'il tourne → « QThread: Destroyed while thread
    is still running » → abort de l'interpréteur (flakiness ~50 %).

    Correctif : on patche le __init__ de l'orchestrateur (Réunion — seul depuis le
    retrait de la Dictée et du Journal, docs/54 §5) pour les
    enregistrer à leur création. La liste les maintient en vie jusqu'au
    teardown, où terminer() joint proprement chaque thread. En production ce
    rôle est tenu par aboutToQuit → terminer().
    """
    # Import direct, sans repli sur ImportError : un import cassé ici désactivait
    # silencieusement ce garde-fou pour TOUTE la suite (c'est ce qu'aurait fait le
    # retrait de core/dictee.py et core/journal.py sous l'ancien try/except).
    from debrief_meet.core.reunion import OrchestrateurReunion

    instances: list = []

    def _enregistreur(cls):
        original = cls.__init__

        def _init(self, *args, **kwargs):
            original(self, *args, **kwargs)
            instances.append(self)

        return _init

    monkeypatch.setattr(OrchestrateurReunion, "__init__", _enregistreur(OrchestrateurReunion))

    yield

    for orch in instances:
        try:
            orch.terminer()
        except Exception:
            pass


@pytest.fixture
def moteur_fake():
    return MoteurFake()


@pytest.fixture
def micro_fake():
    return MicroFake()


@pytest.fixture
def systeme_fake():
    return SystemeFake()


@pytest.fixture
def presse_papiers_fake():
    return PressePapiersFake()


@pytest.fixture
def demarrage_auto_fake():
    return DemarrageAutoFake()


@pytest.fixture
def raccourcis_fake():
    return RaccourcisFake()


@pytest.fixture
def config_tmp(tmp_path):
    """Config pointant vers un répertoire temporaire."""
    from debrief_meet.core.config import Config
    chemin = tmp_path / "config.json"
    cfg = Config(chemin=chemin)
    return cfg


@pytest.fixture
def config_tmp_avec_fichier(tmp_path):
    """Config avec un fichier JSON pré-existant."""
    def _creer(donnees: dict) -> "Config":
        from debrief_meet.core.config import Config
        chemin = tmp_path / "config.json"
        chemin.write_text(json.dumps(donnees), encoding="utf-8")
        cfg = Config(chemin=chemin)
        cfg.charger()
        return cfg
    return _creer
