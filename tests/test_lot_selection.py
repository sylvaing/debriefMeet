"""Composition d'un lot depuis la sélection multiple (#18)."""
from __future__ import annotations

from pathlib import Path

from debrief_meet.ui.lot_selection import NOTE_REFAIRE, Candidat, composer


def _c(jour, **k):
    return Candidat(Path(f"/r/2026-12-{jour:02d}_09-00-00/transcription.md"), f"R{jour}", **k)


def _composer(candidats, **k):
    defauts = dict(refaire=False, peut_rediger=True, peut_transcrire=True, agenda=False)
    return composer(candidats, **{**defauts, **k})


AUDIO = dict(audio=True)
TEXTE = dict(audio=True, texte=True)
CR = dict(audio=True, texte=True, cr=True)


def _jours(cs):
    return [int(c.titre[1:]) for c in cs]


def test_ordre_chronologique_quel_que_soit_l_ordre_des_clics():
    lot = _composer([_c(9, **AUDIO), _c(2, **AUDIO), _c(5, **TEXTE)])
    assert _jours(lot.cr) == [2, 5, 9] and _jours(lot.transcription) == [2, 9]


def test_phrases_de_la_maquette():
    lot = _composer([_c(1, **AUDIO), _c(2, **AUDIO), _c(3, **TEXTE), _c(4, **CR)])
    assert len(lot.cr) == 3
    assert lot.resume == ("2 réunions seront transcrites avant leur CR. "
                          "1 a déjà son CR, elle est ignorée.")
    lot = _composer([_c(1, **AUDIO), _c(2, **CR), _c(3, **CR)])
    assert lot.resume == ("1 réunion sera transcrite avant son CR. "
                          "2 ont déjà leur CR, elles sont ignorées.")


def test_deja_en_file_et_sans_audio_ignorees_avec_une_phrase():
    lot = _composer([_c(1, occupee=True, **AUDIO), _c(2), _c(3, **TEXTE)])
    assert _jours(lot.cr) == [3] and lot.transcription == ()
    assert "1 est déjà dans la file" in lot.resume and "1 n'a plus d'audio" in lot.resume


def test_texte_sans_audio_a_droit_a_son_cr():
    lot = _composer([_c(1, texte=True), _c(2, texte=True)], refaire=True)
    assert len(lot.cr) == 2 and lot.transcription == ()


def test_refaire_reprend_tout_et_le_dit():
    reunions = [_c(1, **AUDIO), _c(2, **TEXTE), _c(3, **CR)]
    lot = _composer(reunions, refaire=True)
    assert len(lot.cr) == 3 and len(lot.transcription) == 3
    assert lot.note == NOTE_REFAIRE and "ignorée" not in lot.resume


def test_rien_a_faire_aucune_cible():
    lot = _composer([_c(1, **CR), _c(2, **CR)])
    assert lot.cr == () and lot.transcription == ()


def test_sans_cle_mistral_transcription_locale_seulement():
    lot = _composer([_c(1, **AUDIO), _c(2, **CR)], peut_rediger=False)
    assert lot.cr == () and _jours(lot.transcription) == [1] and "CR" not in lot.resume


def test_reunions_non_associees_comptees_seulement_si_l_agenda_est_connecte():
    reunions = [_c(1, **AUDIO), _c(2, **AUDIO), _c(3, associee=True, **TEXTE)]
    assert _composer(reunions).note == ""
    assert _composer(reunions, agenda=True).note.startswith(
        "2 réunions ne sont pas associées à un événement BlueMind")
