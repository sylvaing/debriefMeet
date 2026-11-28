"""États d'une réunion et leur pastille (docs/54 §4.2).

La pastille est peinte par le délégué de la liste (`liste_reunions.py`) : ce module
ne porte que la **table état → libellé / couleurs**, sans widget, pour que la liste
et le panneau de sélection multiple affichent exactement les mêmes mots.

L'état *Échec* (docs/54 §4.8) arrive au chantier 3 : il s'ajoutera ici comme une
entrée de plus — la pastille se dimensionne sur son libellé, la ligne n'a rien à
réserver.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from debrief_meet.ui.theme import C


class HistoryState(Enum):
    EN_COURS = auto()                 # enregistrement live (ligne sentinelle en tête)
    AUDIO_SEUL = auto()
    TRANSCRIT = auto()
    CR_DISPONIBLE = auto()
    CR_EN_COURS = auto()              # job CR Mistral sur cette réunion
    TRANSCRIPTION_EN_COURS = auto()   # job de transcription (locale ou Mistral)


@dataclass(frozen=True)
class Badge:
    label: str
    fg: str
    bg: str


_BADGES: dict[HistoryState, Badge] = {
    HistoryState.EN_COURS: Badge("En cours", C.DANGER, C.SURFACE),
    HistoryState.AUDIO_SEUL: Badge("Audio seul", C.INK600, C.NEUTRAL_BG),
    HistoryState.TRANSCRIT: Badge("Transcrit", C.ACCENT_INK, C.ACCENT_SOFT),
    HistoryState.CR_DISPONIBLE: Badge("CR disponible", C.SUCCESS_INK, C.SUCCESS_BG),
    HistoryState.CR_EN_COURS: Badge("CR en cours", C.JOB_INK, C.JOB_BG),
    HistoryState.TRANSCRIPTION_EN_COURS: Badge("Transcription…", C.JOB_INK, C.JOB_BG),
}


def badge_pour_etat(etat: HistoryState) -> Badge:
    return _BADGES[etat]
