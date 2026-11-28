"""Briques communes aux 5 sections des Préférences (docs/54 §4.11).

La maquette (`Preferences.dc.html`) répète trois motifs, factorisés ici pour que les
sections n'aient plus à recopier des feuilles de style :
- un **groupe** : titre en petites capitales grises (`h2`) puis ses lignes ;
- une **ligne** : libellé de largeur fixe à gauche, contrôle à droite ;
- un bloc **replié** (`<details>`) : « Réglages avancés », « Avancé », « Quelles
  réunions » — un bouton qui montre / cache son contenu.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.theme import C, SANS, color

# Largeurs de libellé de la maquette : 220 px en Général, 140 px pour les comptes
# (Mistral, BlueMind) et l'audio, 160 px dans le bloc « Sur cet ordinateur ».
LARGEUR_LIBELLE_GENERAL = 240
LARGEUR_LIBELLE_COMPTE = 140
LARGEUR_LIBELLE_LOCAL = 160


def note(texte: str, taille: float = 13, couleur: str = C.INK600) -> QLabel:
    """Texte d'aide gris sous un réglage (la maquette : 13 px #475467)."""
    lab = QLabel(texte)
    lab.setWordWrap(True)
    lab.setStyleSheet(f"color: {couleur}; font-size: {taille}px;")
    return lab


def titre_groupe(texte: str) -> QLabel:
    """`h2` de la maquette : 13 px, 600, gris, majuscules, interlettrage 0,05 em."""
    lab = QLabel(texte.upper())
    lab.setObjectName("prefGroupe")
    police = QFont(SANS, 10)
    police.setPixelSize(13)
    police.setWeight(QFont.Weight.DemiBold)
    police.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 105)
    lab.setFont(police)
    lab.setStyleSheet(f"color: {C.INK600};")
    return lab


