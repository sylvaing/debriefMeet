"""Panneau de la sélection multiple (docs/54 §4.4) — remplace l'ancienne
`BulkActionBar`. Générer les CR et transcrire ajoutent les réunions concernées à la file
(ticket #18, calcul dans `lot_selection`) ; s'y ajoutent supprimer et tout désélectionner.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.dates_fr import duree_cumulee
from debrief_meet.ui.lot_selection import Lot
from debrief_meet.ui.panneau_reunion import BoutonScinde
from debrief_meet.ui.theme import C


@dataclass(frozen=True)
class ElementSelection:
    titre: str
    date: str
    etat: str
    duree_s: int | None = None


class PanneauSelection(QWidget):
    supprimer = Signal()
    deselectionner = Signal()
    generer = Signal()
    choisir_modele = Signal()          # flèche de « Générer N CR »
    transcrire = Signal()
    refaire_change = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        racine = QVBoxLayout(self)
        racine.setContentsMargins(36, 28, 36, 28)
        racine.setSpacing(20)

        entete = QVBoxLayout()
        entete.setSpacing(6)
        self.titre = QLabel(self)
        self.titre.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {C.INK900};")
        entete.addWidget(self.titre)
        self.duree = QLabel(self)
        self.duree.setStyleSheet(f"font-size: 14px; color: {C.INK600};")
        entete.addWidget(self.duree)
        racine.addLayout(entete)

        self._cadre = QWidget()
        self._cadre.setObjectName("listeSelection")
        self._cadre.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._cadre.setStyleSheet(
            f"QWidget#listeSelection {{ background: {C.SURFACE}; border: 1px solid {C.BORDER};"
            f" border-radius: 10px; }}")
        self._lay_liste = QVBoxLayout(self._cadre)
        self._lay_liste.setContentsMargins(0, 0, 0, 0)
        self._lay_liste.setSpacing(0)
        defil = self._defil = QScrollArea(self)
        defil.setWidgetResizable(True)
        defil.setFrameShape(QScrollArea.Shape.NoFrame)
        defil.viewport().setStyleSheet("background: transparent;")
        defil.setWidget(self._cadre)
        racine.addWidget(defil)
        racine.addWidget(self._construire_lot())

        boutons = QHBoxLayout()
        boutons.setSpacing(8)
        self.bouton_supprimer = QPushButton(self)
        self.bouton_supprimer.setObjectName("selectionSupprimer")
        self.bouton_supprimer.setStyleSheet(
            f"QPushButton#selectionSupprimer {{ background: {C.DANGER_BG}; color: {C.DANGER};"
            f" border: 1px solid {C.DANGER_BORDER}; border-radius: 8px; height: 38px; padding: 0 16px;"
            f" font-size: 14px; font-weight: 600; }}")
        self.bouton_supprimer.clicked.connect(self.supprimer)
        boutons.addWidget(self.bouton_supprimer)
        self.bouton_deselection = QPushButton("Tout désélectionner", self)
        self.bouton_deselection.setObjectName("selectionAucune")
        self.bouton_deselection.setStyleSheet(
            f"QPushButton#selectionAucune {{ background: transparent; color: {C.ACCENT_INK}; border: none;"
            f" height: 40px; padding: 0 14px; font-size: 14px; font-weight: 400; }}")
        self.bouton_deselection.clicked.connect(self.deselectionner)
        boutons.addWidget(self.bouton_deselection)
        boutons.addStretch(1)
        for b in (self.bouton_supprimer, self.bouton_deselection):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        racine.addLayout(boutons)

        racine.addStretch(1)

    def _construire_lot(self) -> QWidget:
        self._lot = QWidget(self)
        self._lot.setObjectName("lotSelection")
        self._lot.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._lot.setStyleSheet(
            f"QWidget#lotSelection {{ background: {C.SUNKEN}; border-radius: 10px; }}")
        lay = QVBoxLayout(self._lot)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        self._ligne_boutons = QWidget(self._lot)
        boutons = QHBoxLayout(self._ligne_boutons)
        boutons.setContentsMargins(0, 0, 0, 0)
        boutons.setSpacing(8)
        self.bouton_generer = BoutonScinde("selectionGenerer", True, parent=self._lot)
        self.bouton_generer.clique.connect(self.generer)
        self.bouton_generer.fleche_cliquee.connect(self.choisir_modele)
        boutons.addWidget(self.bouton_generer)
        self.bouton_transcrire = BoutonScinde("selectionTranscrire", False, parent=self._lot)
        self.bouton_transcrire.clique.connect(self.transcrire)
        boutons.addWidget(self.bouton_transcrire)
        boutons.addStretch(1)
        lay.addWidget(self._ligne_boutons)
        self.resume = QLabel(self._lot)
        self.resume.setWordWrap(True)
        self.resume.setStyleSheet(f"font-size: 14px; color: {C.INK700};")
        lay.addWidget(self.resume)
        self.refaire = QCheckBox("Refaire aussi ce qui existe déjà", self._lot)
        self.refaire.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refaire.setStyleSheet(f"QCheckBox {{ font-size: 14px; color: {C.INK900}; }}")
        self.refaire.toggled.connect(lambda _c: self.refaire_change.emit())
        lay.addWidget(self.refaire)
        self.note = QLabel(self._lot)
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"font-size: 13px; color: {C.INK600};")
        lay.addWidget(self.note)
        return self._lot

    def afficher_lot(self, lot: Lot, *, choix_modele: bool, actif: bool) -> None:
        """`actif` : un traitement est possible dans cette installation (moteur local ou
        clé Mistral) ; sinon rien à proposer, l'encadré disparaît."""
        self._lot.setVisible(actif)
        n, t = len(lot.cr), len(lot.transcription)
        self.bouton_generer.setVisible(n > 0)
        self.bouton_generer.definir(f"Générer {n} CR", True, "", choix_modele,
                                    "Choisir le modèle de CR")
        self.bouton_transcrire.setVisible(t > 0)
        self.bouton_transcrire.definir(
            "Transcrire 1 réunion" if t == 1 else f"Transcrire {t} réunions", True, "", False)
        self._ligne_boutons.setVisible(bool(n or t))
        self.resume.setText(lot.resume)
        self.resume.setVisible(bool(lot.resume))
        self.note.setText(lot.note)
        self.note.setVisible(bool(lot.note))

    def afficher(self, elements: list[ElementSelection]) -> None:
        n = len(elements)
        self.titre.setText(f"{n} réunions sélectionnées")
        total = sum(e.duree_s or 0 for e in elements)
        self.duree.setText(f"{duree_cumulee(total)} d'enregistrement au total")
        self.bouton_supprimer.setText(f"Supprimer les {n} réunions")
        while self._lay_liste.count():
            item = self._lay_liste.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # Détaché tout de suite : `deleteLater` n'agit qu'au retour à la boucle
                # d'événements, l'ancien widget resterait peint sous le nouveau d'ici là.
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        for i, e in enumerate(elements):
            ligne = QWidget(self._cadre)
            ligne.setObjectName("ligneSelection")
            ligne.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            bordure = f"border-bottom: 1px solid {C.BORDER_SOFT};" if i < n - 1 else ""
            ligne.setStyleSheet(f"QWidget#ligneSelection {{ {bordure} }}")
            lay = QHBoxLayout(ligne)
            lay.setContentsMargins(14, 10, 14, 10)
            lay.setSpacing(12)
            titre = QLabel(e.titre, ligne)
            titre.setStyleSheet(f"font-size: 14px; font-weight: 500; color: {C.INK900}; border: none;")
            lay.addWidget(titre, 1)
            meta = QLabel(f"{e.date} · {e.etat}", ligne)
            meta.setStyleSheet(f"font-size: 13px; color: {C.INK600}; border: none;")
            lay.addWidget(meta)
            self._lay_liste.addWidget(ligne)
            # Le layout ne montre ses widgets qu'au retour à la boucle d'événements ;
            # cachées, les lignes compteraient pour zéro dans la hauteur ci-dessous.
            ligne.show()
        # La liste prend la hauteur de son contenu, plafonnée (au-delà elle défile).
        self._cadre.adjustSize()
        self._defil.setFixedHeight(min(self._cadre.sizeHint().height() + 2, 360))
