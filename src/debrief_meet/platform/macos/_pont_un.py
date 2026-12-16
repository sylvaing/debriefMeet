"""Pont pyobjc vers `UNUserNotificationCenter` (docs/55 §3.3) — avec
`apparence_barre.py`, les seuls modules de l'app qui importent pyobjc. Tout ce qui se teste sans macOS vit dans
`notifications_un.py` ; ici, uniquement la traduction vers les objets Cocoa.

⚠️ Tous les rappels de ce module arrivent sur un thread GCD (mesuré : `Dummy-1`),
jamais sur le thread Qt. `NotificationsMacOS` les repasse par un signal Qt.

⚠️ Un bloc ObjC `void` DOIT rendre None : pyobjc lève sinon une exception que le
thread GCD ne rattrape pas — **le process entier s'arrête** (mesuré : une `lambda`
qui rendait le résultat de `Signal.emit`, un booléen, tuait l'app). D'où des `def`
sans `return` pour chaque completion handler, jamais de `lambda`."""
from __future__ import annotations

import logging
from typing import Callable

import objc
import UserNotifications as UN
from Foundation import NSObject, NSSet

from debrief_meet.platform.interfaces import ACTION_DEFAUT, ActionNotification

logger = logging.getLogger(__name__)

_OPTIONS_PRESENTATION = (UN.UNNotificationPresentationOptionBanner
                         | UN.UNNotificationPresentationOptionList)
# authorized, provisional, ephemeral — tout sauf notDetermined (0) et denied (1).
_STATUTS_AUTORISES = {2, 3, 4}


class _DelegueDebriefMeet(NSObject, protocols=[objc.protocolNamed("UNUserNotificationCenterDelegate")]):
    """Délégué du centre. Le centre ne le retient PAS (référence faible) : `PontUN`
    le garde vivant. `rappel(id_requete, id_action)` est posé après construction."""

    def userNotificationCenter_willPresentNotification_withCompletionHandler_(
            self, _centre, _notification, fin):
        # Sans ce délégué, une notification émise pendant que la fenêtre est au premier
        # plan ne s'afficherait pas du tout.
        try:
            fin(_OPTIONS_PRESENTATION)
        except Exception:
            logger.exception("Notification au premier plan : acquittement impossible")

    def userNotificationCenter_didReceiveNotificationResponse_withCompletionHandler_(
            self, _centre, reponse, fin):
        try:
            action = str(reponse.actionIdentifier())
            ident = str(reponse.notification().request().identifier())
            if action == UN.UNNotificationDismissActionIdentifier:
                return                     # fermée : jamais une action (contrat docs/55 §7)
            if action == UN.UNNotificationDefaultActionIdentifier:
                action = ACTION_DEFAUT
            rappel = getattr(self, "rappel", None)
            if rappel is not None:
                rappel(ident, action)
        except Exception:
            logger.exception("Réponse à une notification illisible")
        finally:
            # Les completion handlers n'ont pas de métadonnées pyobjc explicites : leur
            # appel repose sur la signature embarquée dans le bloc (docs/55 §3.1). Un
            # échec ici ne doit pas emporter l'action déjà routée.
            try:
                fin()
            except Exception:
                logger.exception("Réponse à une notification : acquittement impossible")


class PontUN:
    """Accès minimal au centre, consommé par `NotificationsMacOS`."""

    def __init__(self) -> None:
        self._centre = UN.UNUserNotificationCenter.currentNotificationCenter()
        self._delegue = _DelegueDebriefMeet.alloc().init()
        self._centre.setDelegate_(self._delegue)

    def definir_rappel_reponse(self, rappel: Callable[[str, str], None]) -> None:
        self._delegue.rappel = rappel

    def enregistrer_categories(self, categories: dict[str, tuple[ActionNotification, ...]]) -> None:
        objets = []
        for ident, actions in categories.items():
            boutons = [
                UN.UNNotificationAction.actionWithIdentifier_title_options_(
                    a.identifiant, a.libelle,
                    UN.UNNotificationActionOptionForeground if a.premier_plan else 0)
                for a in actions]
            objets.append(UN.UNNotificationCategory
                          .categoryWithIdentifier_actions_intentIdentifiers_options_(
                              ident, boutons, [], 0))
        self._centre.setNotificationCategories_(NSSet.setWithArray_(objets))

    def demander_autorisation(self, rappel: Callable[[bool], None]) -> None:
        def _fin(accorde, erreur):
            if erreur is not None:
                logger.info("Notifications natives refusées par macOS : %s", erreur)
            rappel(bool(accorde))
        self._centre.requestAuthorizationWithOptions_completionHandler_(
            UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound, _fin)

    def lire_autorisation(self, rappel: Callable[[bool], None]) -> None:
        def _fin(reglages):
            rappel(int(reglages.authorizationStatus()) in _STATUTS_AUTORISES)
        self._centre.getNotificationSettingsWithCompletionHandler_(_fin)

    def publier(self, ident: str, titre: str, texte: str, categorie: str | None,
                sur_erreur: Callable[[str], None]) -> None:
        contenu = UN.UNMutableNotificationContent.alloc().init()
        contenu.setTitle_(titre)
        contenu.setBody_(texte)
        if categorie:
            contenu.setCategoryIdentifier_(categorie)
        requete = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(
            ident, contenu, None)

        def _fin(erreur):
            if erreur is not None:
                sur_erreur(str(erreur))
        self._centre.addNotificationRequest_withCompletionHandler_(requete, _fin)
