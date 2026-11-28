from __future__ import annotations

import pytest

from debrief_meet.core.modes import MachineEtats, Mode


@pytest.fixture
def machine(qapp):
    """MachineEtats fraîche (QObject — nécessite une QApplication)."""
    return MachineEtats()


class TestEtatInitial:
    def test_mode_initial_idle(self, machine):
        assert machine.mode == Mode.IDLE

    def test_non_actif_initialement(self, machine):
        assert not machine.est_actif


class TestToggleReunion:
    def test_toggle_demarre_reunion(self, machine):
        machine.toggle_reunion()
        assert machine.mode == Mode.REUNION

    def test_toggle_deux_fois_retourne_idle(self, machine):
        machine.toggle_reunion()
        machine.toggle_reunion()
        assert machine.mode == Mode.IDLE


class TestModesRetires:
    def test_plus_que_repos_et_reunion(self):
        """Dictée et Journal retirés (docs/54 §5)."""
        assert [m.name for m in Mode] == ["IDLE", "REUNION"]

    def test_plus_de_bascule_dictee_ni_journal(self, machine):
        assert not hasattr(machine, "toggle_dictee")
        assert not hasattr(machine, "toggle_journal")


class TestChrono:
    """`elapsed_seconds()` — refonte design (barres d'action de capture).

    Calculé à la demande sur une horloge monotone, sans QTimer côté machine — la
    mise à jour périodique d'un affichage est portée par le composant UI qui en
    a besoin (`RecordingController`/`BoutonEnregistrement`), pas par le core."""

    def test_elapsed_zero_au_repos(self, machine):
        assert machine.elapsed_seconds() == 0

    def test_elapsed_zero_au_demarrage(self, machine):
        machine.toggle_reunion()
        assert machine.elapsed_seconds() == 0

    def test_elapsed_augmente_avec_le_temps(self, machine, qtbot):
        machine.toggle_reunion()
        qtbot.wait(1100)
        assert machine.elapsed_seconds() >= 1

    def test_arret_reinitialise_elapsed(self, machine, qtbot):
        machine.toggle_reunion()
        qtbot.wait(1100)
        assert machine.elapsed_seconds() >= 1
        machine.toggle_reunion()  # arrêt
        assert machine.elapsed_seconds() == 0


class TestSignaux:
    def test_signal_mode_change_emis(self, machine, qtbot):
        with qtbot.waitSignal(machine.mode_change, timeout=1000) as blocker:
            machine.toggle_reunion()
        assert blocker.args[0] == Mode.REUNION

    def test_signal_idle_emis_au_stop(self, machine, qtbot):
        machine.toggle_reunion()
        with qtbot.waitSignal(machine.mode_change, timeout=1000) as blocker:
            machine.toggle_reunion()
        assert blocker.args[0] == Mode.IDLE
