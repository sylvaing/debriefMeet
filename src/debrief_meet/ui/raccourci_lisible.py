"""Textes d'aide qui citent le raccourci « Démarrer une réunion » et l'icône système.

Le raccourci affiché est celui de la config (`raccourci_reunion`, modifiable dans les
Préférences), jamais une valeur écrite en dur : Qt le rend dans la notation de l'OS
(⌃⌥⌘R sur macOS, Ctrl+Alt+R ailleurs). Vide = raccourci désactivé.
"""
from __future__ import annotations

import sys

from PySide6.QtGui import QKeySequence

from debrief_meet.core.config import Config

CLE_RACCOURCI = "raccourci_reunion"


def raccourci_reunion(config: Config) -> str:
    """Raccourci global « Démarrer une réunion » en notation native ("" si désactivé)."""
    sequence = QKeySequence.fromString(str(config.get(CLE_RACCOURCI) or ""))
    return sequence.toString(QKeySequence.SequenceFormat.NativeText)


def icone_systeme(article: bool = True) -> str:
    """Où vit l'icône de l'app, dans les mots de l'OS (« l'icône de la barre de
    menus » sur macOS). `article=False` : sans « l' », pour une énumération."""
    if sys.platform == "darwin":
        lieu = "icône de la barre de menus"
    elif sys.platform == "win32":
        lieu = "icône de la zone de notification"
    else:
        lieu = "icône de la barre supérieure"
    return f"l'{lieu}" if article else lieu
