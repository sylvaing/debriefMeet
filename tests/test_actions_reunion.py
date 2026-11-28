"""« Quel état → quelles actions » (docs/54 §4.3), testé contre les tableaux de la
spec sur la fonction pure `barre_actions` — aucun widget."""
from __future__ import annotations

import pytest

from debrief_meet.ui import actions_reunion as A
from debrief_meet.ui.status_pill import HistoryState as E

PROMPTS = (("CR simple", "Simple."), ("CR full .md", "Full."))


def _ctx(etat, **k):
    k.setdefault("prompts", PROMPTS)
    return A.ContexteActions(etat=etat, **k)


def _menu(barre):
    return [e.libelle for e in barre.menu]


# ── Action principale (tableau « Barre d'actions ») ─────────────────────────────

@pytest.mark.parametrize("local", [False, True])
def test_audio_seul_transcrire_sans_fleche(local):
    b = A.barre_actions(_ctx(E.AUDIO_SEUL, local=local, moteur_local=local))
    assert b.principale.libelle == "Transcrire"
    assert b.principale.variantes == ()
    assert b.principale.cle == (A.TRANSCRIRE if local else A.TRANSCRIRE_MISTRAL)
    assert b.copier_transcription is False
    assert b.locuteurs is None


def test_audio_seul_local_sans_moteur_retombe_sur_mistral():
    b = A.barre_actions(_ctx(E.AUDIO_SEUL, local=True, moteur_local=False))
    assert b.principale.cle == A.TRANSCRIRE_MISTRAL


def test_audio_seul_sans_cle_ouvre_l_assistant():
    b = A.barre_actions(_ctx(E.AUDIO_SEUL, mistral=False))
    assert b.principale.cle == A.ASSISTANT_MISTRAL and b.principale.actif


def test_audio_seul_sans_audio_inactif():
    b = A.barre_actions(_ctx(E.AUDIO_SEUL, audio=False))
    assert b.principale.actif is False


def test_transcrit_generer_le_cr_fleche_des_prompts():
    b = A.barre_actions(_ctx(E.TRANSCRIT, prompt_actif=1))
    p = b.principale
    assert (p.libelle, p.cle, p.actif) == ("Générer le CR", A.GENERER_CR, True)
    assert [(v.libelle, v.note) for v in p.variantes] == [("CR simple", ""), ("CR full .md", "par défaut")]
    # Le prompt actif part en None (pipeline) ; l'autre porte son contenu (ponctuel).
    assert [v.argument for v in p.variantes] == ["Simple.", None]
    assert b.copier_transcription is True


def test_transcrit_un_seul_prompt_pas_de_fleche():
    b = A.barre_actions(_ctx(E.TRANSCRIT, prompts=PROMPTS[:1]))
    assert b.principale.variantes == ()


def test_transcrit_sans_cle_assistant_et_jamais_grise():
    b = A.barre_actions(_ctx(E.TRANSCRIT, mistral=False))
    assert (b.principale.libelle, b.principale.cle, b.principale.actif) == (
        "Générer le CR", A.ASSISTANT_MISTRAL, True)
    assert b.principale.variantes == ()


def test_transcrit_sans_interco_mistral_pas_d_action_principale():
    b = A.barre_actions(_ctx(E.TRANSCRIT, mistral=None))
    assert b.principale is None
    assert "Retranscrire" not in _menu(b)


def test_cr_disponible_copier_le_cr_trois_formats():
    b = A.barre_actions(_ctx(E.CR_DISPONIBLE))
    p = b.principale
    assert (p.libelle, p.cle) == ("Copier le CR", A.COPIER_CR_RICHE)
    assert [(v.libelle, v.cle, v.note) for v in p.variantes] == [
        ("Mis en forme", A.COPIER_CR_RICHE, "Pipedrive, webmail"),
        ("Texte brut", A.COPIER_CR_TEXTE, ""),
        ("Markdown", A.COPIER_CR_MARKDOWN, "")]
    assert b.copier_transcription is True


@pytest.mark.parametrize("etat,local,libelle", [
    (E.CR_EN_COURS, False, "Génération du CR en cours…"),
    (E.TRANSCRIPTION_EN_COURS, False, "Transcription en cours…"),
    (E.TRANSCRIPTION_EN_COURS, True, "Transcription sur cet ordinateur…"),
])
def test_jobs_indicateur_sans_bouton(etat, local, libelle):
    b = A.barre_actions(_ctx(etat, local=local, a_transcription=True))
    assert b.principale is None
    assert b.en_cours == libelle
    assert _menu(b) == ["Supprimer la réunion"]


