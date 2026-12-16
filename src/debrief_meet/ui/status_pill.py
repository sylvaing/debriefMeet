"""États d'une réunion et leur pastille (docs/54 §4.2).

La pastille est peinte par le délégué de la liste (`liste_reunions.py`) : ce module
ne porte que la **table état → libellé / couleurs**, sans widget, pour que la liste
et le panneau de sélection multiple affichent exactement les mêmes mots.

L'état *Échec* (docs/54 §4.8, chantier 3) : un traitement a posteriori a échoué sur
la réunion et l'échec n'est pas encore résolu (mémorisé par `CaptureModel`).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum, auto

from debrief_meet.ui.textes_file import ordinal
from debrief_meet.ui.theme import C


class HistoryState(Enum):
    EN_COURS = auto()                 # enregistrement live (ligne sentinelle en tête)
    AUDIO_SEUL = auto()
    TRANSCRIT = auto()
    CR_DISPONIBLE = auto()
    CR_EN_COURS = auto()              # job CR Mistral sur cette réunion
    TRANSCRIPTION_EN_COURS = auto()   # job de transcription (locale ou Mistral)
    EN_ATTENTE = auto()               # dans la file de traitements
    EN_PAUSE = auto()                 # en tête d'une file arrêtée
    ECHEC = auto()                    # dernier traitement en échec, non résolu


@dataclass(frozen=True)
class Badge:
    label: str
    fg: str
    bg: str
    bordure: str = ""       # contour seul : rien ne tourne encore sur la réunion


_BADGES: dict[HistoryState, Badge] = {
    HistoryState.EN_COURS: Badge("En cours", C.DANGER, C.SURFACE),
    HistoryState.AUDIO_SEUL: Badge("Audio seul", C.INK600, C.NEUTRAL_BG),
    HistoryState.TRANSCRIT: Badge("Transcrit", C.ACCENT_INK, C.ACCENT_SOFT),
    HistoryState.CR_DISPONIBLE: Badge("CR disponible", C.SUCCESS_INK, C.SUCCESS_BG),
    HistoryState.CR_EN_COURS: Badge("CR en cours", C.JOB_INK, C.JOB_BG),
    HistoryState.TRANSCRIPTION_EN_COURS: Badge("Transcription…", C.JOB_INK, C.JOB_BG),
    HistoryState.EN_ATTENTE: Badge("En attente", C.JOB_INK, C.SURFACE, C.JOB_BORDER),
    HistoryState.EN_PAUSE: Badge("En pause", C.DANGER, C.SURFACE, C.DANGER_BORDER),
    HistoryState.ECHEC: Badge("Échec", C.DANGER, C.DANGER_BG),
}


def badge_pour_etat(etat: HistoryState, rang: int | None = None) -> Badge:
    """`rang` : place dans la file, citée par « En attente · 2ᵉ »."""
    badge = _BADGES[etat]
    if etat is HistoryState.EN_ATTENTE and rang is not None:
        return replace(badge, label=f"{badge.label} · {ordinal(rang)}")
    return badge
