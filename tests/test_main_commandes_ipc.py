"""Commandes IPC / CLI de `__main__` après le retrait de la Dictée et du Journal
(docs/54 §5).

Un raccourci bureau créé avant (`debriefMeet --toggle`, `--toggle-journal`) doit
finir **silencieusement, dans tous les modes** : ni erreur d'argparse, ni
enregistrement démarré. On teste l'EFFET sur la vraie `MachineEtats`, via la vraie
fonction appelée par le serveur IPC et par la commande initiale.
"""
from __future__ import annotations

import logging

import pytest

from debrief_meet.__main__ import _commande_depuis_args, _parser, executer_commande_ipc
from debrief_meet.core.modes import MachineEtats, Mode

_LOGGER = logging.getLogger("debrief_meet.test_ipc")


@pytest.fixture
def machine(qapp):
    return MachineEtats()


@pytest.mark.parametrize("mode", ["mode_local", "mode_distant"])
@pytest.mark.parametrize("cmd", ["toggle", "toggle-journal"])
def test_anciennes_commandes_ne_demarrent_rien(machine, cmd, mode, request, caplog):
    request.getfixturevalue(mode)
    changements = []
    machine.mode_change.connect(changements.append)

    with caplog.at_level(logging.DEBUG, logger=_LOGGER.name):
        executer_commande_ipc(machine, cmd, _LOGGER)

    assert machine.mode is Mode.IDLE
    assert changements == []
    # « Silencieusement » : rien qui ressemble à une anomalie dans le log.
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize("cmd", ["toggle", "toggle-journal"])
def test_anciennes_commandes_n_arretent_pas_une_reunion_en_cours(machine, cmd):
    """Une commande retirée ne doit pas être rabattue sur la réunion : arrêter
    l'enregistrement en cours par un vieux raccourci « Dictée » serait pire que rien."""
    machine.toggle_reunion()
    executer_commande_ipc(machine, cmd, _LOGGER)
    assert machine.mode is Mode.REUNION


@pytest.mark.parametrize("mode", ["mode_local", "mode_distant"])
def test_toggle_reunion_bascule_toujours(machine, mode, request):
    request.getfixturevalue(mode)
    executer_commande_ipc(machine, "toggle-reunion", _LOGGER)
    assert machine.mode is Mode.REUNION
    executer_commande_ipc(machine, "toggle-reunion", _LOGGER)
    assert machine.mode is Mode.IDLE


def test_commande_inconnue_signalee(machine, caplog):
    with caplog.at_level(logging.WARNING, logger=_LOGGER.name):
        executer_commande_ipc(machine, "n-importe-quoi", _LOGGER)
    assert machine.mode is Mode.IDLE
    assert any("inconnue" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("argv, attendu", [
    (["--toggle"], "toggle"),
    (["--toggle-journal"], "toggle-journal"),
    (["--toggle-reunion"], "toggle-reunion"),
])
def test_anciennes_options_toujours_acceptees_par_argparse(argv, attendu):
    """Sans elles, un vieux raccourci bureau sortirait en erreur d'argparse (code 2)
    au lieu de finir silencieusement."""
    assert _commande_depuis_args(_parser().parse_args(argv)) == attendu


def test_anciennes_options_masquees_de_l_aide():
    aide = _parser().format_help()
    assert "--toggle-reunion" in aide
    assert "--toggle-journal" not in aide
    assert "Dictée" not in aide and "Journal" not in aide
