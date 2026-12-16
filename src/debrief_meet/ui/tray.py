from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSystemTrayIcon,
    QWidget,
    QWidgetAction,
)

from debrief_meet.core.config import Config
from debrief_meet.core.file_traitements import Bilan
from debrief_meet.core.modes import EtatVisuel, MachineEtats, Mode
from debrief_meet.platform.interfaces import (
    ACTION_DEFAUT,
    ActionNotification,
    NotificationNative,
    NotificationsSysteme,
)
from debrief_meet.ui import dialogues  # noqa: F401 — les tests y substituent `confirmer`
from debrief_meet.ui import textes_file
from debrief_meet.ui.dates_fr import formater_chrono_long, titre_par_defaut
from debrief_meet.ui.etat_icone import PASTILLES, icone_wavemark_pour_etat
from debrief_meet.ui.fenetre_principale import FenetrePrincipale
from debrief_meet.ui.gestionnaire_diarization import GestionnaireDiarization
from debrief_meet.ui.gestionnaire_file import GestionnaireFile
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.theme import C

logger = logging.getLogger(__name__)

# Sous Linux, le tray passe par le protocole StatusNotifierItem : l'hôte (GNOME et
# son extension AppIndicator) n'appelle jamais `Activate`, il se contente d'afficher
# le menu ATTACHÉ à l'indicateur. Sans `setContextMenu()`, ni le clic gauche ni le
# clic droit ne produisent quoi que ce soit — constaté chez le premier utilisateur
# Linux, qui n'avait accès à aucune action.
_LINUX = sys.platform.startswith("linux")

_TAILLE_ICONE_MENU = 14

# Relecture de la couleur de la barre tant qu'une pastille est affichée (le fond
# d'écran peut changer) ; arrêtée le reste du temps.
_PERIODE_BARRE_MS = 2000

# Menu à 3 états (docs/54 §4.12, maquette `Tray`) — libellés exacts.
LIBELLE_DEMARRER = "Démarrer une réunion"
LIBELLE_ARRETER = "Arrêter la réunion"
LIBELLE_OUVRIR = "Ouvrir debriefMeet"
LIBELLE_PREFERENCES = "Préférences…"
LIBELLE_QUITTER = "Quitter"
CLE_RACCOURCI = "raccourci_reunion"


TITRE_CR_PRET = "Compte-rendu prêt"
TITRE_TRANSCRIPTION_TERMINEE = "Transcription terminée"
TITRE_LOCUTEURS_IDENTIFIES = "Locuteurs identifiés"
TITRE_TRANSCRIPTION_ECHOUEE = "Transcription échouée"
TITRE_LOCUTEURS_ECHOUEE = "Identification des locuteurs échouée"


# Boutons des notifications natives (docs/55 §7.1, maquette `Notifications`).
# `premier_plan` : l'action ouvre la fenêtre ou un dialogue, l'OS doit activer l'app.
ACTION_DEMARRER = ActionNotification("demarrer", "Démarrer l'enregistrement")
ACTION_IGNORER = ActionNotification("ignorer", "Ignorer")
ACTION_COPIER_CR = ActionNotification("copier_cr", "Copier le CR")
ACTION_OUVRIR = ActionNotification("ouvrir", "Ouvrir", premier_plan=True)
ACTION_GENERER_CR = ActionNotification("generer_cr", "Générer le CR", premier_plan=True)
ACTION_INSTALLER = ActionNotification("installer", "Installer", premier_plan=True)
ACTION_PLUS_TARD = ActionNotification("plus_tard", "Plus tard")
ACTION_VOIR_ECHEC = ActionNotification("voir_echec", "Voir l'échec", premier_plan=True)
# Une par façon de sortir d'une file en pause (`textes_file.PAUSES`).
ACTIONS_PAUSE = {
    cle: ActionNotification(cle, libelle.removesuffix(" ↗"), premier_plan=True)
    for libelle, cle in [t.geste for t in textes_file.PAUSES.values() if t.geste]
    + [("Reprendre", textes_file.REPRENDRE)]}

# Déclarés au démarrage de l'adaptateur natif (catégories macOS) : TOUT jeu publié
# par ce module doit figurer ici, sinon sa première notification peut sortir sans
# bouton (un test le vérifie).
JEUX_ACTIONS: list[tuple[ActionNotification, ...]] = [
    (ACTION_DEMARRER, ACTION_IGNORER),
    (ACTION_COPIER_CR, ACTION_OUVRIR),
    (ACTION_GENERER_CR,),
    (ACTION_INSTALLER, ACTION_PLUS_TARD),
    (ACTION_VOIR_ECHEC,),
    *((action,) for action in ACTIONS_PAUSE.values()),
]

TEXTE_RAPPEL_NATIF = "La réunion sera associée automatiquement."
TEXTE_MAJ_NATIF = "Installation en un clic, réunions et réglages conservés."
TEXTE_MAJ_NATIF_MANUEL = "Téléchargement depuis la page de la version."


def _rien() -> None:
    """Effet des boutons « Ignorer » / « Plus tard » : la notification se ferme."""


def _nombre_participants(evt: object) -> int:
    """Organisateur + invités, sans doublon (l'organisateur est souvent aussi invité)."""
    vus: set[str] = set()
    personnes = [getattr(evt, "organisateur", None) or {}] + list(getattr(evt, "invites", None) or [])
    for p in personnes:
        cle = (p.get("email") or p.get("nom") or "").strip().lower()
        if cle:
            vus.add(cle)
    return len(vus)


