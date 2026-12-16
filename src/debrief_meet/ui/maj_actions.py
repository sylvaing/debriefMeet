"""Câblage UI de la mise à jour automatique (docs/53, refonte docs/54 §4.13) — badge
de la barre, popover ancré sous lui, notification et entrée du tray, et le choix qui
passe la main à l'installeur.

`ControleurMaj` est la seule source de vérité de l'état affiché (badge + popover) :

    DISPONIBLE ──Télécharger et installer──► TELECHARGEMENT ──► PRET
        ▲                                        │                 │ Redémarrer maintenant
        └──────────────Réessayer── ECHEC ◄───────┘                 │   → demander() + quit
                                                                   │ À la fermeture
                                                                   │   → demander(relancer=False),
                                                                   │     l'installeur part au Quitter
    REUNION : pendant un enregistrement, le badge est inactif (« X après la réunion »)
    et revient à son état à l'arrêt.

Rien ne s'installe sans un choix explicite : un téléchargement prêt sans choix ne fait
rien au Quitter. Le passage de main lui-même tourne APRÈS `app.exec()` (`__main__`,
`mise_a_jour.appliquer`).
"""
from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QDesktopServices

from debrief_meet.core import mise_a_jour
from debrief_meet.core.modes import Mode
from debrief_meet.ui.popover_maj import EtatMaj, PopoverMaj

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

    from debrief_meet.core.modes import MachineEtats
    from debrief_meet.core.verificateur_maj import VerificateurMaj
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    from debrief_meet.ui.tray import IconeTray

logger = logging.getLogger(__name__)

URL_RELEASES = f"https://github.com/{mise_a_jour.DEPOT}/releases/latest"

NOTE_OCCUPE_TELECHARGER = ("Un enregistrement ou un traitement est en cours : relancez "
                           "le téléchargement une fois terminé.")
NOTE_OCCUPE_REDEMARRER = ("Un traitement est en cours : choisissez « À la fermeture », "
                          "ou redémarrez une fois terminé.")


def ouvrir_page_release(verificateur: "VerificateurMaj") -> None:
    QDesktopServices.openUrl(QUrl(verificateur.notes_url() or URL_RELEASES))


def est_linux() -> bool:
    return sys.platform.startswith("linux")


