"""Notifications et menu de l'icône pour la file (#20)."""
from __future__ import annotations

import pytest

from debrief_meet.core.erreurs_traitement import Categorie
from debrief_meet.core.fichiers import definir_titre, identite_reunion
from debrief_meet.core.mistral.client import ErreurAuthMistral, ErreurMistral
from debrief_meet.core.modes import MachineEtats
from debrief_meet.ui import textes_file
from debrief_meet.ui import tray as mod_tray
from debrief_meet.ui.fenetre_principale import FenetrePrincipale
from debrief_meet.ui.tray import IconeTray
from tests.test_gestionnaire_file import _reunions, banc  # noqa: F401
from tests.test_notifications_natives import FauxNatif, _libelles


@pytest.fixture
def barre(banc, tmp_path, qtbot, mode_distant):  # noqa: F811
    banc.config.set("dossier_reunions", str(tmp_path))
    banc.config.set("notifications", True)
    banc.config.set("mistral_confidentialite_acceptee", True)

    class Barre:
        pass
    b = Barre()
    b.machine, b.natif = MachineEtats(), FauxNatif()
    b.fen = FenetrePrincipale(b.machine, banc.config, gestionnaire=banc.local,
                              gestionnaire_cr_mistral=banc.mistral, file=banc.file)
    b.tray = IconeTray(b.machine, banc.config, fenetre_principale=b.fen,
                       gestionnaire=banc.local, gestionnaire_cr_mistral=banc.mistral,
                       notifications=b.natif, file=banc.file)
    b.publiees = lambda: [(n.titre, n.texte) for n, _, _ in b.natif.publiees]
    yield b
    if b.machine.est_actif:
        b.machine.toggle_reunion()
    b.fen._recording_controller._timer.stop()
    b.fen.hide()


def _titrees(tmp_path, *titres):
    mds = _reunions(tmp_path, len(titres))
    for md, titre in zip(mds, titres):
        definir_titre(md, titre)
    return mds


def test_une_seule_reunion_notification_habituelle(barre, banc, tmp_path):  # noqa: F811
    md, = _titrees(tmp_path, "Comité produit")
    banc.file.generer_cr([md])
    banc.finir()
    (titre, texte), = barre.publiees()
    assert titre == "Compte-rendu prêt" and texte.startswith("Comité produit")
    assert _libelles(barre.natif.derniere) == ["Copier le CR", "Ouvrir"]


def test_transcrire_puis_cr_en_local_une_seule_notification(barre, banc, tmp_path,  # noqa: F811
                                                            mode_local):
    """L'étape Whisper n'est pas annoncée : seul le CR est ce qu'on attend."""
    banc.file.generer_cr(_titrees(tmp_path, "Comité produit"))
    banc.finir()
    assert [j for j, _ in banc.jobs] == ["whisper", "cr"]
    assert [t for t, _ in barre.publiees()] == ["Compte-rendu prêt"]


def test_trois_reunions_une_seule_notification(barre, banc, tmp_path):  # noqa: F811
    mds = _titrees(tmp_path, "Point hebdo", "Comité produit", "Atelier partenaires")
    banc.erreurs[identite_reunion(mds[2])] = ErreurMistral("texte illisible")
    banc.file.generer_cr(mds)
    banc.finir()
    assert barre.publiees() == [
        ("File terminée", "3 réunions traitées, 1 en échec : Atelier partenaires.")]
    assert _libelles(barre.natif.derniere) == ["Voir l'échec"]
    barre.natif.cliquer("voir_echec")
    assert barre.fen.isVisible()
    assert barre.fen._reunion_view._chemins_selectionnes() == [mds[2]]


def test_sans_echec_pas_de_bouton(barre, banc, tmp_path):  # noqa: F811
    banc.file.generer_cr(_titrees(tmp_path, "A", "B"))
    banc.finir()
    assert barre.publiees() == [("File terminée", "2 réunions traitées.")]
    assert barre.natif.derniere.actions == ()


