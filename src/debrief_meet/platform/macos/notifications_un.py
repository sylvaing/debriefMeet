"""Notifications natives macOS à boutons (docs/55 §3) — logique indépendante de pyobjc.

Le pont (`_pont_un.PontUN`, ou un faux en test) ne fait que traduire vers Cocoa ; ici
vivent les décisions : quand publier, sous quelle catégorie, comment router une
réponse, quand se replier.

Mesures qui fixent la conception (docs/55 §3.1) :
- en `make run` (Python nu), le centre s'obtient mais l'AUTORISATION est refusée, de
  façon asynchrone — le repli ne se décide donc pas à la construction mais sur le
  verdict d'autorisation : tant qu'il n'est pas « accordé », `publier` rend False ;
- tous les rappels du centre arrivent sur un thread GCD : ils repassent ici par des
  signaux Qt (connexion en file) avant d'appeler le code de l'UI."""
from __future__ import annotations

import logging
import uuid
from collections import OrderedDict
from typing import Callable

from PySide6.QtCore import QObject, Signal

from debrief_meet.platform.interfaces import (
    ActionNotification,
    NotificationNative,
    NotificationsSysteme,
)

logger = logging.getLogger(__name__)

# Réponses attendues gardées en mémoire : au-delà, les plus anciennes sont oubliées
# (une notification jamais cliquée n'a pas à vivre toute la session).
MAX_EN_ATTENTE = 50


def identifiant_categorie(actions: tuple[ActionNotification, ...]) -> str | None:
    """Une catégorie UN par JEU de boutons (pas par type de notification) : deux
    notifications aux mêmes boutons partagent la leur."""
    if not actions:
        return None
    return "debriefmeet." + ".".join(a.identifiant for a in actions)


class _Relais(QObject):
    """Repasse les rappels GCD sur le thread Qt : un signal émis depuis un autre
    thread que celui de l'objet est livré en file (connexion automatique). Objet à
    part car `QObject` et `ABC` ont des métaclasses incompatibles."""
    # (identifiant de requête, identifiant d'action)
    reponse = Signal(str, str)
    autorisation = Signal(bool)
    # (identifiant de requête, message) — échec asynchrone de `addNotificationRequest`.
    echec = Signal(str, str)


class NotificationsMacOS(NotificationsSysteme):
    def __init__(self, pont) -> None:
        self._pont = pont
        self._autorise: bool | None = None   # None = verdict pas encore reçu
        self._categories: dict[str, tuple[ActionNotification, ...]] = {}
        self._en_attente: OrderedDict[str, tuple[Callable[[str], None], Callable[[], None] | None]] = OrderedDict()
        self._relais = _Relais()
        self._relais.reponse.connect(self._sur_reponse)
        self._relais.autorisation.connect(self._sur_autorisation)
        self._relais.echec.connect(self._sur_echec)
        pont.definir_rappel_reponse(self._relais.reponse.emit)

    # ── Contrat NotificationsSysteme ────────────────────────────────────────────

    def demarrer(self, jeux_actions: list[tuple[ActionNotification, ...]]) -> None:
        for actions in jeux_actions:
            cat = identifiant_categorie(tuple(actions))
            if cat is not None:
                self._categories[cat] = tuple(actions)
        if self._categories:
            self._pont.enregistrer_categories(dict(self._categories))
        # Demandée au démarrage, pas à la première notification : un prompt système qui
        # surgirait au moment d'un rappel de réunion serait le pire moment.
        self._pont.demander_autorisation(self._relais.autorisation.emit)

    def disponible(self) -> bool:
        return bool(self._autorise)

    def publier(self, notif: NotificationNative, sur_action: Callable[[str], None],
                sur_echec: Callable[[], None] | None = None) -> bool:
        if not self._autorise:
            # Relu à chaque refus : une autorisation donnée dans Réglages Système en
            # cours de session rend les boutons dès la notification suivante.
            self._pont.lire_autorisation(self._relais.autorisation.emit)
            return False
        categorie = identifiant_categorie(notif.actions)
        if categorie is not None and categorie not in self._categories:
            logger.warning("Jeu de boutons non déclaré au démarrage (%s) — enregistré à la "
                           "volée, la notification peut s'afficher sans bouton", categorie)
            self._categories[categorie] = notif.actions
            self._pont.enregistrer_categories(dict(self._categories))
        ident = f"debriefmeet-{uuid.uuid4().hex}"
        self._en_attente[ident] = (sur_action, sur_echec)
        while len(self._en_attente) > MAX_EN_ATTENTE:
            self._en_attente.popitem(last=False)
        self._pont.publier(ident, notif.titre, notif.texte, categorie,
                           lambda message: self._relais.echec.emit(ident, message))
        return True

    # ── Rappels (thread Qt) ─────────────────────────────────────────────────────

    def _sur_autorisation(self, accorde: bool) -> None:
        if accorde != self._autorise:
            logger.info("Notifications natives macOS : %s",
                        "autorisées" if accorde else "non autorisées — repli showMessage")
        self._autorise = accorde

    def _sur_reponse(self, ident: str, action: str) -> None:
        entree = self._en_attente.pop(ident, None)
        if entree is None:
            # Notification d'une session précédente (app relancée depuis le Centre de
            # notifications) ou oubliée : la charge utile ne vivait qu'en mémoire.
            logger.debug("Réponse à une notification inconnue (%s, %s) — ignorée", ident, action)
            return
        entree[0](action)

    def _sur_echec(self, ident: str, message: str) -> None:
        logger.warning("Notification native refusée (%s) — repli showMessage", message)
        self._autorise = False
        self._pont.lire_autorisation(self._relais.autorisation.emit)
        entree = self._en_attente.pop(ident, None)
        if entree is not None and entree[1] is not None:
            entree[1]()
