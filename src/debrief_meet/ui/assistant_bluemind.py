"""Assistant « Connecter mon agenda BlueMind » (docs/54 §4.15).

Quatre étapes : ouvrir son compte dans le webmail → créer une clé API → renseigner
serveur + email + clé et tester → succès. Construit sur le gabarit commun
(`ui/assistant_etape.py`).

Le champ serveur accepte l'**adresse du webmail** : `core.bluemind.client.normaliser_url`
ajoute `/api` (l'erreur du diagnostic du 2026-09-11). L'URL enregistrée est la forme
normalisée, celle que le client utilise.

⚠️ Les libellés du webmail dessinés dans les illustrations (« Préférences › Mon compte
› Clés API », « Créer une clé ») sont SUPPOSÉS (docs/54 §8) : à relever sur un vrai
serveur et à reporter dans `bluemind_etape_1.svg` / `bluemind_etape_2.svg`.

Points d'entrée : carte de bienvenue (intégré), encart de l'état vide de la fenêtre,
Préférences › BlueMind « M'aider à me connecter » et échec de « Tester »
(`etape=ETAPE_CONNEXION`) — via `ouvrir_assistant_bluemind`.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Slot
from PySide6.QtWidgets import QDialog, QWidget

from debrief_meet.core.arret_threads import proteger_thread
from debrief_meet.core.bluemind.client import ErreurConfigurationBlueMind, normaliser_url, valider_url
from debrief_meet.core.config import Config
from debrief_meet.ui.assistant_etape import Champ, CorpsAssistant, Etape, FenetreAssistant
from debrief_meet.ui.testeur_connexion_bluemind import TesteurConnexionBlueMind

TITRE = "Connecter mon agenda BlueMind"

_PAGE_COMPTE = 0
_PAGE_CLE = 1
_PAGE_CONNEXION = 2
_PAGE_FIN = 3
ETAPE_CONNEXION = _PAGE_CONNEXION   # « 3. Renseigner la connexion » — échec de « Tester »


def _origine_webmail(url_api: str) -> str:
    """`https://bm.x.fr/api` → `https://bm.x.fr/` (page d'accueil du webmail)."""
    return url_api[: -len("/api")] + "/" if url_api.endswith("/api") else url_api


def _etapes(config: Config) -> list[Etape]:
    url = normaliser_url(str(config.get("bluemind_url") or ""))
    # Sans serveur connu, rien à ouvrir : l'étape garde son explication, sans bouton.
    lien = ("Ouvrir le webmail", _origine_webmail(url)) if url else None
    avance = int(config.get("bluemind_notif_avance_min") or 5)
    return [
        Etape("1. Ouvrir votre compte BlueMind",
              "Dans le webmail BlueMind, ouvrez les préférences de votre compte.",
              illustration="bluemind_etape_1.svg", lien=lien),
        Etape("2. Créer une clé API",
              "Créez une clé nommée « debriefMeet » et copiez-la : elle permet à "
              "debriefMeet de lire votre agenda.",
              illustration="bluemind_etape_2.svg"),
        Etape("3. Renseigner la connexion",
              champs=(
                  Champ("serveur", "Adresse du serveur", "https://bm.votre-entreprise.fr",
                        aide="L'adresse du webmail suffit : « /api » est ajouté "
                             "automatiquement."),
                  Champ("email", "Votre adresse email", "prenom.nom@votre-entreprise.fr"),
                  Champ("cle", "Clé API", "Collez la clé de l'étape 2", secret=True),
              ),
              action="Tester et enregistrer",
              attente="Connexion au serveur et lecture de l'agenda…"),
        Etape("Agenda connecté",
              "Les réunions seront associées à leur événement et vous serez prévenu "
              f"{avance} min avant.",
              illustration="bluemind_etape_4.svg", fin=True),
    ]


class CorpsAssistantBlueMind(CorpsAssistant):
    """`sur_connexion` : appelé après l'enregistrement d'une connexion testée (la
    fenêtre y relance une synchronisation complète du calendrier)."""

    def __init__(self, config: Config, parent: QWidget | None = None, *, etape: int = 0,
                 libelle_annuler: str = "Annuler",
                 sur_connexion: Callable[[], None] | None = None) -> None:
        super().__init__(TITRE, _etapes(config), parent, etape=etape,
                         libelle_annuler=libelle_annuler)
        self._config = config
        self._sur_connexion = sur_connexion
        self._thread: QThread | None = None
        self._testeur: TesteurConnexionBlueMind | None = None
        self._a_enregistrer: tuple[str, str, str] | None = None
        self.champ("serveur").setText(str(config.get("bluemind_url") or ""))
        self.champ("email").setText(str(config.get("bluemind_email") or ""))
        self.champ("cle").setText(str(config.get("bluemind_token") or ""))

    def _verifier(self, valeurs: dict[str, str]) -> str | None:
        if not (valeurs["serveur"] and valeurs["email"] and valeurs["cle"]):
            return "L'adresse du serveur, l'email et la clé API sont requis."
        try:
            valider_url(valeurs["serveur"])
        except ErreurConfigurationBlueMind as exc:
            return str(exc)
        return None

    def _tester(self, valeurs: dict[str, str]) -> None:
        url = valider_url(valeurs["serveur"])
        # Le champ montre ce qui sera enregistré : l'utilisateur voit le « /api » ajouté.
        self.champ("serveur").setText(url)
        self._a_enregistrer = (url, valeurs["email"], valeurs["cle"])
        self._thread = QThread()
        self._testeur = TesteurConnexionBlueMind(
            url, valeurs["cle"], valeurs["email"], bool(self._config.get("bluemind_verifier_tls")))
        proteger_thread(self._thread, self._testeur)
        self._testeur.moveToThread(self._thread)
        self._thread.started.connect(self._testeur.executer)
        self._testeur.reussi.connect(self._thread.quit)
        self._testeur.echec.connect(self._thread.quit)
        self._thread.finished.connect(self._testeur.deleteLater)
        self._testeur.reussi.connect(self._sur_succes)
        self._testeur.echec.connect(self._sur_echec)
        self._thread.start()

    @Slot(str, str)
    def _sur_succes(self, _nom: str, _email: str) -> None:
        if self.abandonne():
            return              # assistant fermé pendant le test : rien n'est enregistré
        url, email, cle = self._a_enregistrer or ("", "", "")
        self._config.set("bluemind_url", url)
        self._config.set("bluemind_email", email)
        self._config.set("bluemind_token", cle)
        self._config.sauvegarder()
        if self._sur_connexion is not None:
            self._sur_connexion()
        self._test_reussi()

    @Slot(str)
    def _sur_echec(self, message: str) -> None:
        if self.abandonne():
            return
        self._test_echoue(f"La connexion a échoué : {message}")


class AssistantBlueMind(FenetreAssistant):
    def __init__(self, config: Config, parent: QWidget | None = None, *, etape: int = 0,
                 sur_connexion: Callable[[], None] | None = None) -> None:
        super().__init__(CorpsAssistantBlueMind(config, etape=etape, sur_connexion=sur_connexion),
                         parent, TITRE)


def ouvrir_assistant_bluemind(config: Config, parent: QWidget | None = None, *,
                              etape: int = 0,
                              sur_connexion: Callable[[], None] | None = None) -> bool:
    """Ouvre l'assistant en overlay de la fenêtre de `parent` et attend sa fin.

    Rend True si une connexion a été testée ET enregistrée (`bluemind_url`,
    `bluemind_email`, `bluemind_token` en config, `sur_connexion` appelé).
    `etape=ETAPE_CONNEXION` : reprise directe à la saisie (échec de « Tester »)."""
    dlg = AssistantBlueMind(config, parent, etape=etape, sur_connexion=sur_connexion)
    return dlg.exec() == QDialog.DialogCode.Accepted
