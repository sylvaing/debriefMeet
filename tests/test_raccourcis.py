from __future__ import annotations

import sys

import pytest

from debrief_meet.core.modes import MachineEtats, Mode
from debrief_meet.core.raccourcis import ACTIONS, appliquer_raccourcis, libelle_modificateurs
from tests.fakes.adapters import RaccourcisFake


# Défaut dépendant de l'OS (décision D3, docs/31 §3.1) : Ctrl+Alt+R sur Windows,
# Meta+Alt+Ctrl+R ailleurs — ces tests tournent aussi sur la VM Windows (build gate
# docs/32). Les anciens Ctrl+Alt+D/J (Dictée/Journal) ont disparu avec ces modes
# (docs/54 §5).
_R = "Ctrl+Alt+R" if sys.platform == "win32" else "Meta+Alt+Ctrl+R"
_D, _J = (("Ctrl+Alt+D", "Ctrl+Alt+J") if sys.platform == "win32"
          else ("Meta+Alt+Ctrl+D", "Meta+Alt+Ctrl+J"))


@pytest.fixture
def machine(qapp):
    return MachineEtats()


def _config(tmp_path, **kv):
    from debrief_meet.core.config import Config
    cfg = Config(chemin=tmp_path / "config.json")
    for k, v in kv.items():
        cfg.set(k, v)
    return cfg


@pytest.mark.parametrize("mode", ["mode_local", "mode_distant"])
def test_seul_le_raccourci_reunion_est_enregistre(machine, raccourcis_fake, tmp_path, mode, request):
    """Dans les deux modes : plus aucune combinaison Dictée/Journal confiée à l'OS,
    donc l'OS ne peut plus en délivrer."""
    request.getfixturevalue(mode)
    cfg = _config(tmp_path)
    echecs = appliquer_raccourcis(raccourcis_fake, cfg, machine)
    assert echecs == []
    assert set(raccourcis_fake.enregistres) == {_R}
    assert _D not in raccourcis_fake.enregistres and _J not in raccourcis_fake.enregistres


def test_callback_bascule_bien_la_machine(machine, raccourcis_fake, tmp_path):
    cfg = _config(tmp_path)
    appliquer_raccourcis(raccourcis_fake, cfg, machine)

    raccourcis_fake.enregistres[_R]()
    assert machine.mode == Mode.REUNION
    raccourcis_fake.enregistres[_R]()
    assert machine.mode == Mode.IDLE


def test_reapplication_desactive_avant_de_reenregistrer(machine, raccourcis_fake, tmp_path):
    cfg = _config(tmp_path)
    appliquer_raccourcis(raccourcis_fake, cfg, machine)
    appliquer_raccourcis(raccourcis_fake, cfg, machine)
    assert raccourcis_fake.appels_desactiver_tous == 2
    assert len(raccourcis_fake.enregistres) == 1   # pas de doublon


def test_combinaison_vide_non_enregistree_sans_echec(machine, raccourcis_fake, tmp_path):
    cfg = _config(tmp_path, raccourci_reunion="")
    echecs = appliquer_raccourcis(raccourcis_fake, cfg, machine)
    assert echecs == []
    assert raccourcis_fake.enregistres == {}


def test_combinaison_refusee_reportee_dans_les_echecs(machine, tmp_path):
    fake = RaccourcisFake(refuser={_R})
    cfg = _config(tmp_path)
    echecs = appliquer_raccourcis(fake, cfg, machine)
    assert echecs == [_R]
    assert not fake.enregistres


# ── Défauts (bouton « Réinitialiser », refonte design) ──────────────────────────

def test_defauts_actions_correspondent_aux_defauts_config(tmp_path):
    """`ACTIONS` (utilisé par « Réinitialiser les défauts ») doit rester aligné
    sur `Config._DEFAUTS` — sinon une réinitialisation sur Windows réintroduirait
    Meta (touche Windows, décision D3) au lieu de Ctrl+Alt+<lettre>."""
    from debrief_meet.core.config import Config
    cfg = Config(chemin=tmp_path / "config.json")
    for cle, defaut, _nom in ACTIONS:
        assert defaut == cfg.get(cle)


def test_une_seule_action_reunion():
    assert [cle for cle, _d, _n in ACTIONS] == ["raccourci_reunion"]


# ── Libellés de modificateurs par OS (docs/handoff §9) ──────────────────────────

def test_libelle_modificateurs_ne_code_jamais_en_dur_hors_plateforme(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert libelle_modificateurs(("Meta", "Ctrl", "Alt")) == "⌘/⌃/⌥"

    monkeypatch.setattr(sys, "platform", "win32")
    assert libelle_modificateurs(("Meta", "Ctrl", "Alt")) == "Win/Ctrl/Alt"
