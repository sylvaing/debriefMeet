"""Barre d'action de la section Réunion — bouton bascule
Démarrer/Arrêter + recherche optionnelle (refonte design v2, CHANGELOG_v2 §1/§2).

Remplace le `StartButtonGroup` segmenté de la toolbar (supprimé) : chaque page
de type porte désormais sa propre barre, avec un seul bouton bascule dont
l'état dépend de `MachineEtats.mode` (repos/actif), piloté par
`RecordingController`. Le bouton n'émet qu'un signal sans argument — `mode`
est déjà fixé à la construction — la cible (`machine.toggle_reunion`) gère
elle-même démarrage/arrêt selon son propre état. L'ancien état « desactive » (un
AUTRE type enregistre : Dictée ou Journal) a disparu avec ces modes (docs/54 §5).
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from debrief_meet.core.modes import Mode
from debrief_meet.ui.bulk_action_bar import BulkActionBar
from debrief_meet.ui.chrono import formater_chrono
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.pulsing_dot import PointPulsant
from debrief_meet.ui.theme import C, MONO, SANS

# Une entrée par mode d'enregistrement — Réunion seule depuis le retrait de la Dictée
# et du Journal (docs/54 §5).
_ICONES = {
    Mode.REUNION: "users-three",
}
_LABELS_DEMARRER = {
    Mode.REUNION: "Démarrer l'enregistrement",
}

_STYLE_PRIMAIRE = (
    f"QPushButton {{ background: {C.ACCENT}; color: #fff; border: none;"
    f" border-radius: 9px; padding: 9px 18px; font-weight: 600; }}"
    f"QPushButton:hover {{ background: {C.ACCENT_INK}; }}"
)
_STYLE_DANGER = (
    f"QPushButton {{ background: {C.REC}; color: #fff; border: none;"
    f" border-radius: 9px; padding: 9px 18px; font-weight: 600; }}"
)


class CaptureActionBar(QWidget):
    """Barre en tête de section : bouton bascule Démarrer/Arrêter, aside pendant
    l'enregistrement le point pulsant + chrono, et (optionnel) recherche."""

    demande_bascule = Signal()
    recherche_change = Signal(str)
    # Actions en masse (§8.6.4) — relayées depuis la BulkActionBar interne.
    demande_ignorer_audio_masse = Signal()
    demande_supprimer_masse = Signal()
    demande_deselection = Signal()

    def __init__(
        self,
        mode: Mode,
        avec_recherche: bool,
        placeholder_recherche: str = "Rechercher…",
        actions_masse: bool = False,
        avec_ignorer_audio: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._mode = mode
        self.setStyleSheet(f"border-bottom: 1px solid {C.BORDER_SOFT};")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)
        layout.setSpacing(14)

        self._bouton = QPushButton(self)
        self._bouton.setFont(QFont(SANS, 13, QFont.Weight.DemiBold))
        self._bouton.setIconSize(QSize(16, 16))
        self._bouton.clicked.connect(self._sur_clic)
        layout.addWidget(self._bouton)

        self._point = PointPulsant(9, self)
        self._point.hide()
        layout.addWidget(self._point)

        self._chrono = QLabel(self)
        self._chrono.setFont(QFont(MONO, 15, QFont.Weight.Medium))
        self._chrono.setStyleSheet(f"color: {C.REC};")
        self._chrono.hide()
        layout.addWidget(self._chrono)

        self._bulk: BulkActionBar | None = None
        if actions_masse:
            self._bulk = BulkActionBar(avec_ignorer_audio, self)
            self._bulk.ignorer_audio.connect(self.demande_ignorer_audio_masse.emit)
            self._bulk.supprimer.connect(self.demande_supprimer_masse.emit)
            self._bulk.deselection.connect(self.demande_deselection.emit)
            layout.addWidget(self._bulk)

        layout.addStretch()

        self._recherche: QLineEdit | None = None
        if avec_recherche:
            self._recherche = QLineEdit(self)
            self._recherche.setObjectName("searchField")
            self._recherche.setPlaceholderText(placeholder_recherche)
            self._recherche.setFixedWidth(260)
            self._recherche.textChanged.connect(self.recherche_change.emit)
            layout.addWidget(self._recherche)

        self.definir_etat(Mode.IDLE)

    def definir_compte_selection(self, n: int) -> None:
        """Actualise la barre d'actions en masse (visible dès n ≥ 2, §8.6.4)."""
        if self._bulk is not None:
            self._bulk.definir_compte(n)

    def definir_etat(self, mode_actif: Mode, secondes: int = 0) -> None:
        """`mode_actif` = `Mode.IDLE` si rien n'enregistre."""
        self._dernier_etat = (mode_actif, secondes)
        if mode_actif == self._mode:
            self._configurer_actif(secondes)
        else:
            self._configurer_repos()

    def _sur_clic(self) -> None:
        """Retour visuel immédiat avant la bascule : le démarrage/arrêt de la capture
        est synchrone sur le thread UI (ouverture micro, loopback, spawn ffmpeg… —
        plusieurs secondes à froid sous Windows), et sans repaint forcé le bouton
        resterait figé sur son ancien état pendant tout ce temps. L'état définitif est
        réappliqué par le RecordingController pendant `demande_bascule` ; si la bascule
        a été refusée (aucun `mode_change` émis), la réapplication du dernier état
        connu restaure le bouton."""
        en_cours = self._dernier_etat[0] == self._mode
        self._bouton.setEnabled(False)
        self._bouton.setText(" Arrêt…" if en_cours else " Démarrage…")
        if not en_cours:
            self._bouton.setStyleSheet(_STYLE_DANGER)
            self._bouton.setIcon(icone_svg_teintee(icone_phosphor("stop"), "#FFFFFF", 14))
        self.repaint()
        self.demande_bascule.emit()
        self.definir_etat(*self._dernier_etat)

    def _configurer_repos(self) -> None:
        self._bouton.setEnabled(True)
        self._bouton.setStyleSheet(_STYLE_PRIMAIRE)
        self._bouton.setText(" " + _LABELS_DEMARRER[self._mode])
        self._bouton.setIcon(icone_svg_teintee(icone_phosphor(_ICONES[self._mode]), "#FFFFFF", 16))
        self._point.hide()
        self._chrono.hide()

    def _configurer_actif(self, secondes: int) -> None:
        self._bouton.setEnabled(True)
        self._bouton.setStyleSheet(_STYLE_DANGER)
        self._bouton.setText(" Arrêter")
        self._bouton.setIcon(icone_svg_teintee(icone_phosphor("stop"), "#FFFFFF", 14))
        self._chrono.setText(formater_chrono(secondes))
        self._point.show()
        self._chrono.show()
