"""Générateur d'icône « WaveMark » (refonte design) — carré arrondi + 4 barres.

Motif de marque réutilisé par la toolbar (Étape 4) et le tray (Étape 8). Dessiné
dans un repère logique 100×100 (cf. `icones._ratio_ecran` pour le rendu Retina),
en plein (icône colorée) ou en contour (« template », s'adapte à la barre macOS).
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from debrief_meet.ui.icones import _ratio_ecran

_S = 100.0  # repère logique de référence
_RAYON = 0.27 * _S
_LARGEUR_BARRE = 0.088 * _S
_GAP = 0.072 * _S
_EPAISSEUR = 0.06 * _S
_RAYON_BARRE = _LARGEUR_BARRE / 2
_HAUTEURS_BARRES = (0.29 * _S, 0.50 * _S, 0.235 * _S, 0.41 * _S)


def _cadre(filled: bool) -> QRectF:
    marge = 0.0 if filled else _EPAISSEUR / 2
    cote = _S - 2 * marge
    return QRectF(marge, marge, cote, cote)


def _dessiner_barres(painter: QPainter, couleur: QColor) -> None:
    largeur_totale = len(_HAUTEURS_BARRES) * _LARGEUR_BARRE + (len(_HAUTEURS_BARRES) - 1) * _GAP
    x = (_S - largeur_totale) / 2
    for hauteur in _HAUTEURS_BARRES:
        y = (_S - hauteur) / 2
        barre = QPainterPath()
        barre.addRoundedRect(QRectF(x, y, _LARGEUR_BARRE, hauteur), _RAYON_BARRE, _RAYON_BARRE)
        painter.fillPath(barre, couleur)
        x += _LARGEUR_BARRE + _GAP


def _dessiner(painter: QPainter, hex_color: str, filled: bool) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    couleur = QColor(hex_color)
    cadre = QPainterPath()
    cadre.addRoundedRect(_cadre(filled), _RAYON, _RAYON)

    if filled:
        painter.fillPath(cadre, couleur)
        _dessiner_barres(painter, QColor("#FFFFFF"))
    else:
        pen = QPen(couleur, _EPAISSEUR)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.strokePath(cadre, pen)
        _dessiner_barres(painter, couleur)


# Pastille (docs/54 §4.12) : disque dans le coin haut-droit, détouré par un anneau
# TRANSPARENT plutôt que par un trait de la couleur du fond (maquette `IconeTray`) —
# la couleur de la barre système n'est pas connue (claire, sombre GNOME, menu macOS
# sombre), un anneau transparent marche sur toutes.
# Placée au plus près du coin : plus bas, l'anneau rogne la moitié de la 4ᵉ barre
# (rendu regardé le 2026-11-28) ; ici il n'en mord que le haut arrondi.
PASTILLE_CENTRE = (0.83 * _S, 0.17 * _S)
PASTILLE_RAYON = 0.17 * _S
PASTILLE_ANNEAU = 0.06 * _S


def _dessiner_pastille(painter: QPainter, hex_color: str) -> None:
    cx, cy = PASTILLE_CENTRE
    r_ext = PASTILLE_RAYON + PASTILLE_ANNEAU
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.setBrush(QColor("#000000"))      # sans brosse, Clear n'efface rien
    painter.drawEllipse(QRectF(cx - r_ext, cy - r_ext, 2 * r_ext, 2 * r_ext))
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.setBrush(QColor(hex_color))
    painter.drawEllipse(QRectF(cx - PASTILLE_RAYON, cy - PASTILLE_RAYON,
                               2 * PASTILLE_RAYON, 2 * PASTILLE_RAYON))


def wavemark_icon(size: int, hex_color: str, filled: bool = True,
                  masque: bool | None = None, pastille: str | None = None) -> QIcon:
    """Icône WaveMark : carré arrondi plein (`filled`) ou en contour.

    ⚠️ En **plein**, les barres sont peintes en blanc sur le carré coloré : demander
    `filled=True` avec une couleur blanche produit donc un **carré blanc uni**, sans
    la marque (livré par erreur le 2026-08-18 sur la barre GNOME). Une icône
    monochrome claire s'obtient en **contour**, pas en plein.

    `masque` : force `setIsMask`, qui indique à macOS de reteindre l'icône selon sa
    barre de menus. Par défaut il suit `not filled` — le contour EST le template
    macOS. On le force à False pour un contour déjà à la bonne couleur (barre sombre
    Linux), afin que l'intention reste lisible même si le drapeau y est ignoré.

    `pastille` : couleur d'un disque composé dans le coin haut-droit (docs/54 §4.12).
    Une icône à pastille n'est JAMAIS un template : macOS reteindrait aussi la
    pastille dans la couleur de la barre, et elle ne dirait plus rien."""
    ratio = _ratio_ecran()
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    echelle = size / _S
    painter.scale(echelle, echelle)
    _dessiner(painter, hex_color, filled)
    if pastille is not None:
        _dessiner_pastille(painter, pastille)
    painter.end()

    icone = QIcon(pixmap)
    if pastille is not None:
        icone.setIsMask(False)
    else:
        icone.setIsMask((not filled) if masque is None else masque)
    return icone
