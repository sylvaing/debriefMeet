"""États vides de la fenêtre (docs/54 §4.10) : panneau « Votre première réunion »,
encart BlueMind qui ouvre l'assistant, et câblage de la recherche dans la fenêtre.
Tests d'effet : clic réel sur les boutons, état relu sur la vue."""
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtGui import QKeySequence
from scipy.io import wavfile

from debrief_meet.core.config import Config
from debrief_meet.core.modes import MachineEtats, Mode
from debrief_meet.ui import assistant_bluemind
from debrief_meet.ui import reunion_view as rv
from debrief_meet.ui.etats_vides import texte_etape_demarrer
from debrief_meet.ui.reunion_view import ReunionView


@pytest.fixture
def machine(qapp):
    return MachineEtats()


def _config(tmp_path, raccourci="Meta+Alt+Ctrl+R"):
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path / "reunions"))
    cfg.set("raccourci_reunion", raccourci)
    (tmp_path / "reunions").mkdir(exist_ok=True)
    return cfg


def _reunion(tmp_path, nom="2026-01-01_10-00-00"):
    dossier = tmp_path / "reunions" / nom
    dossier.mkdir(parents=True)
    md = dossier / "transcription.md"
    md.write_text("# brouillon", encoding="utf-8")
    wavfile.write(dossier / "moi.wav", 16000, np.zeros(1600, dtype=np.int16))
    return md


def _natif(sequence: str) -> str:
    return QKeySequence.fromString(sequence).toString(QKeySequence.SequenceFormat.NativeText)


# ── Panneau « Votre première réunion » ─────────────────────────────────────────

def test_aucune_reunion_affiche_la_premiere_reunion(qapp, machine, tmp_path):
    vue = ReunionView(_config(tmp_path), machine)
    assert vue._pile_detail.currentIndex() == rv._PAGE_PREMIERE
    texte = vue._panneau_premiere.etape_demarrer.texte.text()
    assert _natif("Meta+Alt+Ctrl+R") in texte                 # raccourci RÉEL
    assert "Votre micro et le son de la visio sont captés séparément." in texte


def test_raccourci_modifie_dans_la_config_est_celui_affiche(qapp, machine, tmp_path):
    vue = ReunionView(_config(tmp_path, raccourci="Ctrl+Shift+F9"), machine)
    assert _natif("Ctrl+Shift+F9") in vue._panneau_premiere.etape_demarrer.texte.text()


def test_raccourci_desactive_n_est_pas_cite():
    assert texte_etape_demarrer("", "icône de la barre de menus").startswith(
        "Bouton ci-dessus, ou icône de la barre de menus.")


def test_une_reunion_apparue_quitte_l_etat_vide(qapp, machine, tmp_path):
    vue = ReunionView(_config(tmp_path), machine)
    md = _reunion(tmp_path)
    vue.recharger()
    assert vue._pile_detail.currentIndex() != rv._PAGE_PREMIERE
    assert vue.reunion_affichee() == md                  # sélectionnée d'office


def test_premier_enregistrement_montre_le_panneau_d_enregistrement(qapp, machine, tmp_path):
    vue = ReunionView(_config(tmp_path), machine)
    vue.definir_etat_enregistrement(Mode.REUNION, 3)
    assert vue._pile_detail.currentIndex() == rv._PAGE_ENREGISTREMENT


def test_signal_aucune_reunion_suit_le_contenu(qapp, machine, tmp_path):
    vue = ReunionView(_config(tmp_path), machine)
    etats = []
    vue.aucune_reunion_change.connect(etats.append)
    _reunion(tmp_path)
    vue.recharger()
    assert etats == [False]


# ── Encart « Connecter votre agenda BlueMind » ─────────────────────────────────

def test_encart_agenda_visible_sans_bluemind(qapp, machine, tmp_path):
    vue = ReunionView(_config(tmp_path), machine)
    assert not vue._panneau_premiere.encart_agenda.isHidden()


def test_encart_agenda_absent_si_bluemind_configure(qapp, machine, tmp_path):
    cfg = _config(tmp_path)
    cfg.set("bluemind_url", "https://bm.exemple.com/api")
    cfg.set("bluemind_email", "alix@exemple.com")
    cfg.set("bluemind_token", "cle")
    vue = ReunionView(cfg, machine)
    assert vue._panneau_premiere.encart_agenda.isHidden()


class _FausseSynchro:
    def __init__(self):
        self.reinitialisations = 0

    def configuree(self):
        return False

    def reinitialiser(self):
        self.reinitialisations += 1

    def en_cours(self):
        return False


def test_connecter_ouvre_l_assistant_puis_l_encart_disparait(qapp, machine, tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    synchro = _FausseSynchro()
    appels = []

    def faux_ouvrir(config, parent=None, *, etape=0, sur_connexion=None):
        appels.append(etape)
        config.set("bluemind_url", "https://bm.exemple.com/api")
        config.set("bluemind_email", "alix@exemple.com")
        config.set("bluemind_token", "cle")
        sur_connexion()
        return True

    monkeypatch.setattr(assistant_bluemind, "ouvrir_assistant_bluemind", faux_ouvrir)
    vue = ReunionView(cfg, machine, synchro_bluemind=synchro)
    vue._panneau_premiere.bouton_connecter.click()
    assert appels == [0]
    assert synchro.reinitialisations == 1                    # resynchro complète
    assert vue._panneau_premiere.encart_agenda.isHidden()


def test_connecter_abandonne_garde_l_encart(qapp, machine, tmp_path, monkeypatch):
    monkeypatch.setattr(assistant_bluemind, "ouvrir_assistant_bluemind",
                        lambda *a, **k: False)
    vue = ReunionView(_config(tmp_path), machine)
    vue._panneau_premiere.bouton_connecter.click()
    assert not vue._panneau_premiere.encart_agenda.isHidden()


# ── Fenêtre : recherche grisée, « Effacer la recherche » vide le champ ─────────

def _fenetre(cfg):
    from debrief_meet.core import mode_transcription
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    mode_transcription.initialiser(cfg)
    fen = FenetrePrincipale(MachineEtats(), cfg)
    fen._recording_controller._timer.stop()
    return fen


def test_recherche_grisee_tant_qu_aucune_reunion(qapp, tmp_path):
    cfg = _config(tmp_path)
    fen = _fenetre(cfg)
    assert not fen._barre.recherche.isEnabled()
    _reunion(tmp_path)
    fen._reunion_view.recharger()
    assert fen._barre.recherche.isEnabled()


def test_effacer_la_recherche_vide_le_champ_de_la_barre(qapp, tmp_path):
    cfg = _config(tmp_path)
    _reunion(tmp_path)
    fen = _fenetre(cfg)
    fen._barre.recherche.setText("portail client")
    volet = fen._reunion_view._volet
    assert volet.vide.titre.text() == "Aucune réunion ne contient « portail client »"
    volet.vide.bouton.click()
    assert fen._barre.recherche.text() == ""
    assert volet.vide.isHidden() and volet.proxy.rowCount() == 1
