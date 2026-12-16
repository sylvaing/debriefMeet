"""Enregistrer pendant que la file tourne, et l'inverse (#19) : vrai orchestrateur, vraie
fenêtre, vrais gestionnaires ; captures, Whisper et Mistral simulés."""
from __future__ import annotations

import threading

import pytest

from debrief_meet.core.fichiers import identite_reunion, transcription_en_attente
from debrief_meet.core.modes import MachineEtats
from debrief_meet.ui.fenetre_principale import FenetrePrincipale
from debrief_meet.ui.status_pill import HistoryState
from tests.test_gestionnaire_file import _reunions, banc  # noqa: F401
from tests.test_reunion import _creer
from tests.test_reunion_view import _reunion_avec_audio, _selectionner_md


class Poste:
    def __init__(self, banc, dossier, qtbot, live):  # noqa: F811
        self.banc, self.dossier, self.qtbot = banc, dossier, qtbot
        banc.config.set("dossier_reunions", str(dossier))
        banc.config.set("mistral_confidentialite_acceptee", True)
        self.machine = MachineEtats()
        self.orch, _, _, self.moteur = _creer(self.machine, dossier, transcription_live=live,
                                              delai_termine_ms=10)
        banc.config.set("transcription_live", live)
        self.fenetre = FenetrePrincipale(
            self.machine, banc.config, gestionnaire=banc.local,
            gestionnaire_cr_mistral=banc.mistral, file=banc.file)
        self.fenetre.resize(1200, 780)
        self.orch.reunion_demarree.connect(self.fenetre.definir_reunion_active)
        self.fenetre.relier_enregistrement(self.orch)
        qtbot.addWidget(self.fenetre)
        self.vue = self.fenetre._reunion_view
        self.vue.recharger()

    def enregistrer(self):
        creees = []
        self.orch.reunion_demarree.connect(creees.append)
        self.machine.toggle_reunion()
        return creees[0]


@pytest.fixture
def poste(banc, tmp_path, qtbot, request, mode_local):  # noqa: F811
    p = Poste(banc, tmp_path, qtbot, getattr(request, "param", True))
    yield p
    if p.machine.est_actif:
        p.machine.toggle_reunion()
    p.orch.terminer()


def test_la_file_locale_garde_le_moteur_et_la_reunion_la_rejoint_a_l_arret(
        poste, banc, tmp_path, qtbot):  # noqa: F811
    a, b = _reunions(tmp_path, 2)
    banc.barriere.clear()
    banc.file.transcrire([a, b])
    md = poste.enregistrer()
    assert transcription_en_attente(md) and not poste.orch.moteur_pris()
    encart = poste.vue._panneau_enr.encart_cede
    assert not encart.isHidden()
    assert "Le panneau proposera" not in poste.vue._panneau_enr.rappel_detail.text()
    poste.machine.toggle_reunion()
    qtbot.waitUntil(lambda: banc.file.rang(md) == 2)
    assert poste.vue._modele.etat_affiche(poste.vue._ligne(md)) is HistoryState.EN_ATTENTE
    banc.finir()
    assert banc.jobs == [("whisper", identite_reunion(m)) for m in (a, b, md)]
    assert poste.moteur.appels_transcrire == []


def test_une_transcription_seulement_en_attente_suffit(poste, banc, tmp_path):  # noqa: F811
    """Le job en cours n'est que Mistral, mais Whisper attend derrière."""
    texte = _reunion_avec_audio(tmp_path, nom="2026-01-05_10-00-00")
    a, = _reunions(tmp_path, 1)
    banc.barriere.clear()
    banc.file.generer_cr([texte])
    banc.file.transcrire([a])
    poste.enregistrer()
    assert not poste.vue._panneau_enr.encart_cede.isHidden()


@pytest.mark.parametrize("poste", [False], indirect=True)
def test_direct_desactive_par_l_utilisateur_rien_n_est_ajoute(poste, banc, tmp_path, qtbot):  # noqa: F811
    a, = _reunions(tmp_path, 1)
    banc.barriere.clear()
    banc.file.transcrire([a])
    poste.enregistrer()
    assert poste.vue._panneau_enr.encart_cede.isHidden()
    poste.machine.toggle_reunion()
    qtbot.wait(50)
    assert banc.file.en_attente() == []
    banc.finir()
    assert len(banc.jobs) == 1


def test_reunion_en_direct_retient_whisper_mais_pas_mistral(poste, banc, tmp_path, qtbot):  # noqa: F811
    a, = _reunions(tmp_path, 1)
    texte = _reunion_avec_audio(tmp_path, nom="2026-01-05_10-00-00")
    poste.vue.recharger()
    poste.enregistrer()
    assert poste.orch.moteur_pris() and poste.vue._panneau_enr.encart_cede.isHidden()
    _selectionner_md(poste.vue, a)
    p = poste.vue._panneau
    assert p.note_file.text() == "Passera en 1ʳᵉ position dans la file"
    p.principale.bouton.click()
    assert p.detail().vide_attente[1].startswith("Reprendra après la réunion")
    assert poste.vue._bandeau_file.sous_titre.text() == "Reprendra après la réunion"
    banc.file.generer_cr([texte])                    # rien de local : passe devant
    qtbot.waitUntil(lambda: banc.jobs == [("cr", identite_reunion(texte))] and not banc.file._lance)
    assert banc.file.rang(a) == 1
    poste.machine.toggle_reunion()                   # dernière tranche, puis moteur rendu
    banc.finir()
    assert banc.jobs[1:] == [("whisper", identite_reunion(a))]


def test_la_derniere_tranche_garde_encore_le_moteur(poste, banc, tmp_path, qtbot, monkeypatch):  # noqa: F811
    """L'enregistrement est arrêté, mais sa dernière tranche se transcrit encore."""
    a, b = _reunions(tmp_path, 2)
    porte = threading.Event()
    transcrire = poste.moteur.transcrire
    monkeypatch.setattr(poste.moteur, "transcrire",
                        lambda *x, **k: (porte.wait(5), transcrire(*x, **k))[1])
    poste.enregistrer()
    banc.file.transcrire([a])
    poste.machine.toggle_reunion()
    qtbot.wait(50)
    banc.file.transcrire([b])
    qtbot.wait(50)
    assert not poste.machine.est_actif and banc.jobs == []
    porte.set()
    banc.finir()
    assert banc.jobs == [("whisper", identite_reunion(m)) for m in (a, b)]


def test_mode_distant_rien_ne_change(banc, tmp_path, qtbot, mode_distant):  # noqa: F811
    poste = Poste(banc, tmp_path, qtbot, True)
    a, = _reunions(tmp_path, 1)
    banc.barriere.clear()
    banc.file.transcrire([a], mistral=True)
    md = poste.enregistrer()
    assert poste.vue._panneau_enr.encart_cede.isHidden()
    poste.machine.toggle_reunion()
    qtbot.wait(50)
    assert banc.file.rang(md) is None
    banc.finir()
    poste.orch.terminer()