def texte_rappel_natif(evt: object) -> str:
    n = _nombre_participants(evt)
    if n == 0:
        return TEXTE_RAPPEL_NATIF
    return f"{n} participant{'s' if n > 1 else ''}. {TEXTE_RAPPEL_NATIF}"


def _titre_reunion(md) -> str:
    """Titre affiché de la réunion (comme la liste) — jamais le nom de dossier brut."""
    from debrief_meet.core.fichiers import (
        date_heure_reunion, resoudre_chemin_reunion, titre_reunion)
    md = resoudre_chemin_reunion(md)
    titre = titre_reunion(md)
    if titre:
        return titre
    debut = date_heure_reunion(md)
    return titre_par_defaut(debut) if debut is not None else md.parent.name


def libelle_maj(version: str) -> str:
    return f"Installer la mise à jour {version}…"


def libelle_en_cours(titre: str, secondes: int) -> str:
    """En-tête non cliquable du menu pendant une réunion : « Titre · 00:23:41 »."""
    return f"{titre} · {formater_chrono_long(secondes)}"


# Couleurs des lignes du menu tray (§8.8 debriefMeet-C) : exception à la palette
# maison, alignée sur les libellés système macOS (texte #1D1D1F, pas ink-900).
_TRAY_TEXT = "#1D1D1F"
_TRAY_HOVER_FG = "#FFFFFF"
_TRAY_HOVER_BG = "#0A6CFF"


def _icone_menu(nom: str, hex_color: str = _TRAY_TEXT) -> QIcon:
    """Icône de ligne de menu tray — blanche au survol via `QIcon.Mode.Selected`,
    que Qt applique automatiquement à l'item actif d'un `QMenu` stylé en QSS
    (§8.8 : plus de couleurs d'icônes variées, tout suit le texte de la ligne)."""
    chemin = icone_phosphor(nom)
    icone = QIcon()
    icone.addPixmap(
        icone_svg_teintee(chemin, hex_color, _TAILLE_ICONE_MENU).pixmap(_TAILLE_ICONE_MENU, _TAILLE_ICONE_MENU),
        QIcon.Mode.Normal)
    icone.addPixmap(
        icone_svg_teintee(chemin, _TRAY_HOVER_FG, _TAILLE_ICONE_MENU).pixmap(_TAILLE_ICONE_MENU, _TAILLE_ICONE_MENU),
        QIcon.Mode.Selected)
    return icone


class _LigneQuitter(QWidget):
    """Ligne « Quitter » en rouge permanent (`#FF3B30`, convention macOS) — un
    `QAction` standard ne peut pas recevoir une couleur de texte statique via
    `QMenu::item` en QSS (le sélecteur ne cible pas un item précis), d'où ce
    `QWidgetAction` custom plutôt qu'une action classique.

    **Jamais utilisée sous Linux** : là le menu est exporté via DBusMenu et redessiné
    par l'hôte, qui ignore les widgets Qt (cf. `_construire_menu`)."""

    cliquee = Signal()

    _QSS_REPOS = "QWidget#trayQuitRow { background: transparent; border-radius: 5px; }"
    _QSS_SURVOL = f"QWidget#trayQuitRow {{ background: {_TRAY_HOVER_BG}; border-radius: 5px; }}"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("trayQuitRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(self._QSS_REPOS)

        self._pixmap_repos = icone_svg_teintee(
            icone_phosphor("sign-out"), C.REC, _TAILLE_ICONE_MENU).pixmap(_TAILLE_ICONE_MENU, _TAILLE_ICONE_MENU)
        self._pixmap_survol = icone_svg_teintee(
            icone_phosphor("sign-out"), _TRAY_HOVER_FG, _TAILLE_ICONE_MENU).pixmap(_TAILLE_ICONE_MENU, _TAILLE_ICONE_MENU)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 5, 9, 5)
        lay.setSpacing(9)
        self._icone = QLabel(self)
        self._icone.setPixmap(self._pixmap_repos)
        lay.addWidget(self._icone)
        self._label = QLabel("Quitter", self)
        self._label.setObjectName("trayQuitLabel")
        self._label.setStyleSheet(f"color: {C.REC};")
        lay.addWidget(self._label)
        lay.addStretch()

    def enterEvent(self, event) -> None:
        self.setStyleSheet(self._QSS_SURVOL)
        self._icone.setPixmap(self._pixmap_survol)
        self._label.setStyleSheet(f"color: {_TRAY_HOVER_FG};")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.setStyleSheet(self._QSS_REPOS)
        self._icone.setPixmap(self._pixmap_repos)
        self._label.setStyleSheet(f"color: {C.REC};")
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.cliquee.emit()
        super().mouseReleaseEvent(event)


def _icone_point_rouge() -> QIcon:
    """Point rouge de l'en-tête « en cours » — posé aussi en mode Disabled : l'item
    est inactif (non cliquable), et Qt grise sinon son icône."""
    ratio = 2
    pixmap = QPixmap(_TAILLE_ICONE_MENU * ratio, _TAILLE_ICONE_MENU * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(C.REC))
    d = 8
    o = (_TAILLE_ICONE_MENU - d) / 2
    p.drawEllipse(int(o), int(o), d, d)
    p.end()
    icone = QIcon()
    icone.addPixmap(pixmap, QIcon.Mode.Normal)
    icone.addPixmap(pixmap, QIcon.Mode.Disabled)
    return icone


