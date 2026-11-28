"""Menus déroulants du panneau de détail (docs/54 §4.3) : menu ⋯ et flèches des
boutons scindés. Une ligne = libellé à gauche, note (raccourci ou précision) à droite,
en rouge si destructive — rendu de la maquette, que `QAction` seul ne sait pas faire
(couleur de texte par item). D'où une `QWidgetAction` par ligne, comme l'ancien
popover d'actions et la ligne « Quitter » du tray.

Chaque `QWidgetAction` reste une vraie action : le clic sur la ligne passe par
`action.trigger()`, si bien que `triggered` porte l'effet — ce que les tests
déclenchent, sans dépendre du rendu.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QWidget, QWidgetAction

from debrief_meet.ui.theme import C, MONO

_LARGEUR_MIN = 260


@dataclass(frozen=True)
class LigneMenu:
    libelle: str
    on_click: Callable[[], None]
    note: str = ""
    note_mono: bool = False          # raccourci clavier (⌘T) plutôt qu'une précision
    danger: bool = False
    actif: bool = True
    separateur_avant: bool = False


class _Ligne(QWidget):
    cliquee = Signal()

    def __init__(self, ligne: LigneMenu, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ligne = ligne
        self.setObjectName("ligneMenuPanneau")
        self.setCursor(Qt.CursorShape.PointingHandCursor if ligne.actif
                       else Qt.CursorShape.ArrowCursor)
        if not ligne.actif:
            self._couleur = C.INK300
        elif ligne.danger:
            self._couleur = C.DANGER
        else:
            self._couleur = C.INK900
        self._fond_survol = C.DANGER_BG if ligne.danger else C.ACCENT_SOFT

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(24)
        self.libelle = QLabel(ligne.libelle, self)
        self.libelle.setStyleSheet(f"color: {self._couleur}; font-size: 14px;")
        lay.addWidget(self.libelle)
        lay.addStretch()
        self.note = QLabel(ligne.note, self)
        police = f"font-family: '{MONO}'; " if ligne.note_mono else ""
        self.note.setStyleSheet(f"{police}color: {C.INK600}; font-size: 12px;")
        self.note.setVisible(bool(ligne.note))
        lay.addWidget(self.note)
        self._peindre(False)

    def _peindre(self, survol: bool) -> None:
        fond = self._fond_survol if survol and self._ligne.actif else "transparent"
        self.setStyleSheet(
            f"QWidget#ligneMenuPanneau {{ background: {fond}; border-radius: 6px; }}")

    def enterEvent(self, event) -> None:  # noqa: N802 — override Qt
        self._peindre(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 — override Qt
        self._peindre(False)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 — override Qt
        if (self._ligne.actif and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.pos())):
            self.cliquee.emit()
        super().mouseReleaseEvent(event)


def construire_menu(lignes: list[LigneMenu], parent: QWidget | None = None) -> QMenu:
    menu = QMenu(parent)
    menu.setObjectName("menuPanneau")
    menu.setMinimumWidth(_LARGEUR_MIN)
    for ligne in lignes:
        if ligne.separateur_avant:
            menu.addSeparator()
        widget = _Ligne(ligne, menu)
        action = QWidgetAction(menu)
        action.setDefaultWidget(widget)
        action.setText(ligne.libelle)
        action.setEnabled(ligne.actif)
        menu.addAction(action)
        widget.cliquee.connect(action.trigger)
        if ligne.actif:
            action.triggered.connect(menu.close)
            action.triggered.connect(lambda _=False, f=ligne.on_click: f())
    return menu


def action_par_libelle(menu: QMenu, libelle: str):
    """L'action du menu portant ce libellé, ou None (tests, rendus)."""
    return next((a for a in menu.actions() if a.text() == libelle), None)