def groupe(titre: str | None = None, espacement: int = 14) -> tuple[QWidget, QVBoxLayout]:
    """Un bloc de la page : titre facultatif puis les lignes, espacées de 14 px."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(espacement)
    if titre:
        lay.addWidget(titre_groupe(titre))
    return w, lay


def ligne(libelle: str | None, *controles: QWidget, largeur: int = LARGEUR_LIBELLE_GENERAL,
          etirer: bool = True) -> QHBoxLayout:
    """Libellé à largeur fixe + contrôles. `etirer` : le 1er contrôle prend la place."""
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(12)
    if libelle is not None:
        lab = QLabel(libelle)
        lab.setFixedWidth(largeur)
        lab.setWordWrap(True)
        lab.setStyleSheet(f"color: {C.INK900}; font-size: 14px;")
        lay.addWidget(lab)
    for i, c in enumerate(controles):
        lay.addWidget(c, 1 if (etirer and i == 0) else 0)
    if not etirer:
        lay.addStretch(1)
    return lay


def lien(texte: str) -> QPushButton:
    """Lien de la maquette (« M'aider à obtenir une clé ») : bouton plat, texte accent.
    Un bouton et non un `QLabel` à `<a>` : il se déclenche au clavier et se teste."""
    btn = QPushButton(texte)
    btn.setObjectName("prefLien")
    btn.setFlat(True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setStyleSheet(
        f"QPushButton#prefLien {{ background: transparent; border: none; padding: 0;"
        f" color: {C.ACCENT_INK}; font-size: 13px; font-weight: 400; text-align: left; }}"
        f"QPushButton#prefLien:hover {{ text-decoration: underline; }}"
        f"QPushButton#prefLien:disabled {{ color: {C.INK300}; }}")
    return btn


def icone_succes(taille: int = 14) -> QLabel:
    """Coche verte des verdicts (« Connexion réussie », « Modèle installé ») : une
    icône Phosphor plutôt que le glyphe ✓, absent d'IBM Plex Sans (rendu en « √ »)."""
    from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee

    lab = QLabel()
    lab.setPixmap(icone_svg_teintee(icone_phosphor("check"), C.SUCCESS_INK, taille).pixmap(taille, taille))
    lab.setFixedSize(taille, taille)
    return lab


def bouton(texte: str, nom: str = "secondary") -> QPushButton:
    btn = QPushButton(texte)
    btn.setObjectName(nom)
    return btn


class SectionRepliable(QWidget):
    """`<details>` de la maquette : un en-tête cliquable (« ▸ Réglages avancés ») et
    un contenu caché tant qu'on ne l'a pas déplié. Replié à la construction : ce sont
    des réglages que personne ne devrait avoir à toucher."""

    basculee = Signal(bool)

    def __init__(self, titre: str, parent: QWidget | None = None, filet: bool = False) -> None:
        super().__init__(parent)
        self._titre = titre
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 12 if filet else 0, 0, 0)
        lay.setSpacing(0)
        if filet:
            # Filet au-dessus (maquette : `border-top: 1px solid #EFF1F4`).
            self.setObjectName("prefRepliableFilet")
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            self.setStyleSheet(
                f"QWidget#prefRepliableFilet {{ border-top: 1px solid {C.BORDER_SOFT}; }}")
        self.entete = QToolButton(self)
        self.entete.setObjectName("prefRepliable")
        self.entete.setCheckable(True)
        self.entete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.entete.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.entete.setStyleSheet(
            f"QToolButton#prefRepliable {{ background: transparent; border: none; padding: 0;"
            f" color: {C.INK700}; font-size: 14px; font-weight: 500; }}")
        self.entete.toggled.connect(self._sur_bascule)
        lay.addWidget(self.entete, 0, Qt.AlignmentFlag.AlignLeft)
        self.contenu = QWidget(self)
        self.lay_contenu = QVBoxLayout(self.contenu)
        self.lay_contenu.setContentsMargins(0, 12, 0, 0)
        self.lay_contenu.setSpacing(12)
        lay.addWidget(self.contenu)
        self._sur_bascule(False)

    def deplie(self) -> bool:
        return self.entete.isChecked()

    def deplier(self, oui: bool = True) -> None:
        self.entete.setChecked(oui)

    def _sur_bascule(self, ouvert: bool) -> None:
        self.entete.setText(("▾  " if ouvert else "▸  ") + self._titre)
        self.contenu.setVisible(ouvert)
        self.basculee.emit(ouvert)


class DelegueNavPreferences(QStyledItemDelegate):
    """Entrée de la nav des Préférences : titre en gras + sous-titre gris (« Mistral,
    micro »), fond accent pâle sur la section courante — maquette `sections`."""

    ROLE_SOUS_TITRE = Qt.ItemDataRole.UserRole + 1

    def paint(self, painter: QPainter, option, index) -> None:
        rect = option.rect.adjusted(12, 1, -12, -1)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color(C.ACCENT_SOFT))
            painter.drawRoundedRect(QRectF(rect), 8, 8)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color(C.HOVER))
            painter.drawRoundedRect(QRectF(rect), 8, 8)

        texte = rect.adjusted(12, 8, -12, -8)
        police = QFont(SANS, 10)
        police.setPixelSize(14)
        police.setWeight(QFont.Weight.DemiBold)
        painter.setFont(police)
        painter.setPen(color(C.INK900))
        hauteur_titre = painter.fontMetrics().height()
        painter.drawText(QRectF(texte.left(), texte.top(), texte.width(), hauteur_titre),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         index.data(Qt.ItemDataRole.DisplayRole) or "")
        police_sous = QFont(SANS, 10)
        police_sous.setPixelSize(12)
        painter.setFont(police_sous)
        painter.setPen(color(C.INK600))
        sous = index.data(self.ROLE_SOUS_TITRE) or ""
        painter.drawText(QRectF(texte.left(), texte.top() + hauteur_titre + 1, texte.width(),
                                painter.fontMetrics().height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(
                             sous, Qt.TextElideMode.ElideRight, texte.width()))
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return QSize(220, 56)
