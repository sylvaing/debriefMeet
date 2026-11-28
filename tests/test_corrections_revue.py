"""Corrections après les deux revues de la refonte (docs/54 §10, « Corrections après
revue »). Tests d'EFFET : chaque défaut est d'abord reproduit (le test échouait sur
`0a322fd`), puis corrigé."""
from __future__ import annotations

import pytest

from debrief_meet.core.fichiers import chemin_cr_mistral
from debrief_meet.core.modes import MachineEtats
from debrief_meet.ui import reunion_view as rv_module
from debrief_meet.ui.panneau_selection import TOOLTIP_AUDIO_AUCUNE
from debrief_meet.ui.reunion_view import ReunionView
from tests.test_reunion_view import (
    FauxGestionnaire,
    FauxGestionnaireCRMistral,
    _config,
    _reunion_avec_audio,
    _reunion_en_attente,
    _selectionner,
    _selectionner_md,
)


@pytest.fixture
def machine(qapp):
    return MachineEtats()


def _audio(md):
    return [p for p in md.parent.iterdir() if p.suffix in (".wav", ".opus")]


# ── 1. Sélection multiple « Supprimer l'audio (garde le texte) » ─────────────────

def test_selection_supprimer_audio_epargne_audio_seul_et_job(qapp, machine, tmp_path, monkeypatch):
    texte = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    audio_seul = _reunion_en_attente(tmp_path, nom="2026-01-02_10-00-00")
    en_job = _reunion_avec_audio(tmp_path, nom="2026-01-03_10-00-00")
    gcr = FauxGestionnaireCRMistral(job=en_job)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=gcr)
    _selectionner(vue, 0, 1, 2)
    notes = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *a, **k: notes.append(k.get("note", "")) or True)
    assert vue._panneau_selection.bouton_audio.isEnabled()
    vue._panneau_selection.bouton_audio.click()
    assert _audio(texte) == []                  # seule éligible : vidée
    assert len(_audio(audio_seul)) == 2         # « Audio seul » : garde tout
    assert len(_audio(en_job)) == 2             # job en cours : intouchée
    assert "2 réunions sont ignorées" in notes[0]


def test_selection_sans_reunion_eligible_grise_le_bouton(qapp, machine, tmp_path, monkeypatch):
    _reunion_en_attente(tmp_path, nom="2026-01-02_10-00-00")
    _reunion_en_attente(tmp_path, nom="2026-01-03_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner(vue, 0, 1)
    bouton = vue._panneau_selection.bouton_audio
    assert not bouton.isEnabled()
    assert bouton.toolTip() == TOOLTIP_AUDIO_AUCUNE
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: pytest.fail("pas de dialogue"))
    bouton.click()                              # inactif : aucun effet
