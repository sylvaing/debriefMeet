"""File de traitements à l'écran (#17, #18, #20) : vrais gestionnaires, vrais QThread,
pipelines simulés (banc de `test_gestionnaire_file`)."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Signal

from debrief_meet.core.erreurs_traitement import Categorie
from debrief_meet.core.fichiers import chemin_cr_mistral, identite_reunion
from debrief_meet.core.file_traitements import Etape
from debrief_meet.core.mistral.client import (
    ErreurAuthMistral,
    ErreurMistral,
    ErreurQuotaMistral,
)
from debrief_meet.core.modes import EtatVisuel, MachineEtats
from debrief_meet.ui import actions_reunion as A
from debrief_meet.ui import bandeau_file as bf
from debrief_meet.ui import reunion_view as rv_module
from debrief_meet.ui import textes_file
from debrief_meet.ui.arbitre_etat_visuel import ArbitreEtatVisuel
from debrief_meet.ui.reunion_view import ReunionView
from debrief_meet.ui.sortie import confirmer_sortie
from debrief_meet.ui.status_pill import HistoryState
from tests.test_gestionnaire_file import Banc, _reunions, banc  # noqa: F401
from tests.test_reunion_view import _reunion_avec_audio, _selectionner_md


@pytest.fixture
def questions(monkeypatch):
    """Dialogues de confirmation montrés ; tous acceptés."""
    vues = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: vues.append(k) or True)
    return vues


@pytest.fixture
def vue(banc, tmp_path, qtbot, questions):  # noqa: F811
    banc.config.set("dossier_reunions", str(tmp_path))
    banc.config.set("mistral_confidentialite_acceptee", True)
    v = ReunionView(banc.config, MachineEtats(), gestionnaire=banc.local,
                    gestionnaire_cr_mistral=banc.mistral, file=banc.file)
    qtbot.addWidget(v)
    v.resize(1200, 780)
    v.show()
    return v


def _etat(vue, md):
    return vue._modele.etat_affiche(vue._ligne(md))


# ── Une seule porte d'entrée ────────────────────────────────────────────────────

def test_aucun_lancement_hors_de_la_file():
    """Un `lancer*()` appelé ailleurs partirait en parallèle de la file."""
    racine = Path(rv_module.__file__).parents[1]
    noms = {"lancer", "lancer_transcription"}
    fautifs = []
    for py in racine.rglob("*.py"):
        if py.name == "gestionnaire_file.py":
            continue
        for n in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr in noms
                    and not (isinstance(n.func.value, ast.Name) and n.func.value.id == "self")):
                fautifs.append(f"{py.relative_to(racine)}:{n.lineno}")
    assert fautifs == []


# ── Ajout, rang, retrait ────────────────────────────────────────────────────────

def test_clic_pendant_un_job_met_en_file_puis_traite(vue, banc, tmp_path, questions,  # noqa: F811
                                                     mode_distant):
    a, b, c = _reunions(tmp_path, 3)
    vue.recharger()
    banc.barriere.clear()
    _selectionner_md(vue, a)
    p = vue._panneau
    assert p.note_file.isHidden()                    # rien ne tourne : départ immédiat
    p.principale.bouton.click()
    assert _etat(vue, a) is HistoryState.TRANSCRIPTION_EN_COURS
    assert vue._bandeau_file.sous_titre.text() == "Rien d'autre en attente"
    assert vue._bandeau_file.bascule.isHidden()

    _selectionner_md(vue, b)
    assert p.principale.bouton.isEnabled()
    assert p.note_file.text() == "Passera en 1ʳᵉ position dans la file"
    p.principale.bouton.click()
    assert "Ajoutée à la file" in p.toast.text() and not p.toast.isHidden()
    assert p.en_attente.text() == "En attente · 1ʳᵉ dans la file"
    assert p.principale.isHidden() and not p.retirer.isHidden()
    titre, texte = p.detail().vide_attente
    assert titre == "Transcription en attente" and texte.startswith("Commencera après « ")

    _selectionner_md(vue, c)
    assert p.note_file.text() == "Passera en 2ᵉ position dans la file"
    p.principale.bouton.click()
    assert vue._bandeau_file.sous_titre.text() == "2 réunions en attente"

    # Retirée : elle redevient une réunion ordinaire, la suivante avance.
    _selectionner_md(vue, b)
    p.retirer.click()
    assert _etat(vue, b) is HistoryState.AUDIO_SEUL and not p.principale.isHidden()
    assert banc.file.rang(c) == 1
    banc.finir()
    assert banc.jobs == [("voxtral", identite_reunion(a)), ("voxtral", identite_reunion(c))]
    assert vue._bandeau_file.isHidden() and questions == []


def test_transcrire_puis_generer_le_cr_en_local_n_envoie_jamais_l_audio(
        vue, banc, tmp_path, mode_local):  # noqa: F811
    md, = _reunions(tmp_path, 1)
    vue.recharger()
    _selectionner_md(vue, md)
    menu = vue._panneau.menu_principale()
    assert [a.text() for a in menu.actions()] == ["Transcrire", "Transcrire puis générer le CR"]
    menu.actions()[1].trigger()
    banc.finir()
    ident = identite_reunion(md)
    assert banc.jobs == [("whisper", ident), ("cr", ident)]


def test_premier_envoi_en_local_dit_que_seul_le_texte_part(vue, banc, tmp_path,  # noqa: F811
                                                           questions, mode_local):
    banc.config.set("mistral_confidentialite_acceptee", False)
    md, = _reunions(tmp_path, 1)
    vue.recharger()
    vue._generer_cr_mistral(md)
    assert questions[0]["description"].startswith("La transcription part vers")
    banc.finir()


def test_supprimer_une_reunion_en_attente_la_retire(vue, banc, tmp_path, mode_distant):  # noqa: F811
    a, b = _reunions(tmp_path, 2)
    vue.recharger()
    banc.barriere.clear()
    banc.file.transcrire([a, b], mistral=True)
    vue._tout_supprimer(b)
    assert not b.parent.exists() and banc.file.en_attente() == []
    banc.finir()
    assert len(banc.jobs) == 1


# ── Bandeau ─────────────────────────────────────────────────────────────────────

def test_bandeau_deplie_montre_toute_la_file_meme_filtree(vue, banc, tmp_path,  # noqa: F811
                                                          mode_distant):
    mds = _reunions(tmp_path, 8)
    vue.recharger()
    banc.barriere.clear()
    banc.file.transcrire(mds[:7], mistral=True)
    banc.file.generer_cr([mds[7]])
    vue.definir_recherche("introuvable")             # la liste est vide, la file non
    b = vue._bandeau_file
    assert b.isVisible() and b.sous_titre.text() == "7 réunions en attente"
    b.bascule.click()
    assert b.est_deplie() and b.bascule.text() == "Réduire"
    assert [w.objectif.entier() for w in b.lignes] == ["Transcription"] * 6 + [
        "Transcription, puis compte-rendu"]
    # Plafonné à cinq lignes, le reste défile.
    assert b.defilement.height() == 5 * b.lignes[0].sizeHint().height()

    b.lignes[0].croix.click()
    assert banc.file.rang(mds[1]) is None and b.est_deplie()
    b.vider.click()
    assert banc.file.en_attente() == [] and not b.est_deplie() and b.isVisible()
    banc.finir()
    assert banc.jobs == [("voxtral", identite_reunion(mds[0]))]
    assert b.isHidden()


def test_le_bandeau_suit_le_renommage(vue, banc, tmp_path, mode_distant):  # noqa: F811
    a, b = _reunions(tmp_path, 2)
    vue.recharger()
    banc.barriere.clear()
    banc.file.transcrire([a, b], mistral=True)
    _selectionner_md(vue, b)
    vue._sur_renommage("Revue pipe T4")
    assert vue._bandeau_file.lignes[0].titre.entier() == "Revue pipe T4"
    banc.finir()
    assert banc.jobs[-1] == ("voxtral", identite_reunion(b))


# ── Pause ───────────────────────────────────────────────────────────────────────

def test_cle_refusee_met_en_pause_puis_corriger_reprend(vue, banc, tmp_path,  # noqa: F811
                                                        monkeypatch, mode_distant):
    a, b = _reunions(tmp_path, 2)
    vue.recharger()
    banc.erreurs[identite_reunion(a)] = ErreurAuthMistral("401")
    banc.file.generer_cr([a, b])
    banc.finir()
    assert banc.file.pause().erreur.categorie is Categorie.CLE
    bandeau = vue._bandeau_file
    assert bandeau.etat().ton == bf.TON_PAUSE
    assert bandeau.titre.entier() == "File en pause : clé Mistral refusée"
    assert bandeau.sous_titre.text() == "2 réunions en attente"
    assert [x.text() for x in bandeau.boutons] == ["Corriger la clé", "Reprendre"]
    assert _etat(vue, a) is HistoryState.EN_PAUSE and _etat(vue, b) is HistoryState.EN_ATTENTE
    _selectionner_md(vue, a)
    p = vue._panneau
    assert p.bandeau.titre.text() == "La clé Mistral a été refusée"
    assert p.detail().vide_attente == ("La transcription attend", "L'audio est intact.")
    assert not p.retirer.isHidden() and p.boutons_echec == []

    # Assistant abandonné : toujours en pause. Clé acceptée : repart de la même réunion.
    reponses = [False, True]
    monkeypatch.setattr(vue, "_ouvrir_assistant_mistral", lambda etape=0: reponses.pop(0))
    bandeau.boutons[0].click()
    assert banc.file.pause() is not None
    banc.erreurs.clear()
    banc.jobs.clear()
    bandeau.boutons[0].click()
    banc.finir()
    assert banc.jobs == [("cr", identite_reunion(a)), ("cr", identite_reunion(b))]


def test_modele_refuse_ouvre_les_preferences_des_comptes_rendus(vue, qtbot):
    with qtbot.waitSignal(vue.section_demandee) as s:
        vue._bandeau_file.action.emit(textes_file.CHOISIR_MODELE)
    assert s.args == ["Comptes-rendus"]


def test_la_section_demandee_existe_dans_les_preferences():
    import inspect

    from debrief_meet.ui import preferences_view
    assert '"Comptes-rendus"' in inspect.getsource(preferences_view)


def test_toute_cause_de_pause_a_ses_textes():
    from debrief_meet.core.file_traitements import SUITES, Suite
    arretent = {c for c, s in SUITES.items() if s is not Suite.CONTINUER}
    assert arretent <= set(textes_file.PAUSES)
    for c in textes_file.PAUSES:
        titre, texte = textes_file.texte_pause_reunion(c)
        assert titre and texte.startswith("La file est en pause")


def test_reessayer_apres_un_echec_de_transcription_locale_relance_aussi_le_cr(
        vue, banc, tmp_path, mode_local):  # noqa: F811
    a, b = _reunions(tmp_path, 2)
    vue.recharger()
    banc.erreurs[identite_reunion(a)] = RuntimeError("moteur")
    banc.file.generer_cr([a, b])
    banc.finir()
    assert _etat(vue, a) is HistoryState.ECHEC       # propre à la réunion : la file a continué
    banc.erreurs.clear()
    banc.jobs.clear()
    _selectionner_md(vue, a)
    next(x for x in vue._panneau.boutons_echec if x.text() == "Réessayer").click()
    banc.finir()
    ident = identite_reunion(a)
    assert banc.jobs == [("whisper", ident), ("cr", ident)]


def test_audio_disparu_pendant_l_attente_montre_un_echec(vue, banc, tmp_path, mode_distant):  # noqa: F811
    a, b = _reunions(tmp_path, 2)
    vue.recharger()
    banc.barriere.clear()
    banc.file.transcrire([a, b], mistral=True)
    for piste in b.parent.glob("*.wav"):
        piste.unlink()
    for piste in b.parent.glob("*.opus"):
        piste.unlink()
    banc.finir()
    assert _etat(vue, b) is HistoryState.ECHEC
    assert "n'est plus là" in vue._echec(b).erreur.message


# ── Icône de la barre ───────────────────────────────────────────────────────────

class _Orch(QObject):
    etat_visuel_change = Signal(object)


def _icone(banc):  # noqa: F811
    arbitre = ArbitreEtatVisuel(delai_flash_ms=0)
    arbitre.suivre_orchestrateur(_Orch(arbitre))
    arbitre.suivre_file(banc.file)
    arbitre.suivre_gestionnaire(banc.local, "jobs_locaux")
    arbitre.suivre_gestionnaire(banc.mistral, "cr_mistral")
    emis = []
    arbitre.etat_change.connect(emis.append)
    return arbitre, emis


def test_icone_orange_du_premier_au_dernier_sans_vert_entre_deux(banc, tmp_path, qtbot,  # noqa: F811
                                                                 mode_local):
    arbitre, emis = _icone(banc)
    mds = _reunions(tmp_path, 3)
    banc.file.generer_cr(mds)                        # 3 × (Whisper puis CR) : 6 threads
    banc.finir()
    qtbot.waitUntil(lambda: emis[-1] is EtatVisuel.RESULTAT_A_VOIR)
    assert emis == [EtatVisuel.TRANSCRIPTION, EtatVisuel.TERMINE, EtatVisuel.RESULTAT_A_VOIR]
    assert arbitre.reunions_a_voir() == {identite_reunion(m) for m in mds}


def test_icone_rouge_en_pause_puis_orange_a_la_reprise(banc, tmp_path, mode_distant):  # noqa: F811
    arbitre, emis = _icone(banc)
    a, b = _reunions(tmp_path, 2)
    banc.erreurs[identite_reunion(a)] = ErreurAuthMistral("401")
    banc.file.generer_cr([a, b])
    banc.finir()
    assert emis == [EtatVisuel.TRANSCRIPTION, EtatVisuel.ERREUR]
    assert arbitre.reunions_en_echec() == frozenset()      # elle attend, elle n'a pas échoué
    banc.erreurs.clear()
    banc.file.reprendre()
    banc.finir()
    assert emis[2:4] == [EtatVisuel.TRANSCRIPTION, EtatVisuel.TERMINE]


# ── Sortie ──────────────────────────────────────────────────────────────────────

class _Fenetre:
    def show(self):
        pass

    raise_ = activateWindow = show


def test_quitter_avec_une_file_cite_ce_qui_sera_abandonne(vue, banc, tmp_path,  # noqa: F811
                                                          questions, mode_distant):
    mds = _reunions(tmp_path, 4)
    vue.recharger()
    banc.barriere.clear()
    machine = MachineEtats()
    assert confirmer_sortie(machine, _Fenetre(), banc.file, vue.titre_dans_la_file)
    assert questions == []                           # rien en cours : pas de question
    banc.file.transcrire(mds, mistral=True)
    confirmer_sortie(machine, _Fenetre(), banc.file, vue.titre_dans_la_file)
    q = questions.pop()
    assert q["titre"] == "4 traitements ne sont pas terminés"
    assert "est en cours et 3 réunions attendent" in q["description"]
    assert (q["label_action"], q["label_annuler"]) == ("Quitter quand même", "Continuer")

    # Enregistrement en plus : UNE question, qui dit les deux.
    machine.toggle_reunion()
    assert confirmer_sortie(machine, _Fenetre(), banc.file, vue.titre_dans_la_file)
    assert len(questions) == 1 and not machine.est_actif
    assert "arrête l’enregistrement et abandonne 4 traitements" in questions[0]["description"]


def test_quitter_avec_une_file_en_pause_demande_aussi(vue, banc, tmp_path, questions,  # noqa: F811
                                                      mode_distant):
    a, b = _reunions(tmp_path, 2)
    banc.erreurs[identite_reunion(a)] = ErreurAuthMistral("401")
    banc.file.generer_cr([a, b])
    banc.finir()
    assert not banc.file.avance()                    # n'empêche pas une mise à jour…
    confirmer_sortie(MachineEtats(), _Fenetre(), banc.file, vue.titre_dans_la_file)
    assert "en pause et 2 réunions attendent" in questions[0]["description"]   # … mais prévient


# ── Sélection multiple (#18) ────────────────────────────────────────────────────

def _selectionner(vue, *mds):
    from PySide6.QtCore import QItemSelectionModel as Q
    vue._liste.clearSelection()
    for md in mds:
        i = vue._proxy.mapFromSource(vue._modele.index(vue._modele.ligne_pour_chemin(md), 0))
        vue._liste.selectionModel().select(i, Q.SelectionFlag.Select | Q.SelectionFlag.Rows)


@pytest.fixture
def melange(vue, tmp_path):
    """Deux réunions en audio seul, une transcrite, une avec son CR."""
    a, b = _reunions(tmp_path, 2)
    c = _reunion_avec_audio(tmp_path, nom="2026-01-03_10-00-00")
    d = _reunion_avec_audio(tmp_path, nom="2026-01-04_10-00-00")
    chemin_cr_mistral(d).write_text("# CR", encoding="utf-8")
    vue.recharger()
    return a, b, c, d


def _ajoutees(banc):  # noqa: F811
    courant = banc.file.en_cours()
    return [e.identite for e in ([courant] if courant else []) + banc.file.en_attente()]


def test_generer_n_cr_ajoute_exactement_ce_que_dit_le_bouton(vue, banc, melange,  # noqa: F811
                                                             questions, mode_distant):
    a, b, c, d = melange
    banc.barriere.clear()
    _selectionner(vue, d, c, b, a)                   # du plus récent au plus ancien
    p = vue._panneau_selection
    assert p.bouton_generer.bouton.text() == "Générer 3 CR"
    assert p.bouton_transcrire.bouton.text() == "Transcrire 2 réunions"
    p.bouton_generer.bouton.click()
    assert _ajoutees(banc) == [identite_reunion(m) for m in (a, b, c)]
    assert questions == []
    assert vue._chemins_selectionnes() == [] and vue._bandeau_file.est_deplie()
    banc.finir()


def test_transcrire_n_reunions_et_bouton_sans_cible_masque(vue, banc, melange,  # noqa: F811
                                                           mode_distant):
    a, b, c, d = melange
    _selectionner(vue, c, d)
    p = vue._panneau_selection
    assert p.bouton_transcrire.isHidden() and p.bouton_generer.bouton.text() == "Générer 1 CR"
    _selectionner(vue, a, b)
    p.bouton_transcrire.bouton.click()
    banc.finir()
    assert banc.jobs == [("voxtral", identite_reunion(a)), ("voxtral", identite_reunion(b))]


def test_refaire_une_seule_confirmation_groupee_et_case_oubliee(vue, banc, melange,  # noqa: F811
                                                                questions, mode_distant):
    a, b, c, d = melange
    banc.config.set("mistral_confidentialite_acceptee", False)
    banc.barriere.clear()
    _selectionner(vue, a, b, c, d)
    p = vue._panneau_selection
    p.refaire.setChecked(True)
    assert p.bouton_generer.bouton.text() == "Générer 4 CR"
    p.bouton_generer.bouton.click()
    assert [q["titre"] for q in questions] == ["Remplacer 1 compte-rendu ?",
                                               "Envoyer 4 réunions à Mistral ?"]
    assert "Les 3 autres réunions n’en ont pas encore." in questions[0]["description"]
    assert "L’audio de 2 réunions" in questions[1]["description"]
    assert "la transcription des 2 autres partent" in questions[1]["description"]
    assert len(_ajoutees(banc)) == 4
    assert not p.refaire.isChecked()
    banc.finir()


def test_un_refus_n_ajoute_rien(vue, banc, melange, monkeypatch, mode_distant):  # noqa: F811
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *_a, **_k: False)
    _selectionner(vue, *melange)
    vue._panneau_selection.refaire.setChecked(True)
    vue._panneau_selection.bouton_transcrire.bouton.click()
    assert banc.file.vide() and len(vue._chemins_selectionnes()) == 4


def test_modele_ponctuel_du_lot(vue, banc, melange, mode_distant):  # noqa: F811
    banc.config.set("prompts", [{"titre": "A", "contenu": "a"}, {"titre": "B", "contenu": "b"}])
    a, b, *_ = melange
    _selectionner(vue, a, b)
    vue.menu_modeles_lot().actions()[1].trigger()
    banc.finir()
    assert banc.prompts == ["b", "b"]


def test_lot_en_local_whisper_puis_texte_chez_mistral(vue, banc, melange, questions,  # noqa: F811
                                                      mode_local):
    banc.config.set("mistral_confidentialite_acceptee", False)
    a, b, *_ = melange
    _selectionner(vue, a, b)
    vue._panneau_selection.bouton_generer.bouton.click()
    assert questions[0]["description"].startswith("La transcription des 2 réunions part")
    banc.finir()
    assert [j for j, _ in banc.jobs] == ["whisper", "cr", "whisper", "cr"]


def test_la_liste_de_la_selection_garde_sa_hauteur(vue, banc, melange, mode_distant):  # noqa: F811
    """Redessinée alors qu'elle est déjà à l'écran (3ᵉ ⌘-clic, fin d'un traitement)."""
    _selectionner(vue, *melange[:2])
    deux = vue._panneau_selection._defil.height()
    _selectionner(vue, *melange)
    assert vue._panneau_selection._defil.height() > deux > 60