def test_copier_la_transcription_pendant_le_cr_seulement_si_elle_existe():
    assert A.barre_actions(_ctx(E.CR_EN_COURS, a_transcription=True)).copier_transcription
    assert not A.barre_actions(_ctx(E.CR_EN_COURS, a_transcription=False)).copier_transcription
    assert not A.barre_actions(_ctx(E.TRANSCRIPTION_EN_COURS, a_transcription=True)).copier_transcription


def test_un_job_actif_desactive_les_lancements():
    b = A.barre_actions(_ctx(E.TRANSCRIT, job_actif=True))
    assert b.principale.actif is False and b.principale.tooltip == A.TOOLTIP_JOB_ACTIF
    assert b.principale.variantes == ()
    assert next(e for e in b.menu if e.cle == A.TRANSCRIRE_MISTRAL).actif is False
    # Copier un CR existant n'est pas un job : toujours possible.
    assert A.barre_actions(_ctx(E.CR_DISPONIBLE, job_actif=True)).principale.actif


def test_ligne_en_cours_aucune_action():
    assert A.barre_actions(_ctx(E.EN_COURS)) == A.BarreActions()


# ── Menu ⋯ (tableau « Menu ⋯ ») ─────────────────────────────────────────────────

@pytest.mark.parametrize("etat", [E.TRANSCRIT, E.CR_DISPONIBLE])
def test_menu_transcrit_et_cr_distant(etat):
    b = A.barre_actions(_ctx(etat, raccourci_transcrire="⌘T", raccourci_supprimer="⌫"))
    assert _menu(b) == ["Retranscrire", "Supprimer l'audio (garde le texte)", "Supprimer la réunion"]
    retr, audio, supp = b.menu
    assert retr.raccourci == "⌘T" and not retr.danger
    assert audio.separateur_avant and audio.danger
    assert supp.raccourci == "⌫" and supp.danger


def test_menu_local_retranscrire_avec_mistral_et_renommer_si_nommes():
    b = A.barre_actions(_ctx(E.CR_DISPONIBLE, local=True, locuteurs=A.EtatLocuteurs.NOMMES))
    assert _menu(b) == ["Retranscrire avec Mistral", "Renommer les locuteurs",
                        "Supprimer l'audio (garde le texte)", "Supprimer la réunion"]


def test_menu_local_pas_de_renommer_tant_que_non_nommes():
    b = A.barre_actions(_ctx(E.TRANSCRIT, local=True, locuteurs=A.EtatLocuteurs.DETECTES))
    assert "Renommer les locuteurs" not in _menu(b)


@pytest.mark.parametrize("etat", [E.AUDIO_SEUL, E.CR_EN_COURS, E.TRANSCRIPTION_EN_COURS])
def test_menu_audio_seul_et_en_cours_supprimer_seulement(etat):
    assert _menu(A.barre_actions(_ctx(etat))) == ["Supprimer la réunion"]


def test_menu_supprimer_l_audio_inactif_sans_audio():
    b = A.barre_actions(_ctx(E.TRANSCRIT, audio=False))
    entree = next(e for e in b.menu if e.cle == A.SUPPRIMER_AUDIO)
    assert entree.actif is False


def test_menu_retranscrire_sans_cle_mene_a_l_assistant():
    b = A.barre_actions(_ctx(E.TRANSCRIT, mistral=False))
    assert b.menu[0].cle == A.ASSISTANT_MISTRAL


# ── Locuteurs (mode local) ─────────────────────────────────────────────────────

@pytest.mark.parametrize("etat_loc,prete,attendu", [
    (A.EtatLocuteurs.AUCUN, True, ("Identifier les locuteurs", A.IDENTIFIER_LOCUTEURS)),
    (A.EtatLocuteurs.AUCUN, False, ("Identifier les locuteurs", A.ASSISTANT_LOCUTEURS)),
    (A.EtatLocuteurs.DETECTES, True, ("Nommer les locuteurs (3)", A.NOMMER_LOCUTEURS)),
    (A.EtatLocuteurs.NOMMES, True, None),
])
def test_bouton_locuteurs_selon_l_avancement(etat_loc, prete, attendu):
    b = A.barre_actions(_ctx(E.TRANSCRIT, local=True, locuteurs=etat_loc, nb_locuteurs=3,
                             diarization_prete=prete))
    assert (None if b.locuteurs is None else (b.locuteurs.libelle, b.locuteurs.cle)) == attendu


def test_identification_en_cours_indicateur():
    b = A.barre_actions(_ctx(E.TRANSCRIT, local=True, locuteurs=A.EtatLocuteurs.EN_COURS))
    assert b.locuteurs is None and b.locuteurs_en_cours


def test_pas_de_locuteurs_en_distant_ni_sur_un_audio_seul():
    assert A.barre_actions(_ctx(E.TRANSCRIT, local=False)).locuteurs is None
    assert A.barre_actions(_ctx(E.AUDIO_SEUL, local=True, moteur_local=True)).locuteurs is None
