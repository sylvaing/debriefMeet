from __future__ import annotations

import logging
import sys
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QCursor, QIcon, QKeySequence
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
from debrief_meet.core.modes import EtatVisuel, MachineEtats, Mode
from debrief_meet.ui.export_diagnostic import exporter_et_informer
from debrief_meet.ui import dialogues
from debrief_meet.ui.etat_icone import icone_wavemark_pour_etat
from debrief_meet.ui.fenetre_principale import FenetrePrincipale
from debrief_meet.ui.gestionnaire_diarization import GestionnaireDiarization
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

# mode → (libellé en cours, libellé au repos, clé de raccourci, icône, méthode de bascule)
# Réunion seule depuis le retrait de la Dictée et du Journal (docs/54 §5) ; la table
# reste en place jusqu'au menu à 3 états de docs/54 §4.12 (chantier 6).
_MODES_MENU = {
    Mode.REUNION: ("⏹ Arrêter Réunion", "Démarrer Réunion", "raccourci_reunion", "users-three", "toggle_reunion"),
}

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


class IconeTray(QSystemTrayIcon):
    def __init__(
        self,
        machine: MachineEtats,
        config: Config,
        fenetre_principale: FenetrePrincipale,
        gestionnaire: GestionnaireDiarization | None = None,
        orch_reunion: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._machine = machine
        self._config = config
        self._fenetre_principale = fenetre_principale
        self._gestionnaire = gestionnaire
        self._orch_reunion = orch_reunion

        self._etat_visuel = EtatVisuel.REPOS
        # (type, payload, expire_epoch_s) — messageClicked n'indique pas quelle
        # notification a été cliquée (§8) ; on mémorise la dernière émise pour
        # décider quoi faire au clic. Toute notification écrase la précédente.
        self._derniere_notif: tuple[str, object, float] | None = None
        self._evenement_pre_associe = None  # Evenement BlueMind en attente de _sur_reunion_demarree
        # Mise à jour vue pendant un enregistrement : notifiée au retour en IDLE (docs/53).
        self._maj_en_attente: tuple[str, str] | None = None

        self._construire_menu()
        self._actualiser_icone(EtatVisuel.REPOS)
        self.rafraichir_raccourcis()

        machine.mode_change.connect(self._on_mode_change)
        machine.erreur.connect(self._on_erreur)
        self.activated.connect(self._on_activation)
        self.messageClicked.connect(self._on_notification_cliquee)

        # Notification macOS de fin de diarization + clic → ouvre l'Historique (doc 09 §5).
        if gestionnaire is not None:
            gestionnaire.termine.connect(self._on_diar_termine)
            gestionnaire.echoue.connect(self._on_diar_echoue)

        self.setToolTip("debriefMeet")

    def _construire_menu(self) -> None:
        # macOS : PAS de `setContextMenu()` — un menu attaché s'y ouvre au clic gauche
        # ET droit (limite Qt documentée, cf. IMPLEMENTATION_SPEC §8) ; le menu est
        # affiché manuellement sur clic droit (`_on_activation`).
        # Linux : c'est l'inverse, `setContextMenu()` est OBLIGATOIRE (cf. `_LINUX`).
        # L'attache se fait en fin de méthode, une fois le menu peuplé.
        menu = QMenu()
        menu.setObjectName("trayMenu")
        self._menu = menu

        self._actions_modes: dict[Mode, QAction] = {}
        for mode, (_actif, repos, _cle, icone, bascule) in _MODES_MENU.items():
            action = QAction(_icone_menu(icone), repos, menu)
            action.triggered.connect(getattr(self._machine, bascule))
            # Qt masque par défaut les raccourcis dans les menus contextuels
            # (`shortcutVisibleInContextMenu`) — notre QMenu s'affiche via popup()
            # comme un menu contextuel, donc invisible sans ce forçage explicite.
            action.setShortcutVisibleInContextMenu(True)
            menu.addAction(action)
            self._actions_modes[mode] = action

        menu.addSeparator()

        action_ouvrir = QAction(_icone_menu("arrow-square-out"), "Ouvrir debriefMeet", menu)
        action_ouvrir.triggered.connect(self._afficher_fenetre_principale)
        menu.addAction(action_ouvrir)
        menu.setDefaultAction(action_ouvrir)  # mis en avant (ordre spec §8) : gras, plus de fond permanent

        action_prefs = QAction(_icone_menu("gear"), "Préférences…", menu)
        action_prefs.triggered.connect(self._ouvrir_preferences)
        menu.addAction(action_prefs)

        action_diagnostic = QAction(_icone_menu("bug"), "Exporter le diagnostic…", menu)
        action_diagnostic.triggered.connect(self._exporter_diagnostic)
        menu.addAction(action_diagnostic)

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
            action_quitter = QAction(_icone_menu("sign-out", C.REC), "Quitter", menu)
        else:
            ligne_quitter = _LigneQuitter(menu)
            ligne_quitter.cliquee.connect(menu.close)
            ligne_quitter.cliquee.connect(self.quitter)
            action_quitter = QWidgetAction(menu)
            action_quitter.setText("Quitter")  # accessibilité + tests ; rendu par le widget
            action_quitter.setDefaultWidget(ligne_quitter)
        # Branché dans les deux cas. `QWidgetAction` n'émet pas `triggered` quand on
        # clique son widget (d'où le câblage sur `cliquee` ci-dessus), donc pas de
        # double sortie ; mais tout autre chemin d'activation — hôte de menu externe,
        # navigation clavier, `trigger()` — passe par là et n'aboutissait nulle part.
        action_quitter.triggered.connect(self.quitter)
        menu.addAction(action_quitter)

        if _LINUX:
            # Conséquence assumée : sous GNOME le clic gauche ouvre le menu au lieu
            # d'ouvrir la fenêtre. C'est la convention du bureau, et « Ouvrir
            # debriefMeet » est le `defaultAction` du menu (en tête, en gras).
            self.setContextMenu(menu)

    def _on_mode_change(self, mode: Mode) -> None:
        self._actualiser_libelles(mode)
        logger.debug("Tray: mode → %s", mode.name)
        if mode is Mode.IDLE and self._maj_en_attente is not None:
            version, notes_url = self._maj_en_attente
            self._maj_en_attente = None
            self.notifier_maj_disponible(version, notes_url)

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
        self.setIcon(icone_wavemark_pour_etat(etat))

    def _actualiser_libelles(self, mode: Mode) -> None:
        """La table 4×6 d'origine se réduisait à deux règles."""
        for m, action in self._actions_modes.items():
            actif, repos, _cle, _icone, _bascule = _MODES_MENU[m]
            action.setText(actif if mode is m else repos)
            action.setEnabled(mode is m or mode is Mode.IDLE)

    def _ouvrir_preferences(self) -> None:
        self._fenetre_principale.afficher_preferences()
        self._afficher_fenetre_principale()

    def quitter(self) -> None:
        """« Quitter » du menu. Pendant un enregistrement, on demande d'abord (docs/54
        §4.9, proposition de la maquette retenue — à valider) : quitter arrêtait la
        réunion sans prévenir. « Arrêter et quitter » passe par l'arrêt NORMAL de la
        réunion (durée écrite, audio finalisé) avant de quitter."""
        if self._machine.est_actif:
            if not self._confirmer_quitter_pendant_enregistrement():
                return
            if self._machine.est_actif:      # l'enregistrement a pu finir entre-temps
                self._machine.toggle_reunion()
        QApplication.quit()

    def _confirmer_quitter_pendant_enregistrement(self) -> bool:
        # Le dialogue est un overlay de la fenêtre principale (docs/50) : elle doit être
        # visible pour qu'on le voie, y compris quand on quitte depuis le tray.
        self._afficher_fenetre_principale()
        return dialogues.confirmer(
            self._fenetre_principale, titre="Une réunion est en cours d’enregistrement",
            description="Quitter debriefMeet arrête l’enregistrement. L’audio déjà capté "
            "est conservé.",
            label_action="Arrêter et quitter", label_annuler="Continuer", icone="record-fill",
            intention=dialogues.Intention.DESTRUCTIF)

    def _afficher_fenetre_principale(self) -> None:
        self._fenetre_principale.show()
        self._fenetre_principale.raise_()
        self._fenetre_principale.activateWindow()

    def rafraichir_raccourcis(self) -> None:
        """Affiche les glyphes de raccourcis (⌃⌥⌘D…) dans le menu — purement décoratif,
        la capture réelle est faite par l'adaptateur Carbon (docs/28)."""
        for mode, action in self._actions_modes.items():
            cle = _MODES_MENU[mode][2]
            action.setShortcut(QKeySequence.fromString(self._config.get(cle) or ""))

    def _exporter_diagnostic(self) -> None:
        """Doit marcher même quand tout le reste est cassé (docs/31 §3.6) — d'où le
        chemin de code partagé avec le bouton de Préférences › Journalisation, plutôt
        qu'une délégation de l'un à l'autre."""
        exporter_et_informer(self._fenetre_principale)

    # ── Notifications de diarization ────────────────────────────────────────────

    def _on_diar_termine(self, md: object, _sortie: object) -> None:
        nom = getattr(getattr(md, "parent", None), "name", None) or str(md)
        self._derniere_notif = None
        self.showMessage(
            "Locuteurs générés",
            f"« {nom} » — cliquez pour ouvrir l'Historique.",
            icone_wavemark_pour_etat(EtatVisuel.TERMINE), 8000)

    def _on_diar_echoue(self, md: object, _message: str) -> None:
        nom = getattr(getattr(md, "parent", None), "name", None) or str(md)
        self._derniere_notif = None
        self.showMessage(
            "Diarization échouée",
            f"La génération des locuteurs de « {nom} » a échoué.",
            icone_wavemark_pour_etat(EtatVisuel.ERREUR), 8000)

    # ── Notifications micro (robustesse hot-plug, docs/25) ──────────────────────

    def notifier_micro_perdu(self, message: str) -> None:
        if not self._config.get("notifications"):
            return
        self._derniere_notif = None
        self.showMessage("Micro perdu", message, icone_wavemark_pour_etat(EtatVisuel.ERREUR), 8000)

    def notifier_micro_muet(self, message: str) -> None:
        """Réunion enregistrée sans un son de micro (docs/44 §8.7) — le seul canal qui
        prévienne l'utilisateur avant qu'il ne découvre un compte-rendu vide."""
        if not self._config.get("notifications"):
            return
        self._derniere_notif = None
        self.showMessage("Aucun son capté", message,
                         icone_wavemark_pour_etat(EtatVisuel.ERREUR), 12000)

    def notifier_micro_retabli(self, message: str) -> None:
        if not self._config.get("notifications"):
            return
        self._derniere_notif = None
        self.showMessage("Micro rétabli", message, icone_wavemark_pour_etat(EtatVisuel.TERMINE), 8000)

    # ── Notification F3 — début de réunion (docs/40 §8) ─────────────────────────

    def notifier_reunion_due(self, evt: object) -> None:
        if not self._config.get("notifications"):
            return
        avance = int(self._config.get("bluemind_notif_avance_min") or 5)
        expire = evt.debut_ms / 1000 + 600  # début + 10 min (§8)
        self._derniere_notif = ("reunion", evt, expire)
        self.showMessage(
            f"« {evt.titre} »",
            f"Commence dans {avance} min — cliquez pour enregistrer.",
            icone_wavemark_pour_etat(EtatVisuel.REPOS), 10_000)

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
        self._derniere_notif = ("maj", version, time.time() + 3600)
        self.showMessage(
            "Mise à jour disponible",
            f"debriefMeet {version} est prête — cliquez pour ouvrir et installer.",
            icone_wavemark_pour_etat(EtatVisuel.REPOS), 10_000)

    def _sur_reunion_demarree(self, fichier: object) -> None:
        """Câblée sur `OrchestrateurReunion.reunion_demarree` — pré-associe le
        fichier tout juste créé si l'enregistrement vient du clic sur une
        notification F3 (§8)."""
        evt = self._evenement_pre_associe
        self._evenement_pre_associe = None
        if evt is None:
            return
        from pathlib import Path

        from debrief_meet.core.bluemind.association import associer_evenement
        from debrief_meet.core.fichiers import renommer_dossier_reunion

        md = Path(str(fichier))
        associer_evenement(md, evt)
        # Le dossier a normalement déjà été créé titré par `_demarrer()` (docs/43
        # §5.2/§6.3, via `definir_evenement_pre_associe`) — ceci est donc un no-op ;
        # gardé pour rester correct même si l'orchestrateur n'a pas reçu l'événement.
        renommer_dossier_reunion(md, evt.titre)

    def _on_notification_cliquee(self) -> None:
        if self._derniere_notif is not None:
            type_notif, payload, expire = self._derniere_notif
            if type_notif == "reunion" and time.time() <= expire:
                self._demarrer_reunion_pre_associee(payload)
                return
            if type_notif == "maj":
                self._afficher_fenetre_principale()
                return
        # Toute autre notification (ou une notif « reunion » expirée) : comportement
        # historique — cibler le dernier job de diarization/transcription terminé.
        cible = self._gestionnaire.dernier_termine() if self._gestionnaire else None
        self._fenetre_principale.selectionner_reunion(cible)
        self._afficher_fenetre_principale()

    def _demarrer_reunion_pre_associee(self, evt: object) -> None:
        if self._machine.est_actif:
            self.showMessage(
                "Réunion", "Un enregistrement est déjà en cours.",
                icone_wavemark_pour_etat(EtatVisuel.ERREUR), 6000)
            return
        self._evenement_pre_associe = evt
        if self._orch_reunion is not None:
            self._orch_reunion.definir_evenement_pre_associe(evt)
        if not self._machine.toggle_reunion():
            self._evenement_pre_associe = None
