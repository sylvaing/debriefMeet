"""Vu-mètre d'une piste pendant l'enregistrement (docs/54 §4.5, chantier 8).

Rendu de la maquette (`Enregistrement.dc.html`) : 10 barres verticales de 6 px,
hautes de 6 à 40 px, qui défilent de droite à gauche — chaque lecture pousse une barre
à droite, la plus ancienne sort à gauche. Une barre sous le seuil de parole est peinte
« éteinte » (`C.VU_ETEINT`) à hauteur minimale.

Le widget ne mesure rien : il reçoit un niveau normalisé dans [0, 1] (`pousser`,
appelé par le panneau d'enregistrement à chaque lecture de `core/niveaux.py`) et
applique une **décroissance douce** — montée immédiate, descente plafonnée à
`DECROISSANCE_PAR_LECTURE` par lecture — pour qu'une syllabe ne fasse pas clignoter
la barre. Sans signal, le niveau revient à zéro en moins d'une seconde.
"""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from debrief_meet.ui.theme import C, color

NB_BARRES = 10
LARGEUR_BARRE = 6
ECART_BARRES = 3
HAUTEUR_MAX = 40
HAUTEUR_MIN = 6
#: Sous ce niveau (≈ -53 dBFS avec l'échelle de `core/niveaux.py`), la barre est
#: « éteinte » : bruit de fond, pas de la parole.
SEUIL_ALLUME = 0.12
#: Descente maximale par lecture (~12 lectures/s → pleine échelle à zéro en ~0,6 s) :
#: assez lente pour qu'une syllabe ne clignote pas, assez rapide pour que les barres
#: gardent le relief de la parole (à 0,06 elles s'aplatissaient en plateau).
DECROISSANCE_PAR_LECTURE = 0.15


class VuMetre(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(self.sizeHint())
        self._niveau = 0.0
        self._disponible = True
        self._historique: deque[float] = deque([0.0] * NB_BARRES, maxlen=NB_BARRES)

    def sizeHint(self) -> QSize:  # noqa: N802 — override Qt
        return QSize(NB_BARRES * LARGEUR_BARRE + (NB_BARRES - 1) * ECART_BARRES, HAUTEUR_MAX)

    # ── État ──
    def pousser(self, niveau: float | None) -> None:
        """Une lecture : `niveau` dans [0, 1], ou None si la piste n'est pas capturée
        (toutes les barres s'éteignent d'un coup — ce n'est pas un silence)."""
        if niveau is None:
            self._disponible = False
            self._niveau = 0.0
            self._historique.extend([0.0] * NB_BARRES)
        else:
            self._disponible = True
            niveau = min(1.0, max(0.0, float(niveau)))
            self._niveau = max(niveau, self._niveau - DECROISSANCE_PAR_LECTURE)
            self._historique.append(self._niveau)
        self.update()

    def reinitialiser(self) -> None:
        self._niveau = 0.0
        self._disponible = True
        self._historique.extend([0.0] * NB_BARRES)
        self.update()

    def niveau(self) -> float:
        """Niveau affiché (après décroissance) — celui de la barre la plus récente."""
        return self._niveau

    def disponible(self) -> bool:
        return self._disponible

    def barres(self) -> list[float]:
        """Niveaux des barres, de la plus ancienne (gauche) à la plus récente."""
        return list(self._historique)

    def barres_allumees(self) -> int:
        return sum(1 for n in self._historique if n >= SEUIL_ALLUME)

    # ── Rendu ──
    def paintEvent(self, _event) -> None:  # noqa: N802 — override Qt
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for i, n in enumerate(self._historique):
            allumee = self._disponible and n >= SEUIL_ALLUME
            hauteur = (HAUTEUR_MIN + n * (HAUTEUR_MAX - HAUTEUR_MIN)) if allumee else HAUTEUR_MIN
            x = i * (LARGEUR_BARRE + ECART_BARRES)
            p.setBrush(color(C.ACCENT if allumee else C.VU_ETEINT))
            p.drawRoundedRect(QRectF(x, HAUTEUR_MAX - hauteur, LARGEUR_BARRE, hauteur), 2, 2)
        p.end()
