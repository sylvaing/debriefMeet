from __future__ import annotations

import pytest

from debrief_meet.ui.status_pill import HistoryState, badge_pour_etat


@pytest.mark.parametrize("etat", list(HistoryState))
def test_badge_pour_etat_a_un_libelle_et_des_couleurs(etat):
    badge = badge_pour_etat(etat)
    assert badge.label
    assert badge.fg.startswith("#")
    assert badge.bg.startswith("#")


def test_libelles_de_la_maquette():
    """Libellés exacts des pastilles (docs/54 §4.2, maquette `Main.dc.html`)."""
    assert [badge_pour_etat(e).label for e in (
        HistoryState.AUDIO_SEUL, HistoryState.TRANSCRIT, HistoryState.CR_DISPONIBLE,
        HistoryState.CR_EN_COURS, HistoryState.TRANSCRIPTION_EN_COURS, HistoryState.EN_COURS,
    )] == ["Audio seul", "Transcrit", "CR disponible", "CR en cours", "Transcription…", "En cours"]
