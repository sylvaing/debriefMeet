"""Assistant guidé d'activation de la diarization (modèle pyannote gated).

Cinq étapes : créer un compte Hugging Face → accepter la licence du modèle → créer un
token (read) → coller le token → télécharger. Le token est utilisé **à la volée** au
téléchargement puis **oublié** (jamais stocké). Cf. docs/13-diarization-onboarding.md.

Construit sur le gabarit commun des assistants (`ui/assistant_etape.py`, docs/54
§4.15) ; libellés de la maquette `Assistants` (« reconnaissance des locuteurs »).
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtWidgets import QWidget

from debrief_meet.core.arret_threads import proteger_thread
from debrief_meet.ui.assistant_etape import Champ, CorpsAssistant, Etape, FenetreAssistant

logger = logging.getLogger(__name__)

URL_COMPTE = "https://huggingface.co/join"
URL_LICENCE = "https://huggingface.co/pyannote/speaker-diarization-community-1"
URL_TOKEN = "https://huggingface.co/settings/tokens"

TITRE = "Activer la reconnaissance des locuteurs"

# Index des étapes.
_PAGE_TOKEN = 3
_PAGE_FIN = 4
_PAGE_TELECHARGEMENT = _PAGE_FIN   # nom historique (l'ancienne page d'attente)


class _WorkerTelechargement(QObject):
    """Lance `diarization.telecharger(token)` dans un QThread. Ne lève jamais."""

    fini = Signal()
    echec = Signal(str)

    def __init__(self, token: str) -> None:
        super().__init__()
        self._token = token

    @Slot()
    def executer(self) -> None:
        try:
            from debrief_meet.core import diarization
            diarization.telecharger(self._token)
            self.fini.emit()
        except Exception as exc:  # noqa: BLE001 — message déjà destiné à l'utilisateur
            self.echec.emit(str(exc))


def _etapes() -> list[Etape]:
    return [
        Etape("1. Créer un compte Hugging Face",
              "La reconnaissance des locuteurs (« qui a parlé ») utilise un modèle gratuit "
              "hébergé sur Hugging Face. Créez un compte si vous n'en avez pas.",
              illustration="diar_etape_1.svg", lien=("Créer un compte", URL_COMPTE)),
        Etape("2. Accepter la licence du modèle",
              "Ouvrez la page du modèle et cliquez « Agree and access repository » "
              "(gratuit).",
              illustration="diar_etape_2.svg", lien=("Ouvrir la page du modèle", URL_LICENCE)),
        Etape("3. Créer un jeton d'accès",
              "Créez un token de type « Read ». Il sert uniquement à télécharger le modèle.",
              illustration="diar_etape_3.svg", lien=("Ouvrir mes tokens", URL_TOKEN)),
        Etape("4. Coller le token",
              illustration="diar_etape_4.svg",
              champs=(Champ("token", "Token Hugging Face", "hf_…",
                            aide="Utilisé une fois pour télécharger, jamais enregistré.",
                            secret=True),),
              action="Vérifier et télécharger",
              attente="Téléchargement du modèle… (une seule fois, environ une minute)"),
        Etape("Locuteurs activés",
              "Le modèle est téléchargé : « Identifier les locuteurs » est disponible sur "
              "chaque réunion.",
              illustration="diar_etape_5.svg", fin=True),
    ]


class CorpsAssistantDiarization(CorpsAssistant):
    """Le token est utilisé **à la volée** au téléchargement puis oublié."""

    def __init__(self, parent: QWidget | None = None, *, libelle_annuler: str = "Annuler") -> None:
        super().__init__(TITRE, _etapes(), parent, libelle_annuler=libelle_annuler)
        self._thread: QThread | None = None
        self._worker: _WorkerTelechargement | None = None
        # Pré-remplissage confort si un token existe déjà (env/cache) — jamais réécrit.
        try:
            from debrief_meet.core import diarization
            tok = diarization._token_hf()
            if tok:
                self.champ("token").setText(tok)
        except Exception:
            pass

    @property
    def _champ_token(self):
        return self.champ("token")

    @property
    def _illustration_fin(self):
        return self._illustrations[_PAGE_FIN]

    def _verifier(self, valeurs: dict[str, str]) -> str | None:
        return None if valeurs["token"] else "Collez le token créé à l'étape 3."

    def _tester(self, valeurs: dict[str, str]) -> None:
        self._thread = QThread()                 # PAS de parent : la destruction de
        self._worker = _WorkerTelechargement(valeurs["token"])
        proteger_thread(self._thread, self._worker)  # l'assistant ne tue plus le thread
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.executer)
        self._worker.fini.connect(self._thread.quit)
        self._worker.echec.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        # Slots de `self` (thread principal) → GUI jamais touchée depuis le worker.
        self._worker.fini.connect(self._test_reussi)
        self._worker.echec.connect(self._test_echoue)
        self._thread.start()


class AssistantDiarization(FenetreAssistant):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(CorpsAssistantDiarization(), parent, TITRE)
