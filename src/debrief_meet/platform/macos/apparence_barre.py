"""Barre des menus claire ou sombre ? — lu sur l'élément de barre de l'app elle-même.

macOS choisit cette apparence selon le **fond d'écran**, indépendamment du thème :
mesuré le 2026-12-16, application en `Aqua` (clair) et élément de barre en
`VibrantDark`. Ni `colorScheme()` ni `NSApp.effectiveAppearance()` ne conviennent.

Qt n'expose pas son `NSStatusItem` : on retrouve son bouton parmi les fenêtres de
l'app. Avec plusieurs écrans, macOS ajoute des répliques (`NSStatusItemReplicantView`)
qui partagent la même image ; seul l'original porte un `NSStatusBarButton`, c'est lui
qui décide. À appeler depuis le thread principal."""
from __future__ import annotations

import logging

import AppKit

logger = logging.getLogger(__name__)


def _bouton(vue):
    if vue.isKindOfClass_(AppKit.NSStatusBarButton):
        return vue
    for sous_vue in vue.subviews():
        trouve = _bouton(sous_vue)
        if trouve is not None:
            return trouve
    return None


def barre_sombre() -> bool | None:
    """None = indéterminable (icône pas encore affichée, API changée)."""
    try:
        for fenetre in AppKit.NSApplication.sharedApplication().windows():
            # Les fenêtres Qt ne sont pas parcourues : seule celle de la barre compte.
            if "StatusBar" not in str(fenetre.className()):
                continue
            vue = fenetre.contentView()
            bouton = _bouton(vue) if vue is not None else None
            if bouton is not None:
                return "Dark" in str(bouton.effectiveAppearance().name())
    except Exception:
        logger.debug("Apparence de la barre des menus illisible", exc_info=True)
    return None