class ControleurMaj(QObject):
    """État du badge et du popover, et réaction à chaque bouton (un test d'effet par
    bouton : `tests/test_maj_ui.py`)."""

    def __init__(self, fenetre: "FenetrePrincipale", verificateur: "VerificateurMaj",
                 app: "QApplication", machine: "MachineEtats | None" = None) -> None:
        super().__init__(fenetre)
        self._fenetre = fenetre
        self._verif = verificateur
        self._app = app
        self._machine = machine
        self.badge = fenetre.badge_maj
        self.popover = PopoverMaj(fenetre)
        self.etat = EtatMaj.CACHE
        self.version = ""
        self.pct = 0
        self.a_la_fermeture = False
        self._note = ""

        p = self.popover
        p.plus_tard.connect(self.plus_tard)
        p.installer.connect(self.installer)
        p.a_la_fermeture.connect(self.choisir_a_la_fermeture)
        p.redemarrer.connect(self.redemarrer_maintenant)
        p.ouvrir_site.connect(lambda: ouvrir_page_release(self._verif))
        p.ferme.connect(self._effacer_note)
        if machine is not None:
            machine.mode_change.connect(lambda _mode: self._rafraichir())

    # ── État ─────────────────────────────────────────────────────────────────

    def en_reunion(self) -> bool:
        return self._machine is not None and self._machine.mode is Mode.REUNION

    def etat_affiche(self) -> EtatMaj:
        """Pendant un enregistrement, tout état « en attente d'un geste » devient le
        badge inactif « X après la réunion » ; un téléchargement déjà parti continue
        d'afficher sa jauge."""
        if self.en_reunion() and self.etat in (EtatMaj.DISPONIBLE, EtatMaj.PRET, EtatMaj.ECHEC):
            return EtatMaj.REUNION
        return self.etat

    def definir_version(self, version: str | None) -> None:
        """Résultat d'une vérification (ou de la mémoire en config au lancement)."""
        version = version or ""
        if self.etat in (EtatMaj.TELECHARGEMENT, EtatMaj.PRET) and version == self.version:
            return     # la même version suit déjà son cours
        if self.etat is EtatMaj.PRET and version != self.version:
            # Une version plus récente (ou plus rien) : le fichier prêt est périmé, et un
            # « À la fermeture » déjà posé ne doit pas installer une version dépassée.
            if self.a_la_fermeture:
                mise_a_jour.annuler_demande()
            self.a_la_fermeture = False
        if self.etat is EtatMaj.TELECHARGEMENT and not version:
            return     # laisser le téléchargement finir ou échouer
        self.version = version
        self.etat = EtatMaj.DISPONIBLE if version else EtatMaj.CACHE
        self._rafraichir()

    def _passer(self, etat: EtatMaj, pct: int | None = None) -> None:
        self.etat = etat
        if pct is not None:
            self.pct = int(pct)
        self._rafraichir()

    def _rafraichir(self) -> None:
        affiche = self.etat_affiche()
        self.badge.definir_etat(affiche, self.version, self.pct)
        if self.a_la_fermeture and affiche is EtatMaj.PRET:
            self.badge.setToolTip("La mise à jour sera installée quand vous quitterez debriefMeet")
        if affiche in (EtatMaj.CACHE, EtatMaj.REUNION):
            self.popover.fermer()
            return
        self._construire_popover(affiche)

    def _construire_popover(self, etat: EtatMaj) -> None:
        manifeste = self._verif.manifeste()
        fichier = manifeste.fichier_pour("linux") if manifeste is not None else None
        self.popover.afficher(
            etat, version=self.version, version_installee=mise_a_jour.__version__, pct=self.pct,
            manuel=not mise_a_jour.installation_possible(), linux=est_linux(),
            nom_deb=fichier.nom if fichier is not None else f"debriefmeet_{self.version}_amd64.deb",
            a_la_fermeture_choisie=self.a_la_fermeture, note=self._note)

    def _effacer_note(self) -> None:
        self._note = ""

    def _noter(self, note: str) -> None:
        self._note = note
        self._rafraichir()

    # ── Badge et popover ─────────────────────────────────────────────────────

    def clic_badge(self) -> str:
        """Bascule le popover. Rend `"aucune"` (badge périmé, retiré), `"reunion"`
        (badge inactif), `"ferme"` ou `"ouvert"`."""
        if self.etat not in (EtatMaj.TELECHARGEMENT, EtatMaj.PRET) \
                and not self._verif.version_disponible():
            self.definir_version(None)
            return "aucune"
        if self.etat_affiche() is EtatMaj.REUNION:
            return "reunion"
        if self.popover.est_ouvert():
            self.popover.fermer()
            return "ferme"
        self.ouvrir_popover()
        return "ouvert"

    def ouvrir_popover(self) -> None:
        if self.etat_affiche() in (EtatMaj.CACHE, EtatMaj.REUNION):
            return
        if self.badge.isHidden() or not self.badge.isVisibleTo(self._fenetre):
            # Ouvert depuis le tray alors que la fenêtre montre les Préférences : le
            # badge n'est visible que dans la barre des Réunions.
            self._fenetre.afficher_reunion()
        self._construire_popover(self.etat_affiche())
        self.popover.ouvrir(self.badge)

    def plus_tard(self) -> None:
        self.popover.fermer()

    def installer(self) -> str:
        """« Télécharger et installer » / « Réessayer ». Rend l'issue du vérificateur."""
        if not mise_a_jour.installation_possible():
            ouvrir_page_release(self._verif)
            self.popover.fermer()
            return "manuel"
        issue = self._verif.telecharger_et_installer()
        if issue in ("lance", "verification", "en_cours"):
            self._note = ""
            self._passer(EtatMaj.TELECHARGEMENT, 0 if issue != "en_cours" else None)
        elif issue == "occupe":
            self._noter(NOTE_OCCUPE_TELECHARGER)
        elif issue == "manuel":
            ouvrir_page_release(self._verif)
            self.popover.fermer()
        elif issue == "aucune":
            self.definir_version(None)
        return issue

    def choisir_a_la_fermeture(self) -> None:
        """L'installeur partira au prochain Quitter (après `app.exec()`), sans relancer
        l'app derrière l'utilisateur — et pas avant."""
        fichier = self._verif.fichier_pret()
        if fichier is None:
            return
        mise_a_jour.demander(fichier, relancer=False)
        self.a_la_fermeture = True
        logger.info("Mise à jour %s : installation programmée à la fermeture", self.version)
        self.popover.fermer()
        self._rafraichir()

    def redemarrer_maintenant(self) -> str:
        fichier = self._verif.fichier_pret()
        if fichier is None:
            return "aucune"
        if self._verif.est_occupe():
            # On ne ferme jamais l'app sous un travail (docs/53 §5.3).
            self._noter(NOTE_OCCUPE_REDEMARRER)
            return "occupe"
        # Une file en pause n'occupe rien, mais le redémarrage l'abandonnerait.
        if not self._fenetre.confirmer_sortie():
            return "annule"
        mise_a_jour.demander(fichier, relancer=True)
        logger.info("Mise à jour %s : redémarrage demandé", self.version)
        self.popover.fermer()
        self._app.quit()
        return "quitte"

    # ── Signaux du vérificateur ──────────────────────────────────────────────

    def sur_progression(self, pct: int) -> None:
        self._passer(EtatMaj.TELECHARGEMENT, pct)

    def sur_telechargement_termine(self, _chemin: object) -> None:
        self._note = ""
        self._passer(EtatMaj.PRET, 100)

    def sur_telechargement_echoue(self, message: str) -> None:
        # L'app installée n'est pas touchée : rien n'a été demandé à l'installeur.
        self._note = ""
        if not self.version:
            self.version = self._verif.version_disponible()
        self._passer(EtatMaj.ECHEC)


