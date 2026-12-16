"""Mini-didacticiel « obtenir une clé API Mistral » (docs/42 §9.4, docs/54 §4.15).

Guide un utilisateur non technique de « je n'ai rien » à « ma clé est saisie et
testée ». Pas d'ordre de grandeur de coût (règle transverse, docs/42 §11) — seulement
la confidentialité (serveurs européens).

Construit sur le gabarit commun (`ui/assistant_etape.py`) : `CorpsAssistantMistral`
est le contenu (intégrable dans la carte de bienvenue), `AssistantMistral` l'overlay
seul (Préférences, « Générer le CR » sans clé, « Corriger la clé »).
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Slot
from PySide6.QtWidgets import QWidget

from debrief_meet.core.arret_threads import proteger_thread
from debrief_meet.core.config import Config
from debrief_meet.ui.assistant_etape import Champ, CorpsAssistant, Etape, FenetreAssistant
from debrief_meet.ui.testeur_connexion_mistral import TesteurConnexionMistral

URL_COMPTE = "https://console.mistral.ai"
URL_CLES = "https://console.mistral.ai/api-keys"

TITRE = "Activer Mistral"

# Index des étapes.
_PAGE_CLE = 2
_PAGE_FIN = 3
ETAPE_CLE = _PAGE_CLE   # « 3. Coller la clé » — public : la vue y ouvre l'assistant


def _etapes() -> list[Etape]:
    return [
        Etape("1. Créer un compte Mistral",
              "debriefMeet génère les comptes-rendus via l'API Mistral (serveurs "
              "européens). Créez un compte si vous n'en avez pas.",
              illustration="mistral_etape_1.svg", lien=("Créer un compte", URL_COMPTE)),
        Etape("2. Générer une clé API",
              "Ouvrez la page des clés API, cliquez « Create new key », donnez-lui un "
              "nom puis copiez la clé — elle ne s'affiche qu'une seule fois.",
              illustration="mistral_etape_2.svg", lien=("Ouvrir mes clés API", URL_CLES)),
        Etape("3. Coller la clé",
              illustration="mistral_etape_3.svg",
              champs=(Champ("cle", "Clé API Mistral", "Collez la clé de l'étape 2",
                            secret=True),),
              action="Vérifier et enregistrer", attente="Test de la connexion…"),
        Etape("Connexion réussie", "Transcription et comptes-rendus sont disponibles.",
              illustration="mistral_etape_4.svg", fin=True),
    ]


class CorpsAssistantMistral(CorpsAssistant):
    def __init__(self, config: Config, parent: QWidget | None = None, *, etape: int = 0,
                 libelle_annuler: str = "Annuler") -> None:
        super().__init__(TITRE, _etapes(), parent, etape=etape,
                         libelle_annuler=libelle_annuler)
        self._config = config
        self._thread: QThread | None = None
        self._testeur: TesteurConnexionMistral | None = None
        self._cle_en_test = ""
        cle_existante = config.get("mistral_cle_api")
        if cle_existante:
            self.champ("cle").setText(cle_existante)

    @property
    def _champ_cle(self):
        return self.champ("cle")

    @property
    def _illustration_fin(self):
        return self._illustrations[_PAGE_FIN]

    def _verifier(self, valeurs: dict[str, str]) -> str | None:
        return None if valeurs["cle"] else "Collez la clé API créée à l'étape 2."

    def _tester(self, valeurs: dict[str, str]) -> None:
        cle = self._cle_en_test = valeurs["cle"]
        self._thread = QThread()
        self._testeur = TesteurConnexionMistral(self._config.get("mistral_base_url"), cle)
        proteger_thread(self._thread, self._testeur)
        self._testeur.moveToThread(self._thread)
        self._thread.started.connect(self._testeur.executer)
        self._testeur.reussi.connect(self._thread.quit)
        self._testeur.echec.connect(self._thread.quit)
        # Une méthode, pas une lambda : sans QObject destinataire, la lambda s'exécutait
        # dans le thread du testeur (widgets et config touchés hors du thread principal).
        self._testeur.reussi.connect(self._sur_cle_acceptee)
        self._testeur.echec.connect(self._sur_echec)
        self._thread.start()

    @Slot(str)
    def _sur_cle_acceptee(self, _message: str) -> None:
        self._sur_succes(self._cle_en_test)

    def _sur_succes(self, cle: str) -> None:
        if self.abandonne():
            return              # assistant fermé pendant le test : rien n'est enregistré
        self._config.set("mistral_cle_api", cle)
        self._config.sauvegarder()
        # `_succes` n'est posé qu'APRÈS la persistance (dans `_test_reussi`) : il
        # signifie « tout est appliqué », pas « le réseau a répondu » (flake VM du
        # 2026-07-30).
        self._test_reussi()

    @Slot(str)
    def _sur_echec(self, message: str) -> None:
        if self.abandonne():
            return
        self._test_echoue(message)


class AssistantMistral(FenetreAssistant):
    def __init__(self, config: Config, parent: QWidget | None = None, *, etape: int = 0) -> None:
        """`etape` : page d'ouverture — `ETAPE_CLE` pour « Corriger la clé » d'une clé
        refusée (docs/54 §4.8) : le compte et la clé existent déjà, seule la saisie est
        à refaire."""
        super().__init__(CorpsAssistantMistral(config, etape=etape), parent, TITRE)
