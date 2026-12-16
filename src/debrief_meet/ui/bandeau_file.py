"""Bandeau de la file de traitements, en tête de la liste (ticket #17, maquette
`FileAttente`) : ce qui tourne, combien attendent, et la file dépliée avec ses croix.

Il montre TOUTE la file, même si la recherche ou un filtre cache des réunions. Comme le
panneau de détail, il affiche et signale, sans rien décider : `ReunionView` lui pousse
un `EtatBandeau`."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.textes_file import ordinal
from debrief_meet.ui.theme import C, MONO

TON_JOB, TON_PAUSE = "job", "pause"
_TONS = {   # fond, bordure, encre, teinte de l'icône
    TON_JOB: (C.WARN_BG, C.WARN_BORDER, C.WARN_INK, C.JOB_FILE),
    TON_PAUSE: (C.DANGER_BG, C.DANGER_BORDER, C.DANGER_INK, C.DANGER),
}
_LIGNES_VISIBLES = 5


@dataclass(frozen=True)
class LigneFile:
    md: Path
    titre: str
    objectif: str


@dataclass(frozen=True)
class EtatBandeau:
    titre: str
    sous_titre: str
    lignes: tuple[LigneFile, ...] = ()
    ton: str = TON_JOB
    en_pause: bool = False
    boutons: tuple[tuple[str, str], ...] = ()   # (libellé, clé) ; le premier est plein


class _LabelElide(QLabel):
    """Une seule ligne, coupée par « … », sans imposer sa largeur au volet."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._entier = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(0)

    def definir(self, texte: str) -> None:
        self._entier = texte
        self.setToolTip(texte)
        self._couper()

    def entier(self) -> str:
        return self._entier

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — override Qt
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802 — override Qt
        super().resizeEvent(event)
        self._couper()

    def _couper(self) -> None:
        self.setText(self.fontMetrics().elidedText(
            self._entier, Qt.TextElideMode.ElideRight, max(self.width(), 1)))
        if self.width() < self.fontMetrics().horizontalAdvance(self._entier):
            return
        self.setToolTip("")


