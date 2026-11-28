"""Panneau de la sélection multiple (docs/54 §4.4) — remplace l'ancienne
`BulkActionBar`. Il ne propose que les actions qui ont un sens en masse : supprimer
l'audio, supprimer les réunions, tout désélectionner. Transcrire, générer ou copier
restent unitaires (un seul job à la fois, pas de file — comme ⌘T).
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.dates_fr import duree_cumulee
from debrief_meet.ui.theme import C


#: Infobulle du bouton grisé : aucune réunion de la sélection n'a un audio qu'on puisse
#: retirer en gardant un texte.
TOOLTIP_AUDIO_AUCUNE = ("Aucune réunion sélectionnée n'a à la fois une transcription et "
                        "de l'audio, hors traitement en cours.")


def note_audio_ignore(n: int) -> str:
    """Ce que la confirmation dit des réunions laissées de côté (« Audio seul »,
    sans audio, traitement en cours) : elles gardent leur audio."""
    if n == 1:
        return ("1 réunion est ignorée (sans transcription, sans audio ou en cours de "
                "traitement) : elle garde son audio.")
    return (f"{n} réunions sont ignorées (sans transcription, sans audio ou en cours de "
            "traitement) : elles gardent leur audio.")


@dataclass(frozen=True)
class ElementSelection:
    titre: str
    date: str
    etat: str
    duree_s: int | None = None


class PanneauSelection(QWidget):
    supprimer_audio = Signal()
    supprimer = Signal()
    deselectionner = Signal()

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

        boutons = QHBoxLayout()
        boutons.setSpacing(8)
        self.bouton_audio = QPushButton("Supprimer l'audio (garde le texte)", self)
        self.bouton_audio.setObjectName("selectionAudio")
        self.bouton_audio.setStyleSheet(
            f"QPushButton#selectionAudio {{ background: {C.SURFACE}; color: {C.INK900};"
            f" border: 1px solid {C.BORDER_CONTROL}; border-radius: 8px; height: 38px; padding: 0 16px;"
            f" font-size: 14px; font-weight: 500; }}"
            f"QPushButton#selectionAudio:hover {{ border-color: {C.ACCENT}; }}"
            f"QPushButton#selectionAudio:disabled {{ color: {C.INK300}; border-color: {C.BORDER}; }}")
        self.bouton_audio.clicked.connect(self.supprimer_audio)
        boutons.addWidget(self.bouton_audio)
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
        for b in (self.bouton_audio, self.bouton_supprimer, self.bouton_deselection):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        racine.addLayout(boutons)

        mention = QLabel("Transcrire, générer ou copier : une réunion à la fois.", self)
        mention.setStyleSheet(f"font-size: 13px; color: {C.INK600};")
        racine.addWidget(mention)
        racine.addStretch(1)

    def afficher(self, elements: list[ElementSelection],
                 audio_supprimable: int | None = None) -> None:
        """`audio_supprimable` : combien de réunions de la sélection ont un audio
        retirable en gardant leur texte (None = toutes) — à 0, le bouton est grisé."""
        n = len(elements)
        possible = audio_supprimable is None or audio_supprimable > 0
        self.bouton_audio.setEnabled(possible)
        self.bouton_audio.setToolTip("" if possible else TOOLTIP_AUDIO_AUCUNE)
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
        # La liste prend la hauteur de son contenu, plafonnée (au-delà elle défile).
        self._cadre.adjustSize()
        self._defil.setFixedHeight(min(self._cadre.sizeHint().height() + 2, 360))