def controleur(fenetre: "FenetrePrincipale") -> ControleurMaj | None:
    return fenetre.findChild(ControleurMaj)


def gerer_clic_maj(fenetre: "FenetrePrincipale", verificateur: "VerificateurMaj") -> str:
    """Clic sur le badge ou sur « Installer la mise à jour X… » du tray : ouvre (ou
    referme) le popover. Rend l'issue de `ControleurMaj.clic_badge`."""
    ctrl = controleur(fenetre)
    if ctrl is None:
        return "aucune"
    return ctrl.clic_badge()


def brancher(fenetre: "FenetrePrincipale", tray: "IconeTray", verificateur: "VerificateurMaj",
             app: "QApplication", machine: "MachineEtats | None" = None) -> ControleurMaj:
    """Connexions entre le vérificateur et l'UI (appelé une fois par `__main__`)."""
    if machine is None:
        machine = getattr(fenetre, "_machine", None)
    ctrl = ControleurMaj(fenetre, verificateur, app, machine)
    verificateur.maj_disponible.connect(lambda version, _url: ctrl.definir_version(version))
    verificateur.maj_disponible.connect(tray.notifier_maj_disponible)
    verificateur.verification_terminee.connect(lambda version: ctrl.definir_version(version or None))
    # Entrée « Installer la mise à jour X… » du menu du tray (docs/54 §4.12) : suit
    # la version vue, et son clic ouvre le même popover que le badge (le tray a déjà
    # affiché la fenêtre).
    verificateur.maj_disponible.connect(lambda version, _url: tray.definir_maj_disponible(version))
    verificateur.verification_terminee.connect(
        lambda version: tray.definir_maj_disponible(version or None))
    tray.maj_demandee.connect(lambda: _depuis_le_tray(fenetre, verificateur))
    # Bouton « Installer » de la notification native (docs/55 §7.1) : « en un clic »,
    # donc l'action du popover directement (Linux : page de release, comme lui).
    tray.maj_installation_demandee.connect(lambda: ctrl.installer())
    verificateur.telechargement_progresse.connect(ctrl.sur_progression)
    verificateur.telechargement_termine.connect(ctrl.sur_telechargement_termine)
    verificateur.telechargement_echoue.connect(ctrl.sur_telechargement_echoue)
    fenetre.maj_cliquee.connect(lambda: gerer_clic_maj(fenetre, verificateur))
    # Badge dès le lancement si une version a été vue lors d'une session précédente
    # (mémoire en config, même hors ligne).
    ctrl.definir_version(verificateur.version_disponible() or None)
    tray.definir_maj_disponible(verificateur.version_disponible() or None)
    return ctrl


def _depuis_le_tray(fenetre: "FenetrePrincipale", verificateur: "VerificateurMaj") -> None:
    """L'entrée du tray ouvre toujours le popover (jamais une bascule qui le
    refermerait s'il était resté ouvert)."""
    ctrl = controleur(fenetre)
    if ctrl is not None and ctrl.popover.est_ouvert():
        return
    gerer_clic_maj(fenetre, verificateur)