class IconeTray(QSystemTrayIcon):
    # « Installer la mise à jour X… » — câblé par `ui/maj_actions.brancher` sur la
    # même procédure que le badge de la fenêtre.
    maj_demandee = Signal()
    # Bouton « Installer » de la notification native (docs/55) : câblé par
    # `ui/maj_actions.brancher` sur `ControleurMaj.installer` — un clic, pas le popover.
    maj_installation_demandee = Signal()

    def __init__(
        self,
        machine: MachineEtats,
        config: Config,
        fenetre_principale: FenetrePrincipale,
        gestionnaire: GestionnaireDiarization | None = None,
        orch_reunion: object | None = None,
        parent: QWidget | None = None,
        gestionnaire_cr_mistral: object | None = None,
        notifications: NotificationsSysteme | None = None,
        lire_barre_sombre: Callable[[], bool | None] | None = None,
        file: GestionnaireFile | None = None,
    ) -> None:
        super().__init__(parent)
        self._machine = machine
        self._file = file
        # Fin ou pause de la file survenue pendant un enregistrement : dite à l'arrêt.
        self._bilan_en_attente: Bilan | None = None
        self._pause_en_attente = False
        self._gestionnaire_cr_mistral = gestionnaire_cr_mistral
        # Notifications natives à boutons (docs/55) ; None ⇒ `showMessage` seul.
        self._notifications = notifications
        if notifications is not None:
            notifications.demarrer(JEUX_ACTIONS)
        self._config = config
        self._fenetre_principale = fenetre_principale
        self._gestionnaire = gestionnaire
        # Type du job local en cours (« transcription » / « diarization »), noté à son
        # démarrage : le gestionnaire le remet à None AVANT d'émettre sa fin.
        self._type_job_local: str | None = None
        self._orch_reunion = orch_reunion

        self._etat_visuel = EtatVisuel.REPOS
        # (type, payload, expire_epoch_s) — messageClicked n'indique pas quelle
        # notification a été cliquée (§8) ; on mémorise la dernière émise pour
        # décider quoi faire au clic. Toute notification écrase la précédente.
        self._derniere_notif: tuple[str, object, float] | None = None
        self._evenement_pre_associe = None  # Evenement BlueMind en attente de _sur_reunion_demarree
        # Mise à jour vue pendant un enregistrement : notifiée au retour en IDLE (docs/53).
        self._maj_en_attente: tuple[str, str] | None = None
        # Version proposée par le menu (« Installer la mise à jour X… »), None sinon.
        self._maj_version: str | None = None
        # Réunion en cours d'enregistrement (titre de l'en-tête du menu).
        self._md_en_cours = None
        self._titre_cache: str | None = None

        self._timer_chrono = QTimer(self)
        self._timer_chrono.setInterval(1000)
        self._timer_chrono.timeout.connect(self._actualiser_en_tete)

        self._lire_barre_sombre = lire_barre_sombre
        self._barre_sombre: bool | None = None
        self._timer_barre = QTimer(self)
        self._timer_barre.setInterval(_PERIODE_BARRE_MS)
        self._timer_barre.timeout.connect(self._verifier_barre)

        self._construire_menu()
        self._actualiser_icone(EtatVisuel.REPOS)
        self.rafraichir_raccourcis()
        self._actualiser_libelles(machine.mode)

        machine.mode_change.connect(self._on_mode_change)
        machine.erreur.connect(self._on_erreur)
        self.activated.connect(self._on_activation)
        self.messageClicked.connect(self._on_notification_cliquee)

        # Fins de traitement a posteriori (docs/54 §4.14) : notification système quand
        # la réunion n'est pas sous les yeux, clic = ouvrir la réunion.
        if gestionnaire is not None:
            gestionnaire.demarre.connect(self._noter_job_local)
            gestionnaire.termine.connect(self._on_job_local_termine)
            gestionnaire.echoue.connect(self._on_job_local_echoue)
        if gestionnaire_cr_mistral is not None:
            gestionnaire_cr_mistral.termine.connect(
                lambda md, _s: self.notifier_fin_reunion(md, TITRE_CR_PRET))
            gestionnaire_cr_mistral.transcription_terminee.connect(
                lambda md, _s: self.notifier_fin_reunion(md, TITRE_TRANSCRIPTION_TERMINEE))

        if file is not None:
            file.change.connect(self._actualiser_ligne_file)
            file.terminee.connect(self._sur_file_terminee)
            file.en_pause.connect(self._sur_file_en_pause)

        self.setToolTip("debriefMeet")

    def _construire_menu(self) -> None:
        """Menu à 3 états (docs/54 §4.12) : toutes les entrées sont construites une
        fois, `_actualiser_libelles` ne fait que les montrer ou les cacher — DBusMenu
        (Linux) transporte la visibilité, et les connexions ne bougent jamais.

        Repos : Démarrer une réunion · Ouvrir debriefMeet · Préférences… · ── · Quitter.
        Mise à jour disponible : idem + Installer la mise à jour X… entre deux
        séparateurs. Pendant une réunion : « Titre · chrono » (inactif) · Arrêter la
        réunion · Ouvrir debriefMeet · ── · Quitter — ni Préférences ni mise à jour.
        « Exporter le diagnostic… » a quitté le tray (Préférences › Diagnostic)."""
        # macOS : PAS de `setContextMenu()` — un menu attaché s'y ouvre au clic gauche
        # ET droit (limite Qt documentée, cf. IMPLEMENTATION_SPEC §8) ; le menu est
        # affiché manuellement sur clic droit (`_on_activation`).
        # Linux : c'est l'inverse, `setContextMenu()` est OBLIGATOIRE (cf. `_LINUX`).
        # L'attache se fait en fin de méthode, une fois le menu peuplé.
        menu = QMenu()
        menu.setObjectName("trayMenu")
        menu.aboutToShow.connect(self._sur_ouverture_menu)
        self._menu = menu

        self._action_en_cours = QAction(_icone_point_rouge(), "", menu)
        self._action_en_cours.setEnabled(False)          # information, pas une action
        menu.addAction(self._action_en_cours)

        self._action_file = QAction(_icone_menu("arrows-clockwise"), "", menu)
        self._action_file.setEnabled(False)
        menu.addAction(self._action_file)
        self._sep_file = menu.addSeparator()

        self._action_demarrer = QAction(_icone_menu("record-fill"), LIBELLE_DEMARRER, menu)
        self._action_demarrer.triggered.connect(self._demarrer_reunion)
        # Rouge de la maquette sur l'icône seule : `QMenu::item` ne cible pas un item
        # précis en QSS, le texte suit la couleur commune (cf. `_LigneQuitter`).
        self._action_arreter = QAction(_icone_menu("stop", C.DANGER), LIBELLE_ARRETER, menu)
        self._action_arreter.triggered.connect(self._arreter_reunion)
        for action in (self._action_demarrer, self._action_arreter):
            # Qt masque par défaut les raccourcis dans les menus contextuels
            # (`shortcutVisibleInContextMenu`) — notre QMenu s'affiche via popup()
            # comme un menu contextuel, donc invisible sans ce forçage explicite.
            action.setShortcutVisibleInContextMenu(True)
            menu.addAction(action)

        self._action_ouvrir = QAction(_icone_menu("arrow-square-out"), LIBELLE_OUVRIR, menu)
        self._action_ouvrir.triggered.connect(self._afficher_fenetre_principale)
        menu.addAction(self._action_ouvrir)

        self._action_prefs = QAction(_icone_menu("gear"), LIBELLE_PREFERENCES, menu)
        self._action_prefs.triggered.connect(self._ouvrir_preferences)
        menu.addAction(self._action_prefs)

        self._sep_maj = menu.addSeparator()
        self._action_maj = QAction(_icone_menu("arrow-circle-up", C.ACCENT_INK), "", menu)
        self._action_maj.triggered.connect(self._installer_maj)
        menu.addAction(self._action_maj)

        menu.addSeparator()

        # Linux : le menu n'est pas dessiné par Qt, il est exporté via DBusMenu à
        # l'hôte StatusNotifierItem, qui ne transporte que libellé/icône/état — un
        # `QWidgetAction` n'y a AUCUNE représentation. L'item s'affichait donc par son
        # seul `setText()`, et l'hôte l'activait via `triggered`, signal auquel rien
        # n'était branché : « Quitter » inerte, et aucune autre porte de sortie
        # (`setQuitOnLastWindowClosed(False)`, pas d'item ailleurs) — l'utilisateur
        # devait tuer le process. Constaté chez l'utilisateur Linux le 2026-08-24.
        # Le widget rouge maison n'a de sens que là où Qt rend le menu lui-même.
        action_quitter: QAction
        if _LINUX:
            action_quitter = QAction(_icone_menu("sign-out", C.REC), LIBELLE_QUITTER, menu)
        else:
            ligne_quitter = _LigneQuitter(menu)
            ligne_quitter.cliquee.connect(menu.close)
            ligne_quitter.cliquee.connect(self.quitter)
            action_quitter = QWidgetAction(menu)
            action_quitter.setText(LIBELLE_QUITTER)  # accessibilité + tests ; rendu par le widget
            action_quitter.setDefaultWidget(ligne_quitter)
        # Branché dans les deux cas. `QWidgetAction` n'émet pas `triggered` quand on
        # clique son widget (d'où le câblage sur `cliquee` ci-dessus), donc pas de
        # double sortie ; mais tout autre chemin d'activation — hôte de menu externe,
        # navigation clavier, `trigger()` — passe par là et n'aboutissait nulle part.
        action_quitter.triggered.connect(self.quitter)
        menu.addAction(action_quitter)
        self._action_quitter = action_quitter

        if _LINUX:
            # Conséquence assumée : sous GNOME le clic gauche ouvre le menu au lieu
            # d'ouvrir la fenêtre. C'est la convention du bureau ; l'action principale
            # de l'état (Démarrer / Arrêter) est en tête et en gras (`defaultAction`).
            self.setContextMenu(menu)

    def entrees_visibles(self) -> list[str]:
        """Libellés du menu tels qu'affichés, séparateurs compris (« ── ») — pour les
        tests et les rendus de vérification."""
        out: list[str] = []
        for action in self._menu.actions():
            if not action.isVisible():
                continue
            out.append("──" if action.isSeparator() else action.text())
        return out

    def action_visible(self, libelle: str) -> QAction:
        """L'entrée VISIBLE qui porte ce libellé (début du texte pour l'en-tête et la
        mise à jour, dont le texte varie)."""
        for action in self._menu.actions():
            if action.isVisible() and not action.isSeparator() and action.text().startswith(libelle):
                return action
        raise LookupError(libelle)

    def definir_maj_disponible(self, version: str | None) -> None:
        """Version proposée par « Installer la mise à jour X… » (None : aucune).
        Jamais affichée pendant une réunion (docs/54 §4.12)."""
        self._maj_version = version or None
        self._actualiser_libelles(self._machine.mode)

    def _installer_maj(self) -> None:
        self._afficher_fenetre_principale()
        self.maj_demandee.emit()

    def _demarrer_reunion(self) -> None:
        if not self._machine.est_actif:
            self._machine.toggle_reunion()

    def _arreter_reunion(self) -> None:
        if self._machine.est_actif:
            self._machine.toggle_reunion()

    def _on_mode_change(self, mode: Mode) -> None:
        if mode is Mode.IDLE:
            self._md_en_cours = None
            self._titre_cache = None
        self._actualiser_libelles(mode)
        logger.debug("Tray: mode → %s", mode.name)
        if mode is Mode.IDLE and self._maj_en_attente is not None:
            version, notes_url = self._maj_en_attente
            self._maj_en_attente = None
            self.notifier_maj_disponible(version, notes_url)
        if mode is Mode.IDLE:
            bilan, self._bilan_en_attente = self._bilan_en_attente, None
            pause, self._pause_en_attente = self._pause_en_attente, False
            if bilan is not None:
                self._notifier_bilan(bilan)
            if pause:
                self._notifier_pause()

    def definir_etat_visuel(self, etat: EtatVisuel) -> None:
        """Met à jour la couleur de l'icône selon l'état d'activité."""
        self._etat_visuel = etat
        self._actualiser_icone(etat)
        logger.debug("Tray: état visuel → %s", etat.name)

    def _on_erreur(self, message: str) -> None:
        logger.warning("Erreur mode : %s", message)

    def _on_activation(self, raison: QSystemTrayIcon.ActivationReason) -> None:
        if raison == QSystemTrayIcon.ActivationReason.Trigger:
            self._afficher_fenetre_principale()
        elif raison == QSystemTrayIcon.ActivationReason.Context and not _LINUX:
            # Sous Linux le menu est attaché : l'hôte l'affiche lui-même, un popup
            # manuel en ouvrirait un second par-dessus.
            self._menu.popup(QCursor.pos())

    def _actualiser_icone(self, etat: EtatVisuel) -> None:
        """Seules les icônes à pastille dépendent de la barre lue : au repos, c'est le
        template que macOS reteint lui-même, écran par écran — le garder tel quel."""
        if etat in PASTILLES and self._lire_barre_sombre is not None:
            self._barre_sombre = self._lire_barre_sombre()
            self._timer_barre.start()
            self.setIcon(icone_wavemark_pour_etat(etat, barre_sombre=self._barre_sombre))
            return
        self._timer_barre.stop()
        self.setIcon(icone_wavemark_pour_etat(etat))

    def _verifier_barre(self) -> None:
        if self._lire_barre_sombre() != self._barre_sombre:
            self._actualiser_icone(self._etat_visuel)

    def _actualiser_libelles(self, mode: Mode) -> None:
        """Montre les entrées de l'état courant (docs/54 §4.12)."""
        en_reunion = mode is not Mode.IDLE
        maj = self._maj_version is not None and not en_reunion
        self._action_en_cours.setVisible(en_reunion)
        self._action_demarrer.setVisible(not en_reunion)
        self._action_arreter.setVisible(en_reunion)
        self._action_prefs.setVisible(not en_reunion)
        self._sep_maj.setVisible(maj)
        self._action_maj.setVisible(maj)
        self._action_maj.setText(libelle_maj(self._maj_version) if maj else "")
        self._actualiser_ligne_file()
        # L'action principale de l'état, en gras (maquette : Démarrer / Arrêter).
        self._menu.setDefaultAction(self._action_arreter if en_reunion else self._action_demarrer)
        if en_reunion:
            self._actualiser_en_tete()
            self._timer_chrono.start()
        else:
            self._timer_chrono.stop()
            self._action_en_cours.setText("")

    def _titre_en_cours(self) -> str:
        md = self._md_en_cours
        if md is None:
            return "Réunion en cours"

        from debrief_meet.core.fichiers import (
            date_heure_reunion, resoudre_chemin_reunion, titre_reunion)
        # Le dossier est renommé juste après le démarrage quand la réunion vient d'une
        # notification BlueMind (`_sur_reunion_demarree`) : re-résolution par préfixe.
        md = resoudre_chemin_reunion(Path(str(md)))
        return titre_reunion(md) or titre_par_defaut(date_heure_reunion(md))

    def _actualiser_en_tete(self) -> None:
        """Chaque seconde pendant une réunion : ne relit pas le fichier (le titre est
        mis en cache au démarrage et à chaque ouverture du menu), reformate le chrono."""
        if self._machine.mode is Mode.IDLE:
            return
        if self._titre_cache is None:
            self._titre_cache = self._titre_en_cours()
        self._action_en_cours.setText(
            libelle_en_cours(self._titre_cache, self._machine.elapsed_seconds()))

    def _sur_ouverture_menu(self) -> None:
        self._titre_cache = None        # le titre a pu être modifié depuis
        self._actualiser_en_tete()
        self._actualiser_ligne_file()

    def _actualiser_ligne_file(self) -> None:
        """Où en est la file, au repos seulement : pendant une réunion, l'en-tête du
        menu est celui de l'enregistrement."""
        texte = "" if self._machine.est_actif else self._texte_file()
        self._action_file.setText(texte.replace("&", "&&"))      # « & » = mnémonique
        self._action_file.setVisible(bool(texte))
        self._sep_file.setVisible(bool(texte))

    def _texte_file(self) -> str:
        if self._file is None:
            return ""
        courant, pause = self._file.en_cours(), self._file.pause()
        n = len(self._file.en_attente())
        if courant is not None:
            return textes_file.ligne_menu(
                textes_file.titre_en_cours(courant, _titre_reunion(courant.md)), n)
        if pause is not None and n:
            return textes_file.ligne_menu(textes_file.titre_pause(pause.erreur.categorie), n)
        return textes_file.nombre_en_attente(n) if n else ""

    def definir_reunion_en_cours(self, fichier: object) -> None:
        """Le `transcription.md` de la réunion qui démarre (relayé par
        `_sur_reunion_demarree`), dont le menu affiche le titre."""
        self._md_en_cours = fichier
        self._titre_cache = None
        self._actualiser_en_tete()

    def _ouvrir_preferences(self) -> None:
        self._fenetre_principale.afficher_preferences()
        self._afficher_fenetre_principale()

    def quitter(self) -> None:
        """« Quitter » du menu. Pendant un enregistrement ou si des traitements
        attendent, on demande d'abord — garde partagée avec « Redémarrer maintenant »
        (`ui/sortie.py`)."""
        if self._fenetre_principale.confirmer_sortie():
            QApplication.quit()

    def _afficher_fenetre_principale(self) -> None:
        self._fenetre_principale.show()
        self._fenetre_principale.raise_()
        self._fenetre_principale.activateWindow()

    def rafraichir_raccourcis(self) -> None:
        """Affiche le raccourci réel de la réunion (⌃⌥⌘R sur macOS, Ctrl+Alt+R sous
        Windows, celui des Préférences s'il a été changé) sur Démarrer ET Arrêter —
        purement décoratif, la capture réelle est faite par l'adaptateur de l'OS
        (docs/28). Qt le rend dans la notation de la plateforme."""
        sequence = QKeySequence.fromString(self._config.get(CLE_RACCOURCI) or "")
        self._action_demarrer.setShortcut(sequence)
        self._action_arreter.setShortcut(sequence)

    # ── Fins de traitement (docs/54 §4.14) ──────────────────────────────────────

    def _noter_job_local(self, _md: object) -> None:
        if self._gestionnaire is not None:
            self._type_job_local = self._gestionnaire.type_job_en_cours()

    def _on_job_local_termine(self, md: object, _sortie: object) -> None:
        titre = (TITRE_TRANSCRIPTION_TERMINEE if self._type_job_local == "transcription"
                 else TITRE_LOCUTEURS_IDENTIFIES)
        self._type_job_local = None
        self.notifier_fin_reunion(md, titre)

    def _on_job_local_echoue(self, md: object, _message: str) -> None:
        titre = (TITRE_TRANSCRIPTION_ECHOUEE if self._type_job_local == "transcription"
                 else TITRE_LOCUTEURS_ECHOUEE)
        self._type_job_local = None
        self.notifier_fin_reunion(md, titre, echec=True)

    def notifier_fin_reunion(self, md: object, titre: str, echec: bool = False) -> None:
        """Notification système d'un traitement fini sur la réunion `md` — même règle
        que la pastille de l'icône : rien si la fenêtre MONTRE déjà cette réunion
        (`FenetrePrincipale.montre_reunion`), jamais pendant un enregistrement, et
        seulement si le réglage Notifications est actif. Le clic ouvre la réunion."""
        if md is None or not self._config.get("notifications"):
            return
        if self._machine.est_actif:
            return
        chemin = Path(str(md))
        if self._dit_par_la_file(chemin):
            return
        montre = getattr(self._fenetre_principale, "montre_reunion", None)
        if montre is not None and montre(chemin):
            return
        derniere = ("ouvrir", chemin, time.time() + 3600)
        titre_md = _titre_reunion(chemin)
        boutons: tuple = ()
        if not echec and titre == TITRE_CR_PRET:
            boutons = ((ACTION_COPIER_CR, lambda: self._copier_cr(chemin)),
                       (ACTION_OUVRIR, lambda: self._executer_clic(derniere)))
        elif not echec and titre == TITRE_TRANSCRIPTION_TERMINEE and self._cr_mistral_disponible():
            boutons = ((ACTION_GENERER_CR, lambda: self._generer_cr(chemin)),)
        from debrief_meet.core.fichiers import duree_reunion, formater_duree
        duree = duree_reunion(chemin)
        self._publier(
            titre, f"« {titre_md} » — cliquez pour ouvrir la réunion.",
            EtatVisuel.ERREUR if echec else EtatVisuel.TERMINE, 8000, derniere,
            texte_natif=titre_md if duree is None else f"{titre_md} · {formater_duree(duree)}",
            boutons=boutons)

    # ── File de traitements (ticket #20) ────────────────────────────────────────

    def _dit_par_la_file(self, md: Path) -> bool:
        """Étape intermédiaire, pause, ou réunion d'un lot : pas de notification à elle."""
        from debrief_meet.core.fichiers import identite_reunion
        fin = self._file.derniere_fin() if self._file is not None else None
        return (fin is not None and fin.identite == identite_reunion(md)
                and (not fin.finale or fin.lot > 1))

    @Slot(object)
    def _sur_file_terminee(self, bilan: Bilan) -> None:
        fin = self._file.derniere_fin()
        if bilan.total == 1 and (fin is None or fin.lot == 1):
            return                       # une seule réunion : sa notification habituelle
        if self._machine.est_actif:
            deja = self._bilan_en_attente
            self._bilan_en_attente = bilan if deja is None else Bilan(
                deja.total + bilan.total, deja.echecs + bilan.echecs)
            return
        self._notifier_bilan(bilan)

    def _notifier_bilan(self, bilan: Bilan) -> None:
        if not self._config.get("notifications"):
            return
        texte = textes_file.texte_bilan(bilan.total, [_titre_reunion(md) for md in bilan.echecs])
        derniere = (("ouvrir", bilan.echecs[0], time.time() + 3600) if bilan.echecs
                    else ("fenetre", None, 0.0))
        self._publier(
            "File terminée", f"{texte} Cliquez pour ouvrir.",
            EtatVisuel.ERREUR if bilan.echecs else EtatVisuel.TERMINE, 8000, derniere,
            texte_natif=texte,
            boutons=((ACTION_VOIR_ECHEC, lambda: self._executer_clic(derniere)),)
            if bilan.echecs else ())

    @Slot(object)
    def _sur_file_en_pause(self, _erreur: object) -> None:
        if self._machine.est_actif:
            self._pause_en_attente = True
            return
        self._notifier_pause()

    def _notifier_pause(self) -> None:
        pause = self._file.pause()
        if pause is None or not self._config.get("notifications"):
            return                       # reprise entre-temps
        categorie = pause.erreur.categorie
        texte = textes_file.texte_notification_pause(categorie, len(self._file.en_attente()))
        geste = textes_file.PAUSES[categorie].geste
        cle = geste[1] if geste else textes_file.REPRENDRE
        self._publier(
            "File en pause", f"{texte} Cliquez pour ouvrir.", EtatVisuel.ERREUR, 12000,
            ("fenetre", None, 0.0), texte_natif=texte,
            boutons=((ACTIONS_PAUSE[cle], lambda: self._agir_sur_la_file(cle)),))

    def _agir_sur_la_file(self, cle: str) -> None:
        self._afficher_fenetre_principale()
        self._fenetre_principale.agir_sur_la_file(cle)

    # ── Notifications micro (robustesse hot-plug, docs/25) ──────────────────────

    def notifier_micro_perdu(self, message: str) -> None:
        if not self._config.get("notifications"):
            return
        self._publier("Micro perdu", message, EtatVisuel.ERREUR, 8000)

    def notifier_micro_muet(self, message: str) -> None:
        """Réunion enregistrée sans un son de micro (docs/44 §8.7) — le seul canal qui
        prévienne l'utilisateur avant qu'il ne découvre un compte-rendu vide."""
        if not self._config.get("notifications"):
            return
        self._publier("Aucun son capté", message, EtatVisuel.ERREUR, 12000)

    def notifier_micro_retabli(self, message: str) -> None:
        if not self._config.get("notifications"):
            return
        self._publier("Micro rétabli", message, EtatVisuel.TERMINE, 8000)

    # ── Notification F3 — début de réunion (docs/40 §8) ─────────────────────────

    def notifier_reunion_due(self, evt: object) -> None:
        if not self._config.get("notifications"):
            return
        avance = int(self._config.get("bluemind_notif_avance_min") or 5)
        expire = evt.debut_ms / 1000 + 600  # début + 10 min (§8)
        derniere = ("reunion", evt, expire)
        self._publier(
            f"« {evt.titre} »", f"Commence dans {avance} min — cliquez pour enregistrer.",
            EtatVisuel.REPOS, 10_000, derniere,
            titre_natif=f"{evt.titre} — dans {avance} min",
            texte_natif=texte_rappel_natif(evt),
            boutons=((ACTION_DEMARRER, lambda: self._executer_clic(derniere)),
                     (ACTION_IGNORER, _rien)))

    # ── Notification « mise à jour disponible » (docs/53) ────────────────────────

    def notifier_maj_disponible(self, version: str, notes_url: str = "") -> None:
        """Gardée par `notifications` ; jamais pendant un enregistrement (différée au
        retour en IDLE — on ne distrait pas en réunion). Le clic ouvre la fenêtre
        principale, où le badge de la toolbar lance l'installation."""
        if not self._config.get("notifications"):
            return
        if self._machine.est_actif:
            self._maj_en_attente = (version, notes_url)
            return
        self._maj_en_attente = None
        from debrief_meet.core import mise_a_jour
        self._publier(
            "Mise à jour disponible",
            f"debriefMeet {version} est prête — cliquez pour ouvrir et installer.",
            EtatVisuel.REPOS, 10_000, ("maj", version, time.time() + 3600),
            titre_natif=f"debriefMeet {version} est disponible",
            texte_natif=(TEXTE_MAJ_NATIF if mise_a_jour.installation_possible()
                         else TEXTE_MAJ_NATIF_MANUEL),
            boutons=((ACTION_INSTALLER, self._installer_maj_depuis_notification),
                     (ACTION_PLUS_TARD, _rien)))

    def _sur_reunion_demarree(self, fichier: object) -> None:
        """Câblée sur `OrchestrateurReunion.reunion_demarree` — pré-associe le
        fichier tout juste créé si l'enregistrement vient du clic sur une
        notification F3 (§8). Donne aussi au menu le titre de la réunion en cours."""
        self.definir_reunion_en_cours(fichier)
        evt = self._evenement_pre_associe
        self._evenement_pre_associe = None
        if evt is None:
            return

        from debrief_meet.core.bluemind.association import associer_evenement
        from debrief_meet.core.fichiers import renommer_dossier_reunion

        md = Path(str(fichier))
        associer_evenement(md, evt)
        # Le dossier a normalement déjà été créé titré par `_demarrer()` (docs/43
        # §5.2/§6.3, via `definir_evenement_pre_associe`) — ceci est donc un no-op ;
        # gardé pour rester correct même si l'orchestrateur n'a pas reçu l'événement.
        renommer_dossier_reunion(md, evt.titre)

    # ── Publication : native à boutons, ou repli showMessage (docs/55) ──────────

    def _publier(self, titre: str, texte: str, etat: EtatVisuel, duree_ms: int,
                 derniere: tuple | None = None, *, titre_natif: str | None = None,
                 texte_natif: str | None = None, boutons: tuple = ()) -> None:
        """Publie une notification. `titre`/`texte` : version `showMessage` (le texte
        dit ce que fait le clic, faute de bouton) ; `*_natif` : version de la maquette,
        quand les boutons le disent. `derniere` : ce que fait le clic sur le corps
        (même tuple que `_derniere_notif`). `boutons` : `(ActionNotification, effet)`.
        Les gardes (réglage, réunion en cours) restent chez l'appelant : le natif ne
        change que le transport."""
        natif = self._notifications
        if natif is not None and natif.disponible():
            effets = {action.identifiant: effet for action, effet in boutons}

            def sur_action(identifiant: str) -> None:
                if identifiant == ACTION_DEFAUT:
                    self._executer_clic(derniere)
                    return
                effet = effets.get(identifiant)
                if effet is None:
                    logger.warning("Bouton de notification inconnu : %s", identifiant)
                    return
                effet()

            notif = NotificationNative(titre_natif or titre, texte_natif or texte,
                                       tuple(action for action, _ in boutons))
            if natif.publier(notif, sur_action,
                             lambda: self._publier_repli(titre, texte, etat, duree_ms, derniere)):
                return
        self._publier_repli(titre, texte, etat, duree_ms, derniere)

    def _publier_repli(self, titre: str, texte: str, etat: EtatVisuel, duree_ms: int,
                       derniere: tuple | None) -> None:
        # `messageClicked` ne dit pas quelle notification a été cliquée : on mémorise
        # la dernière émise (toute notification écrase la précédente).
        self._derniere_notif = derniere
        self.showMessage(titre, texte, icone_wavemark_pour_etat(etat), duree_ms)

    def _cr_mistral_disponible(self) -> bool:
        g = self._gestionnaire_cr_mistral
        return g is not None and bool(getattr(g, "disponible", lambda: True)())

    def _copier_cr(self, chemin) -> None:
        from debrief_meet.core.fichiers import resoudre_chemin_reunion
        if not self._fenetre_principale.copier_cr(resoudre_chemin_reunion(chemin)):
            logger.info("« Copier le CR » depuis une notification : plus de CR pour %s", chemin)

    def _generer_cr(self, chemin) -> None:
        from debrief_meet.core.fichiers import resoudre_chemin_reunion
        self._afficher_fenetre_principale()
        self._fenetre_principale.generer_cr(resoudre_chemin_reunion(chemin))

    def _installer_maj_depuis_notification(self) -> None:
        """Bouton « Installer » : l'installation part (« en un clic »), là où l'entrée
        du menu (`_installer_maj`) ouvre le popover."""
        self._afficher_fenetre_principale()
        self.maj_installation_demandee.emit()

    def _on_notification_cliquee(self) -> None:
        self._executer_clic(self._derniere_notif)

    def _executer_clic(self, derniere: tuple | None) -> None:
        """Clic sur le corps d'une notification (repli `messageClicked` ou natif)."""
        if derniere is not None:
            type_notif, payload, expire = derniere
            if type_notif == "reunion" and time.time() <= expire:
                self._demarrer_reunion_pre_associee(payload)
                return
            if type_notif in ("maj", "fenetre"):
                self._afficher_fenetre_principale()
                return
            if type_notif == "ouvrir":
                from debrief_meet.core.fichiers import resoudre_chemin_reunion
                # Le dossier a pu être renommé depuis (association, titre) : préfixe.
                self._fenetre_principale.selectionner_reunion(resoudre_chemin_reunion(payload))
                self._afficher_fenetre_principale()
                return
        # Toute autre notification (ou une notif « reunion » expirée) : comportement
        # historique — cibler le dernier job de diarization/transcription terminé.
        cible = self._gestionnaire.dernier_termine() if self._gestionnaire else None
        self._fenetre_principale.selectionner_reunion(cible)
        self._afficher_fenetre_principale()

    def _demarrer_reunion_pre_associee(self, evt: object) -> None:
        if self._machine.est_actif:
            self._publier("Réunion", "Un enregistrement est déjà en cours.",
                          EtatVisuel.ERREUR, 6000)
            return
        self._evenement_pre_associe = evt
        if self._orch_reunion is not None:
            self._orch_reunion.definir_evenement_pre_associe(evt)
        if not self._machine.toggle_reunion():
            self._evenement_pre_associe = None