class _LigneFile(QWidget):
    retirer = Signal()

    def __init__(self, rang: int, ligne: LigneFile, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ligneFile")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget#ligneFile {{ border-bottom: 1px solid {C.BORDER_SOFT}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 6, 10, 6)
        lay.setSpacing(8)
        numero = QLabel(str(rang), self)
        numero.setFixedWidth(20)
        numero.setAccessibleName(f"{ordinal(rang)} dans la file")
        numero.setStyleSheet(f"font-family: '{MONO}'; font-size: 12px; color: {C.INK600};")
        lay.addWidget(numero)
        textes = QVBoxLayout()
        textes.setSpacing(0)
        self.titre = _LabelElide(self)
        self.titre.setStyleSheet(f"font-size: 13px; font-weight: 500; color: {C.INK900};")
        self.titre.definir(ligne.titre)
        textes.addWidget(self.titre)
        self.objectif = _LabelElide(self)
        self.objectif.setStyleSheet(f"font-size: 12px; color: {C.INK600};")
        self.objectif.definir(ligne.objectif)
        textes.addWidget(self.objectif)
        lay.addLayout(textes, 1)
        self.croix = QPushButton(self)
        self.croix.setObjectName("retirerDeLaFile")
        self.croix.setFixedSize(32, 32)
        self.croix.setCursor(Qt.CursorShape.PointingHandCursor)
        self.croix.setToolTip("Retirer de la file")
        self.croix.setAccessibleName(f"Retirer « {ligne.titre} » de la file")
        self.croix.setIcon(icone_svg_teintee(icone_phosphor("x"), C.INK600, 14))
        self.croix.setIconSize(QSize(14, 14))
        self.croix.setStyleSheet(
            "QPushButton#retirerDeLaFile { background: transparent; border: 1px solid transparent;"
            " border-radius: 6px; padding: 0; }"
            f"QPushButton#retirerDeLaFile:hover {{ background: {C.DIVIDER}; }}"
            f"QPushButton#retirerDeLaFile:focus {{ border-color: {C.ACCENT}; }}")
        self.croix.clicked.connect(self.retirer)
        lay.addWidget(self.croix)


def _style_plat(nom: str, encre: str) -> str:
    return (f"QPushButton#{nom} {{ background: transparent; color: {encre};"
            " border: 1px solid transparent; border-radius: 6px; height: 28px; padding: 0 8px;"
            " font-size: 13px; font-weight: 600; }"
            f"QPushButton#{nom}:hover {{ text-decoration: underline; }}"
            f"QPushButton#{nom}:focus {{ border-color: {C.ACCENT}; }}")


def _bouton_plat(nom: str, texte: str, encre: str, parent: QWidget) -> QPushButton:
    b = QPushButton(texte, parent)
    b.setObjectName(nom)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet(_style_plat(nom, encre))
    return b


class BandeauFile(QFrame):
    action = Signal(str)            # clé de `textes_file`
    retrait_demande = Signal(object)
    vidage_demande = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("bandeauFile")
        self._etat: EtatBandeau | None = None
        self._deplie = False
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(0)

        tete = QHBoxLayout()
        tete.setContentsMargins(14, 10, 12, 10)
        tete.setSpacing(12)
        self._icone = QLabel(self)
        self._icone.setFixedSize(18, 18)
        tete.addWidget(self._icone)
        textes = QVBoxLayout()
        textes.setSpacing(1)
        self.titre = _LabelElide(self)
        textes.addWidget(self.titre)
        self.sous_titre = QLabel(self)
        textes.addWidget(self.sous_titre)
        tete.addLayout(textes, 1)
        self.bascule = _bouton_plat("basculeFile", "Voir la file", C.WARN_INK, self)
        self.bascule.clicked.connect(lambda: self.deplier(not self._deplie))
        tete.addWidget(self.bascule)
        racine.addLayout(tete)

        self._zone_boutons = QWidget(self)
        self._lay_boutons = QHBoxLayout(self._zone_boutons)
        self._lay_boutons.setContentsMargins(44, 0, 12, 12)
        self._lay_boutons.setSpacing(8)
        racine.addWidget(self._zone_boutons)
        self.boutons: list[QPushButton] = []

        self._depliee = QWidget(self)
        self._depliee.setObjectName("fileDepliee")
        self._depliee.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._depliee.setStyleSheet(
            f"QWidget#fileDepliee {{ background: {C.SURFACE}; border-top: 1px solid {C.BORDER_SOFT}; }}")
        lay = QVBoxLayout(self._depliee)
        lay.setContentsMargins(0, 1, 0, 0)
        lay.setSpacing(0)
        self.defilement = QScrollArea(self._depliee)
        self.defilement.setWidgetResizable(True)
        self.defilement.setFrameShape(QScrollArea.Shape.NoFrame)
        self.defilement.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Fond du viewport seul : posé sur la zone, il basculerait aussi la barre de
        # défilement sous Fusion (docs/50).
        self.defilement.viewport().setStyleSheet("background: transparent;")
        lay.addWidget(self.defilement)
        pied = QHBoxLayout()
        pied.setContentsMargins(14, 6, 10, 8)
        pied.addStretch(1)
        self.vider = _bouton_plat("viderFile", "Vider la file", C.DANGER, self._depliee)
        self.vider.setToolTip("Le traitement en cours se termine")
        self.vider.clicked.connect(self.vidage_demande)
        pied.addWidget(self.vider)
        lay.addLayout(pied)
        racine.addWidget(self._depliee)
        self.lignes: list[_LigneFile] = []
        self.hide()

    def etat(self) -> EtatBandeau | None:
        return self._etat

    def est_deplie(self) -> bool:
        return self._deplie

    def deplier(self, deplie: bool) -> None:
        self._deplie = deplie
        self._montrer()

    def afficher(self, etat: EtatBandeau | None) -> None:
        if etat == self._etat:
            return
        self._etat = etat
        if etat is None:
            self._deplie = False
            self.hide()
            return
        fond, bordure, encre, teinte = _TONS[etat.ton]
        self.setStyleSheet(
            f"QFrame#bandeauFile {{ background: {fond}; border: none;"
            f" border-bottom: 1px solid {bordure}; }}")
        self._icone.setPixmap(icone_svg_teintee(
            icone_phosphor("pause") if etat.en_pause else icone_phosphor("arrows-clockwise"),
            teinte, 18).pixmap(18, 18))
        self.titre.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {encre};")
        self.titre.definir(etat.titre)
        self.bascule.setStyleSheet(_style_plat("basculeFile", encre))
        self.sous_titre.setStyleSheet(f"font-size: 12px; color: {encre};")
        self.sous_titre.setText(etat.sous_titre)
        self._peindre_boutons(etat)
        self._peindre_lignes(etat)
        self._montrer()
        self.show()

    def _montrer(self) -> None:
        lignes = bool(self._etat and self._etat.lignes)
        self._deplie = self._deplie and lignes
        self.bascule.setVisible(lignes)
        self.bascule.setText("Réduire" if self._deplie else "Voir la file")
        self._depliee.setVisible(self._deplie)

    def _peindre_boutons(self, etat: EtatBandeau) -> None:
        for b in self.boutons:
            b.hide()
            b.setParent(None)
            b.deleteLater()
        while self._lay_boutons.count():
            self._lay_boutons.takeAt(0)
        self.boutons = []
        for i, (libelle, cle) in enumerate(etat.boutons):
            b = QPushButton(libelle, self._zone_boutons)
            nom = "filePrimaire" if i == 0 else "fileSecondaire"
            b.setObjectName(nom)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            commun = "border-radius: 8px; height: 32px; padding: 0 12px; font-size: 13px; font-weight: 600;"
            if i == 0:
                b.setStyleSheet(
                    f"QPushButton#{nom} {{ background: {C.ACCENT}; color: #FFFFFF;"
                    f" border: 1px solid {C.ACCENT}; {commun} }}"
                    f"QPushButton#{nom}:hover {{ background: {C.ACCENT_INK}; }}"
                    f"QPushButton#{nom}:focus {{ border-color: {C.INK900}; }}")
            else:
                b.setStyleSheet(
                    f"QPushButton#{nom} {{ background: {C.SURFACE}; color: {C.INK900};"
                    f" border: 1px solid {C.BORDER_CONTROL}; {commun} }}"
                    f"QPushButton#{nom}:hover, QPushButton#{nom}:focus {{ border-color: {C.ACCENT}; }}")
            b.clicked.connect(lambda _=False, c=cle: self.action.emit(c))
            self._lay_boutons.addWidget(b)
            self.boutons.append(b)
        self._lay_boutons.addStretch(1)
        self._zone_boutons.setVisible(bool(etat.boutons))

    def _peindre_lignes(self, etat: EtatBandeau) -> None:
        position = self.defilement.verticalScrollBar().value()
        contenu = QWidget()
        lay = QVBoxLayout(contenu)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.lignes = []
        for rang, ligne in enumerate(etat.lignes, 1):
            w = _LigneFile(rang, ligne, contenu)
            w.retirer.connect(lambda md=ligne.md: self.retrait_demande.emit(md))
            lay.addWidget(w)
            self.lignes.append(w)
        # `setWidget` détruit l'ancien contenu tout de suite : la croix cliquée en fait
        # partie, et son signal est peut-être encore en cours d'émission.
        ancien = self.defilement.takeWidget()
        if ancien is not None:
            ancien.hide()
            ancien.deleteLater()
        self.defilement.setWidget(contenu)
        hauteur = self.lignes[0].sizeHint().height() if self.lignes else 0
        self.defilement.setFixedHeight(hauteur * min(len(self.lignes), _LIGNES_VISIBLES))
        self.defilement.verticalScrollBar().setValue(position)
