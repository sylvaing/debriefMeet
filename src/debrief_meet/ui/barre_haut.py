"""Barre du haut de la fenêtre (docs/54 §4.1) — remplace les onglets et la barre
d'action de la page Réunion.

De gauche à droite : logo + « debriefMeet » + version (+ « Sur cet ordinateur » en
mode local), emplacement du badge de mise à jour (posé par `FenetrePrincipale`),
recherche, bouton principal « Démarrer une réunion » / « Arrêter · HH:MM:SS »,
engrenage. Dans les Préférences, la barre devient « ← Réunions » + titre.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QWidget,
)

from debrief_meet import __version__
from debrief_meet.core.modes import Mode
from debrief_meet.ui.dates_fr import formater_chrono_long
from debrief_meet.ui.icones import _ratio_ecran, icone_phosphor, icone_svg_teintee
from debrief_meet.ui.theme import C, MONO, SANS
from debrief_meet.ui.wavemark import wavemark_icon

LIBELLE_DEMARRER = "Démarrer une réunion"
LIBELLE_ARRETER = "Arrêter"
HAUTEUR_BARRE = 58

_STYLE_DEMARRER = (
    f"QPushButton#boutonEnregistrement {{ background: {C.ACCENT}; color: #FFFFFF; border: none;"
    f" border-radius: 8px; height: 38px; padding: 0 16px; font-size: 14px; font-weight: 600; }}"
    f"QPushButton#boutonEnregistrement:hover {{ background: {C.ACCENT_INK}; }}")
_STYLE_ARRETER = (
    f"QPushButton#boutonEnregistrement {{ background: {C.REC_BOUTON}; color: #FFFFFF; border: none;"
    f" border-radius: 8px; height: 38px; padding: 0 16px; font-size: 14px; font-weight: 600; }}")


def _icone_forme(forme: str, taille: int = 14) -> QIcon:
    """Point blanc (démarrer) ou carré blanc arrondi (arrêter), comme la maquette."""
    ratio = _ratio_ecran()
    pix = QPixmap(round(taille * ratio), round(taille * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FFFFFF"))
    if forme == "point":
        p.drawEllipse(2, 2, taille - 4, taille - 4)
    else:
        p.drawRoundedRect(2, 2, taille - 4, taille - 4, 2, 2)
    p.end()
    return QIcon(pix)


class BoutonEnregistrement(QPushButton):
    """« Démarrer une réunion » ↔ « Arrêter · 00:23:41 » (rouge). Le bandeau chrono
    du panneau est le chantier 8 ; ici seul le bouton."""

    demande_bascule = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("boutonEnregistrement")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(14, 14))
        self.setFixedHeight(38)
        self.clicked.connect(self._sur_clic)
        self._dernier_etat: tuple[Mode, int] = (Mode.IDLE, 0)
        self.definir_etat(Mode.IDLE)

    def definir_etat(self, mode_actif: Mode, secondes: int = 0) -> None:
        self._dernier_etat = (mode_actif, secondes)
        self.setEnabled(True)
        if mode_actif is Mode.REUNION:
            self.setStyleSheet(_STYLE_ARRETER)
            self.setIcon(_icone_forme("carre"))
            self.setText(f" {LIBELLE_ARRETER}  {formater_chrono_long(secondes)}")
        else:
            self.setStyleSheet(_STYLE_DEMARRER)
            self.setIcon(_icone_forme("point"))
            self.setText(f" {LIBELLE_DEMARRER}")

    def en_cours(self) -> bool:
        return self._dernier_etat[0] is Mode.REUNION

    def _sur_clic(self) -> None:
        """Retour visuel immédiat avant la bascule : démarrer/arrêter la capture est
        synchrone sur le thread UI (micro, loopback, ffmpeg… plusieurs secondes à
        froid sous Windows). L'état définitif est réappliqué par le
        `RecordingController` pendant `demande_bascule` ; si la bascule a été refusée
        (aucun `mode_change`), le dernier état connu est restauré."""
        en_cours = self.en_cours()
        self.setEnabled(False)
        self.setText(" Arrêt…" if en_cours else " Démarrage…")
        if not en_cours:
            self.setStyleSheet(_STYLE_ARRETER)
            self.setIcon(_icone_forme("carre"))
        self.repaint()
        self.demande_bascule.emit()
        self.definir_etat(*self._dernier_etat)


class BarreHaut(QWidget):
    recherche_change = Signal(str)
    preferences_demandees = Signal()
    retour_demande = Signal()

    def __init__(self, local: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("toolbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(HAUTEUR_BARRE)
        self._pile = QStackedWidget(self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._pile)
        self._pile.addWidget(self._construire_principale(local))
        self._pile.addWidget(self._construire_preferences())

    # ── Variante « Réunions » ──
    def _construire_principale(self, local: bool) -> QWidget:
        page = QWidget(self)
        lay = QHBoxLayout(page)
        lay.setContentsMargins(20, 0, 20, 0)
        lay.setSpacing(12)

        marque = QHBoxLayout()
        marque.setSpacing(10)
        self.logo = QLabel(page)
        self.logo.setFixedSize(26, 26)
        self.definir_couleur_logo(None)
        marque.addWidget(self.logo)
        nom = QLabel("debriefMeet", page)
        nom.setFont(QFont(SANS, 15, QFont.Weight.Bold))
        nom.setStyleSheet("font-size: 15px; font-weight: 700;")
        marque.addWidget(nom)
        self.version = QLabel(__version__, page)
        self.version.setStyleSheet(
            f"color: {C.INK600}; border: 1px solid {C.BORDER}; border-radius: 4px; padding: 1px 6px;"
            f" font-family: '{MONO}'; font-size: 11px;")
        marque.addWidget(self.version, 0, Qt.AlignmentFlag.AlignVCenter)
        self.pastille_local = QLabel("Sur cet ordinateur", page)
        self.pastille_local.setStyleSheet(
            f"color: {C.INK700}; background: {C.DIVIDER}; border-radius: 10px; padding: 2px 10px;"
            f" font-size: 12px; font-weight: 600;")
        self.pastille_local.setVisible(local)
        marque.addWidget(self.pastille_local, 0, Qt.AlignmentFlag.AlignVCenter)
        marque.addStretch(1)
        lay.addLayout(marque, 1)

        # Emplacement du badge de mise à jour (posé par la fenêtre : sa refonte est
        # le chantier 7, il garde son widget et son câblage actuels).
        self._emplacement_maj = QHBoxLayout()
        self._emplacement_maj.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self._emplacement_maj)

        self.recherche = QLineEdit(page)
        self.recherche.setObjectName("searchField")
        self.recherche.setPlaceholderText("Rechercher une réunion…")
        self.recherche.setAccessibleName("Rechercher une réunion")
        self.recherche.setClearButtonEnabled(True)
        self.recherche.setFixedSize(260, 38)
        loupe = QAction(icone_svg_teintee(icone_phosphor("magnifying-glass"), C.INK500, 16), "", self.recherche)
        self.recherche.addAction(loupe, QLineEdit.ActionPosition.LeadingPosition)
        self.recherche.setStyleSheet(
            f"QLineEdit#searchField {{ background: {C.SUNKEN}; border: 1px solid {C.BORDER};"
            f" border-radius: 8px; padding: 0 8px 0 4px; font-size: 14px; }}")
        self.recherche.textChanged.connect(self.recherche_change)
        lay.addWidget(self.recherche)

        self.bouton_enregistrement = BoutonEnregistrement(page)
        lay.addWidget(self.bouton_enregistrement)

        self.bouton_prefs = QToolButton(page)
        self.bouton_prefs.setObjectName("gearBtn")
        self.bouton_prefs.setToolTip("Préférences")
        self.bouton_prefs.setAccessibleName("Préférences")
        self.bouton_prefs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bouton_prefs.setFixedSize(38, 38)
        self.bouton_prefs.setIconSize(QSize(18, 18))
        self.bouton_prefs.setIcon(icone_svg_teintee(icone_phosphor("gear"), C.INK600, 18))
        self.bouton_prefs.setStyleSheet(
            f"QToolButton#gearBtn {{ background: {C.SURFACE}; border: 1px solid {C.BORDER};"
            f" border-radius: 8px; padding: 0; }}"
            f"QToolButton#gearBtn:hover {{ border-color: {C.ACCENT}; }}")
        self.bouton_prefs.clicked.connect(self.preferences_demandees)
        lay.addWidget(self.bouton_prefs)
        return page

    # ── Variante « Préférences » ──
    def _construire_preferences(self) -> QWidget:
        page = QWidget(self)
        lay = QHBoxLayout(page)
        lay.setContentsMargins(20, 0, 20, 0)
        lay.setSpacing(12)
        self.bouton_retour = QPushButton("Réunions", page)
        self.bouton_retour.setObjectName("retourReunions")
        self.bouton_retour.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bouton_retour.setIcon(icone_svg_teintee(icone_phosphor("caret-left"), C.INK600, 16))
        self.bouton_retour.setIconSize(QSize(16, 16))
        self.bouton_retour.setStyleSheet(
            f"QPushButton#retourReunions {{ background: transparent; border: none; border-radius: 8px;"
            f" color: {C.INK700}; font-size: 14px; font-weight: 500; height: 38px; padding: 0 12px 0 8px; }}"
            f"QPushButton#retourReunions:hover {{ background: {C.SUNKEN}; }}")
        self.bouton_retour.clicked.connect(self.retour_demande)
        lay.addWidget(self.bouton_retour)
        titre = QLabel("Préférences", page)
        titre.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {C.INK900};")
        lay.addWidget(titre, 1)
        # Chaque champ des Préférences persiste dès qu'on le modifie (pas de bouton
        # Appliquer) : la barre le dit, à la place de l'ancienne barre du bas.
        self.label_autosave = QLabel("Enregistré automatiquement", page)
        self.label_autosave.setObjectName("autosaveLabel")
        self.label_autosave.setStyleSheet(f"font-size: 12px; color: {C.INK600};")
        lay.addWidget(self.label_autosave)
        return page

    # ── API ──
    def poser_badge_maj(self, badge: QWidget) -> None:
        self._emplacement_maj.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

    def afficher_preferences(self, oui: bool) -> None:
        self._pile.setCurrentIndex(1 if oui else 0)

    def en_preferences(self) -> bool:
        return self._pile.currentIndex() == 1

    def definir_couleur_logo(self, couleur: str | None) -> None:
        """Le logo porte l'état d'activité (rouge enregistrement, orange traitement…) ;
        None = couleur de marque."""
        self.logo.setPixmap(wavemark_icon(26, couleur or C.ACCENT, filled=True).pixmap(26, 26))