def test_fin_pendant_un_enregistrement_dite_a_l_arret(barre, banc, tmp_path):  # noqa: F811
    barre.machine.toggle_reunion()
    banc.file.generer_cr(_titrees(tmp_path, "A", "B"))
    banc.finir()
    assert barre.publiees() == []
    barre.machine.toggle_reunion()
    assert barre.publiees() == [("File terminée", "2 réunions traitées.")]


def test_pause_dite_tout_de_suite_avec_sa_sortie(barre, banc, tmp_path, monkeypatch):  # noqa: F811
    mds = _titrees(tmp_path, "A", "B", "C")
    banc.erreurs[identite_reunion(mds[0])] = ErreurAuthMistral("401")
    banc.file.generer_cr(mds)
    banc.finir()
    assert barre.publiees() == [(
        "File en pause",
        "La clé Mistral a été refusée. 3 réunions attendent, rien n'est perdu.")]
    assert _libelles(barre.natif.derniere) == ["Corriger la clé"]
    ouverts = []
    monkeypatch.setattr(barre.fen._reunion_view, "_ouvrir_assistant_mistral",
                        lambda etape=0: ouverts.append(etape) or True)
    banc.erreurs.clear()
    barre.natif.cliquer(textes_file.CORRIGER_CLE)
    banc.finir()
    assert ouverts == [2]
    assert barre.publiees()[1:] == [("File terminée", "3 réunions traitées.")]


@pytest.mark.parametrize("reprise,attendu", [(False, ["File en pause"]), (True, ["File terminée"])])
def test_pause_pendant_un_enregistrement_dite_a_l_arret_si_elle_dure(
        barre, banc, tmp_path, reprise, attendu):  # noqa: F811
    mds = _titrees(tmp_path, "A", "B")
    barre.machine.toggle_reunion()
    banc.erreurs[identite_reunion(mds[0])] = ErreurAuthMistral("401")
    banc.file.generer_cr(mds)
    banc.finir()
    assert barre.publiees() == []
    if reprise:
        banc.erreurs.clear()
        banc.file.reprendre()
        banc.finir()
    barre.machine.toggle_reunion()
    assert [t for t, _ in barre.publiees()] == attendu


def test_reglage_notifications_coupe_aussi_la_file(barre, banc, tmp_path):  # noqa: F811
    banc.config.set("notifications", False)
    banc.file.generer_cr(_titrees(tmp_path, "A", "B"))
    banc.finir()
    assert barre.publiees() == []


def test_chaque_sortie_de_pause_a_son_jeu_de_boutons_declare():
    for categorie in textes_file.PAUSES:
        geste = textes_file.PAUSES[categorie].geste
        cle = geste[1] if geste else textes_file.REPRENDRE
        assert (mod_tray.ACTIONS_PAUSE[cle],) in mod_tray.JEUX_ACTIONS
    assert Categorie.CLE in textes_file.PAUSES


def test_ligne_d_etat_du_menu_au_repos_seulement(barre, banc, tmp_path):  # noqa: F811
    mds = _titrees(tmp_path, "Comité R&D", "B", "C")
    repos = barre.tray.entrees_visibles()
    banc.barriere.clear()
    banc.file.generer_cr(mds)
    attendu = "Compte-rendu · Comité R&&D — 2 réunions en attente"
    assert barre.tray.entrees_visibles() == [attendu, "──", *repos]
    assert not barre.tray.action_visible("Compte-rendu").isEnabled()
    barre.machine.toggle_reunion()
    assert not any("Compte-rendu" in e for e in barre.tray.entrees_visibles())
    barre.machine.toggle_reunion()
    assert barre.tray.entrees_visibles()[0] == attendu
    banc.finir()
    assert barre.tray.entrees_visibles() == repos


def test_ligne_d_etat_en_pause(barre, banc, tmp_path):  # noqa: F811
    mds = _titrees(tmp_path, "A", "B")
    banc.erreurs[identite_reunion(mds[0])] = ErreurAuthMistral("401")
    banc.file.generer_cr(mds)
    banc.finir()
    assert barre.tray.entrees_visibles()[0] == (
        "File en pause : clé Mistral refusée — 2 réunions en attente")
