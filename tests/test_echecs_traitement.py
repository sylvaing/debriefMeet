"""Erreurs de traitement dans le panneau + état Échec + dialogues revus (docs/54 §4.8,
§4.9 — chantier 3).

Tests d'EFFET : on fait échouer un job comme le ferait le gestionnaire (cause classée
posée, puis signal à chaîne), on regarde le bandeau RENDU (visible, ton, libellés), on
CLIQUE ses boutons et on constate ce qui s'est réellement passé (job relancé, texte au
presse-papiers, URL ouverte, assistant ouvert à la bonne étape, réunion supprimée).
"""
from __future__ import annotations

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QPushButton

from debrief_meet.core.erreurs_traitement import (
    Categorie,
    ErreurAucunAudio,
    ErreurTraitement,
    classer,
    depuis_message,
)
from debrief_meet.core.fichiers import chemin_cr_mistral, identite_reunion
from debrief_meet.core.mistral.client import (
    ErreurAuthMistral,
    ErreurMistral,
    ErreurModeleIndisponibleMistral,
    ErreurPaiementMistral,
    ErreurQuotaMistral,
    ErreurReseauMistral,
    ErreurServeurMistral,
)
from debrief_meet.core.mistral.pipeline import ErreurAucunAudioMistral
from debrief_meet.core.modes import MachineEtats
from debrief_meet.ui import actions_reunion as A
from debrief_meet.ui import reunion_view as rv_module
from debrief_meet.ui.liste_reunions import FILTRE_SANS_CR, passe_filtre
from debrief_meet.ui.reunion_view import ReunionView
from debrief_meet.ui.sortie import confirmer_sortie
from debrief_meet.ui.status_pill import HistoryState, badge_pour_etat
from tests.fakes.adapters import PressePapiersFake
from tests.test_reunion_view import (
    FauxGestionnaire,
    FauxGestionnaireCRMistral,
    _config,
    _reunion_avec_audio,
    _reunion_en_attente,
    _selectionner_md,
)

_ZWSP = "​"


@pytest.fixture
def machine(qapp):
    return MachineEtats()


def _vue(tmp_path, machine, cfg=None, **kw):
    cfg = cfg or _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    pp = PressePapiersFake()
    g = kw.pop("gestionnaire", None) or FauxGestionnaire()
    gcr = kw.pop("gestionnaire_cr_mistral", None) or FauxGestionnaireCRMistral()
    vue = ReunionView(cfg, machine, presse_papiers=pp, gestionnaire=g,
                      gestionnaire_cr_mistral=gcr, **kw)
    return vue, g, gcr, pp


def _echouer(gestionnaire, signal, md, exc: BaseException) -> None:
    """Comme le vrai gestionnaire : cause classée posée AVANT le signal à chaîne."""
    gestionnaire.erreur = classer(exc)
    gestionnaire._job = None
    signal.emit(md, str(exc))
    gestionnaire.libre.emit()


def _boutons_echec(vue) -> list[QPushButton]:
    return [b for b in vue._panneau.boutons_echec if not b.isHidden()]


def _bouton(vue, libelle: str) -> QPushButton:
    for b in _boutons_echec(vue):
        if b.text() == libelle:
            return b
    raise AssertionError(f"bouton « {libelle} » absent : {[b.text() for b in _boutons_echec(vue)]}")


def _texte_bandeau(vue) -> str:
    return vue._panneau.bandeau.texte.text().replace(_ZWSP, "")


# ══ Classement par TYPE d'exception (core) ═══════════════════════════════════════

@pytest.mark.parametrize("exc, categorie", [
    (ErreurQuotaMistral("Quota dépassé (429) sur v1/audio/transcriptions : "
                        "backend_out_of_capacity (code 3505)"), Categorie.QUOTA),
    (ErreurPaiementMistral("Paiement requis (402)"), Categorie.PAIEMENT),
    (ErreurAuthMistral("Authentification refusée (401)"), Categorie.CLE),
    (ErreurAucunAudioMistral("aucune piste exploitable"), Categorie.AUCUN_AUDIO),
    (ErreurAucunAudio("rien"), Categorie.AUCUN_AUDIO),
    # Plafond nul : surtout pas un quota, « réessayez dans quelques minutes » serait faux.
    (ErreurModeleIndisponibleMistral("plafond 0"), Categorie.MODELE),
    (ErreurReseauMistral("délai dépassé"), Categorie.RESEAU),
    (ErreurServeurMistral("Erreur serveur (500)"), Categorie.SERVEUR),
    (TypeError("unsupported operand"), Categorie.AUTRE),
])
def test_classement_par_type(exc, categorie):
    erreur = classer(exc)
    assert erreur.categorie is categorie
    assert erreur.message == str(exc)
    assert type(exc).__name__ in erreur.detail and str(exc) in erreur.detail


def test_aucun_audio_mistral_reste_une_erreur_mistral():
    """Les appelants qui rattrapent `ErreurMistral` n'ont rien à changer."""
    assert issubclass(ErreurAucunAudioMistral, ErreurMistral)
    assert issubclass(ErreurAucunAudio, RuntimeError)


def test_depuis_message_est_generique():
    assert depuis_message("boum").categorie is Categorie.AUTRE


def test_pipeline_pistes_silencieuses_leve_aucun_audio(tmp_path, monkeypatch):
    """Toutes pistes silencieuses → le type que le bandeau sait expliquer."""
    from debrief_meet.core.config import Config
    from debrief_meet.core.mistral import pipeline

    md = _reunion_en_attente(tmp_path)

    class _Analyse:
        silencieuse = True
        duree_s = 60.0
        plan = None

    monkeypatch.setattr(pipeline, "analyser_piste", lambda _p: _Analyse())
    cfg = Config(chemin=tmp_path / "c.json")
    with pytest.raises(ErreurAucunAudioMistral):
        pipeline._transcrire_via_voxtral(md, client=None, config=cfg, context_bias=[])


# ══ Transport par les vrais gestionnaires ════════════════════════════════════════

def test_gestionnaire_cr_transporte_la_categorie(config_tmp, tmp_path, qapp, qtbot, monkeypatch):
    from debrief_meet.core.mistral import pipeline
    from debrief_meet.ui.generateur_cr_mistral import GestionnaireCRMistral

    config_tmp.set("mistral_cle_api", "x")

    def _refus(chemin, config, prompt=None):
        raise ErreurPaiementMistral("Paiement requis (402) sur v1/chat/completions")

    monkeypatch.setattr(pipeline, "generer_cr_reunion", _refus)
    g = GestionnaireCRMistral(config_tmp)
    vus = []
    # Lue DANS le handler, comme la vue : elle doit déjà être posée.
    g.echoue.connect(lambda md, msg: vus.append((msg, g.derniere_erreur())))
    assert g.lancer(tmp_path / "reunion.md") is True
    qtbot.waitUntil(lambda: g.job_en_cours() is None, timeout=5000)
    msg, erreur = vus[0]
    assert isinstance(msg, str) and "402" in msg          # le signal garde sa chaîne
    assert erreur.categorie is Categorie.PAIEMENT


def test_gestionnaire_diarization_transporte_la_categorie(config_tmp, tmp_path, qapp, qtbot,
                                                         monkeypatch):
    from debrief_meet.core import transcription_differee
    from debrief_meet.ui.gestionnaire_diarization import GestionnaireDiarization

    def _boum(md, moteur, langue=None):
        raise RuntimeError("Transcription différée : aucune piste exploitable")

    monkeypatch.setattr(transcription_differee, "transcrire_reunion", _boum)
    g = GestionnaireDiarization(object(), config_tmp)
    vus = []
    g.echoue.connect(lambda md, msg: vus.append((msg, g.derniere_erreur())))
    assert g.lancer_transcription(tmp_path / "reunion.md") is True
    qtbot.waitUntil(lambda: g.job_en_cours() is None, timeout=5000)
    msg, erreur = vus[0]
    assert "aucune piste" in msg
    assert erreur.categorie is Categorie.AUTRE and "RuntimeError" in erreur.detail


def test_paires_fin_inchangees_pour_les_vrais_gestionnaires():
    """Les signaux de fin gardent leur forme (md, str) : `PAIRES_FIN` reste valable."""
    from debrief_meet.ui.arbitre_etat_visuel import PAIRES_FIN
    from debrief_meet.ui.generateur_cr_mistral import GestionnaireCRMistral
    from debrief_meet.ui.gestionnaire_diarization import GestionnaireDiarization

    noms = {n for paire in PAIRES_FIN for n in paire}
    for classe in (GestionnaireCRMistral, GestionnaireDiarization):
        for nom in noms:
            if hasattr(classe, nom):
                assert isinstance(getattr(classe, nom), Signal)


# ══ Les 4 causes + le générique, dans le panneau ═════════════════════════════════

def test_quota_bandeau_ambre_reessayer_relance_le_meme_prompt(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "CR simple", "contenu": "Simple."},
                        {"titre": "CR full .md", "contenu": "Full."}])
    vue, _, gcr, _ = _vue(tmp_path, machine, cfg)
    monkeypatch.setattr(rv_module.dialogues, "avertir",
                        lambda *a, **k: pytest.fail("pas de dialogue bloquant"))
    _selectionner_md(vue, md)
    vue._generer_cr_mistral(md, prompt="Full.")            # prompt PONCTUEL
    _echouer(gcr, gcr.echoue, md, ErreurQuotaMistral("Quota dépassé (429) : rate_limited"))

    p = vue._panneau
    assert not p.bandeau.isHidden() and p.bandeau.ton() == A.TON_AMBRE
    assert p.bandeau.titre.text() == "Mistral est saturé pour le moment"
    assert "réessayez dans quelques minutes" in _texte_bandeau(vue)
    assert [b.text() for b in _boutons_echec(vue)] == ["Réessayer", "Copier le détail"]
    assert p.principale.isHidden()                         # Réessayer EST l'action principale
    assert vue._modele.etat_affiche(vue._ligne(md)) is HistoryState.ECHEC

    _bouton(vue, "Réessayer").click()
    assert gcr.lances == [md, md] and gcr.prompts == ["Full.", "Full."]


def test_quota_copier_le_detail_met_le_message_complet(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue, _, gcr, pp = _vue(tmp_path, machine)
    _selectionner_md(vue, md)
    motif = "backend_out_of_capacity (code 3505) [limit-req-minute=60]"
    _echouer(gcr, gcr.transcription_echouee, md,
             ErreurQuotaMistral(f"Quota dépassé (429) sur v1/audio/transcriptions : {motif}"))
    # Transcription : le repli découpage a bien été tenté, la maquette le dit.
    assert _texte_bandeau(vue).startswith("Le découpage automatique a aussi échoué.")

    _bouton(vue, "Copier le détail").click()

    assert "429" in pp.dernier and motif in pp.dernier
    assert "ErreurQuotaMistral" in pp.dernier and "Transcription Mistral" in pp.dernier
    assert identite_reunion(md) in pp.dernier
    assert "Détail copié" in vue._panneau.toast.text()


def test_paiement_bandeau_rouge_ouvre_la_console(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue, _, gcr, _ = _vue(tmp_path, machine)
    ouvertes = []
    monkeypatch.setattr(rv_module.QDesktopServices, "openUrl",
                        lambda url: ouvertes.append(url.toString()))
    _selectionner_md(vue, md)
    _echouer(gcr, gcr.echoue, md, ErreurPaiementMistral("Paiement requis (402)"))

    assert vue._panneau.bandeau.ton() == A.TON_ROUGE
    assert vue._panneau.bandeau.titre.text() == "Votre compte Mistral demande un paiement"
    assert [b.text() for b in _boutons_echec(vue)] == ["Ouvrir la console Mistral ↗", "Réessayer"]

    _bouton(vue, "Ouvrir la console Mistral ↗").click()
    assert ouvertes == [rv_module.URL_CONSOLE_MISTRAL]
    _bouton(vue, "Réessayer").click()
    assert gcr.lances == [md]


def test_cle_refusee_corriger_la_cle_ouvre_l_assistant_a_l_etape_3(qapp, machine, tmp_path,
                                                                   monkeypatch):
    from debrief_meet.ui.assistant_mistral import ETAPE_CLE

    md = _reunion_avec_audio(tmp_path)
    vue, _, gcr, _ = _vue(tmp_path, machine)
    etapes = []

    class FauxAssistant:
        def __init__(self, config, parent=None, etape=0):
            etapes.append(etape)

        def exec(self):
            return 1                                     # connexion réussie

    monkeypatch.setattr("debrief_meet.ui.assistant_mistral.AssistantMistral", FauxAssistant)
    _selectionner_md(vue, md)
    _echouer(gcr, gcr.echoue, md, ErreurAuthMistral("Authentification refusée (401)"))
    assert vue._panneau.bandeau.titre.text() == "La clé Mistral a été refusée"
    assert [b.text() for b in _boutons_echec(vue)] == ["Corriger la clé"]

    _bouton(vue, "Corriger la clé").click()

    assert etapes == [ETAPE_CLE] == [2]
    # Clé corrigée = cause résolue : l'action normale revient.
    assert vue._panneau.bandeau.isHidden()
    assert vue._panneau.detail().barre.principale.cle == A.GENERER_CR


def test_assistant_mistral_s_ouvre_vraiment_a_l_etape_de_la_cle(qapp, tmp_path):
    from debrief_meet.ui.assistant_mistral import ETAPE_CLE, AssistantMistral
    from debrief_meet.core.config import Config

    dlg = AssistantMistral(Config(chemin=tmp_path / "c.json"), None, etape=ETAPE_CLE)
    assert dlg._stack.currentIndex() == ETAPE_CLE
    assert dlg._btn_suiv.text() == "Vérifier et enregistrer"


def test_aucun_audio_bandeau_gris_verifier_le_micro_et_supprimer(qapp, machine, tmp_path,
                                                                 monkeypatch):
    md = _reunion_en_attente(tmp_path)
    vue, _, gcr, _ = _vue(tmp_path, machine)
    prefs = []
    vue.preferences_demandees.connect(lambda: prefs.append(True))
    _selectionner_md(vue, md)
    _echouer(gcr, gcr.transcription_echouee, md, ErreurAucunAudioMistral("silence"))

    assert vue._panneau.bandeau.ton() == A.TON_GRIS
    assert vue._panneau.bandeau.titre.text() == "Aucun son exploitable dans cette réunion"
    assert [b.text() for b in _boutons_echec(vue)] == ["Vérifier le micro", "Supprimer la réunion"]

    _bouton(vue, "Vérifier le micro").click()
    assert prefs == [True]

    titres = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *a, **k: titres.append(k["titre"]) or True)
    _bouton(vue, "Supprimer la réunion").click()
    assert titres and titres[0].startswith("Supprimer « ")
    assert not md.parent.exists()


def test_generique_rouge_message_brut_et_reessayer_relance_la_transcription_locale(
        qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path)
    vue, g, _, _ = _vue(tmp_path, machine)
    _selectionner_md(vue, md)
    vue._panneau.principale.bouton.click()
    _echouer(g, g.echoue, md, RuntimeError("Transcription différée : aucune piste exploitable"))

    assert vue._panneau.bandeau.ton() == A.TON_ROUGE
    assert vue._panneau.bandeau.titre.text() == "La transcription a échoué"
    assert "aucune piste exploitable" in _texte_bandeau(vue)
    assert [b.text() for b in _boutons_echec(vue)] == ["Réessayer", "Copier le détail"]

    _bouton(vue, "Réessayer").click()
    assert g.lances_transcription == [md, md]


def test_generique_locuteurs_reessayer_relance_la_diarization(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue, g, _, _ = _vue(tmp_path, machine)
    _selectionner_md(vue, md)
    vue._generer(md)
    _echouer(g, g.echoue, md, RuntimeError("pyannote : boum"))

    assert vue._panneau.bandeau.titre.text() == "L'identification des locuteurs a échoué"
    _bouton(vue, "Réessayer").click()
    assert g.lances == [md, md]


def test_reessayer_pendant_un_autre_job_met_en_fin_de_file(qapp, machine, tmp_path):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_10-00-00")
    vue, _, gcr, _ = _vue(tmp_path, machine)
    _echouer(gcr, gcr.echoue, a, ErreurQuotaMistral("429"))
    gcr._job, gcr._tache = b, "cr"
    vue.recharger()
    _selectionner_md(vue, a)
    assert vue._panneau.note_file.text() == "Passera en 1ʳᵉ position dans la file"
    _bouton(vue, "Réessayer").click()
    assert vue.file.rang(a) == 1 and gcr.lances == []
    # En attente : l'échec n'est plus affiché, mais il revient si on la retire.
    assert vue._modele.etat_affiche(vue._ligne(a)) is HistoryState.EN_ATTENTE
    vue._panneau.retirer.click()
    assert vue._modele.etat_affiche(vue._ligne(a)) is HistoryState.ECHEC


# ══ Persistance, effacement, liste ═══════════════════════════════════════════════

def test_l_echec_persiste_au_changement_de_selection(qapp, machine, tmp_path):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_10-00-00")
    vue, _, gcr, _ = _vue(tmp_path, machine)
    _selectionner_md(vue, a)
    _echouer(gcr, gcr.echoue, a, ErreurQuotaMistral("429"))
    assert not vue._panneau.bandeau.isHidden()

    _selectionner_md(vue, b)
    assert vue._panneau.bandeau.isHidden()                  # l'autre réunion n'a rien
    vue.recharger()                                          # watcher, association…
    _selectionner_md(vue, a)
    assert not vue._panneau.bandeau.isHidden()
    assert vue._panneau.bandeau.titre.text() == "Mistral est saturé pour le moment"


def test_l_echec_survit_au_renommage(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue, _, gcr, _ = _vue(tmp_path, machine)
    _selectionner_md(vue, md)
    _echouer(gcr, gcr.echoue, md, ErreurQuotaMistral("429"))
    vue._sur_renommage("Démo portail — prospect")
    nouveau = vue._panneau.detail().chemin
    assert nouveau != md
    assert not vue._panneau.bandeau.isHidden()


def test_un_succes_efface_l_echec(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue, _, gcr, _ = _vue(tmp_path, machine)
    _selectionner_md(vue, md)
    _echouer(gcr, gcr.echoue, md, ErreurQuotaMistral("429"))
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")

    gcr.termine.emit(md, chemin_cr_mistral(md))

    assert vue._panneau.bandeau.isHidden()
    assert vue._panneau.detail().etat is HistoryState.CR_DISPONIBLE


def test_un_nouveau_lancement_efface_l_echec(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue, _, gcr, _ = _vue(tmp_path, machine)
    _selectionner_md(vue, md)
    _echouer(gcr, gcr.echoue, md, ErreurQuotaMistral("429"))
    gcr._job, gcr._tache = md, "cr"

    gcr.demarre.emit(md)

    assert vue._panneau.bandeau.isHidden()
    assert vue._panneau.detail().etat is HistoryState.CR_EN_COURS   # jamais « Échec » en cours


def test_ligne_echec_pastille_rouge_et_filtre_sans_cr(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")      # CR déjà là
    vue, _, gcr, _ = _vue(tmp_path, machine)
    ligne = vue._ligne(md)
    assert not passe_filtre(ligne, FILTRE_SANS_CR)
    _echouer(gcr, gcr.echoue, md, ErreurQuotaMistral("429"))         # régénération ratée

    ligne = vue._ligne(md)
    assert vue._modele.etat_affiche(ligne) is HistoryState.ECHEC
    badge = badge_pour_etat(HistoryState.ECHEC)
    assert (badge.label, badge.fg, badge.bg) == ("Échec", "#B42318", "#FEF3F2")
    assert passe_filtre(ligne, FILTRE_SANS_CR)
    assert vue._volet.filtres.puces[FILTRE_SANS_CR].text().endswith("1")


def test_echec_avec_cr_garde_copier_le_cr_en_principal(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")
    vue, _, gcr, _ = _vue(tmp_path, machine)
    _selectionner_md(vue, md)
    _echouer(gcr, gcr.echoue, md, ErreurQuotaMistral("429"))

    barre = vue._panneau.detail().barre
    assert barre.principale.cle == A.COPIER_CR_RICHE
    assert [b.style for b in barre.echec] == ["sec", "sec"]
    lay = vue._panneau._barre
    assert lay.indexOf(vue._panneau._zone_echec) == lay.indexOf(vue._panneau.principale) + 1


# ══ Fins de job : plus de dialogue ═══════════════════════════════════════════════

def test_fin_sur_une_autre_reunion_toast_discret(qapp, machine, tmp_path, monkeypatch):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_10-00-00")
    vue, _, gcr, _ = _vue(tmp_path, machine)
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *a_, **k: pytest.fail("aucun dialogue de succès"))
    _selectionner_md(vue, b)
    chemin_cr_mistral(a).write_text("# CR", encoding="utf-8")
    gcr.termine.emit(a, chemin_cr_mistral(a))
    assert not vue._panneau.toast.isHidden()
    assert "CR prêt" in vue._panneau.toast.text()


# ══ Dialogues (§4.9) ═════════════════════════════════════════════════════════════

def _capturer_confirmer(monkeypatch, reponse=True):
    appels = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: appels.append(k) or reponse)
    return appels


def test_dialogue_supprimer_une_reunion(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue, *_ = _vue(tmp_path, machine)
    appels = _capturer_confirmer(monkeypatch)
    vue._tout_supprimer(md)
    titre = vue_titre = appels[0]["titre"]
    assert titre.startswith("Supprimer « ") and titre.endswith(" » ?")
    assert vue_titre != "Supprimer 1 réunion ?"
    assert appels[0]["label_action"] == "Supprimer"
    assert "définitivement" in appels[0]["description"]
    assert not md.parent.exists()


def test_dialogue_supprimer_plusieurs_reunions(qapp, machine, tmp_path, monkeypatch):
    from tests.test_reunion_view import _selectionner
    _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    _reunion_avec_audio(tmp_path, nom="2026-01-02_10-00-00")
    vue, *_ = _vue(tmp_path, machine)
    _selectionner(vue, 0, 1)
    appels = _capturer_confirmer(monkeypatch, reponse=False)
    vue._tout_supprimer(None)
    assert appels[0]["titre"] == "Supprimer 2 réunions ?"
    assert appels[0]["label_action"] == "Supprimer les 2"
    assert "C’est définitif." in appels[0]["description"]
    assert vue._modele.rowCount() == 2                       # refusé : rien n'a bougé


def test_dialogue_remplacer_le_cr_cite_le_prompt(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "CR simple", "contenu": "Simple."},
                        {"titre": "CR full .md", "contenu": "Full."}])
    vue, _, gcr, _ = _vue(tmp_path, machine, cfg)
    appels = _capturer_confirmer(monkeypatch)
    vue._generer_cr_mistral(md, prompt="Full.")
    assert appels[0]["titre"] == "Remplacer le compte-rendu ?"
    assert "« CR full .md »" in appels[0]["description"]
    assert appels[0]["label_action"] == "Remplacer"
    assert gcr.prompts == ["Full."]


def test_dialogue_remplacer_la_transcription(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue, _, gcr, _ = _vue(tmp_path, machine)
    appels = _capturer_confirmer(monkeypatch)
    vue._transcrire_mistral(md)
    assert appels[0]["titre"] == "Remplacer la transcription ?"
    assert appels[0]["label_action"] == "Retranscrire"
    assert "compte-rendu existant n’est pas modifié" in appels[0]["description"]
    assert gcr.transcriptions == [md]


def test_dialogue_premier_envoi_a_mistral_une_seule_fois(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_en_attente(tmp_path)
    cfg = _config(tmp_path)
    gcr = FauxGestionnaireCRMistral()
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=gcr)
    appels = _capturer_confirmer(monkeypatch)
    vue._transcrire_mistral(md)
    k = appels[0]
    assert k["titre"] == "Envoyer cette réunion à Mistral ?"
    assert k["label_action"] == "Envoyer"
    assert k["note"] == "Cette question n’est posée qu’une fois."
    assert "2 pistes" in k["description"] and "hébergée en Europe" in k["description"]
    assert gcr.transcriptions == [md]
    # Deuxième envoi : plus de question (clé existante `mistral_confidentialite_acceptee`).
    gcr._job = None
    gcr.transcription_terminee.emit(md, md)
    gcr.libre.emit()
    vue._transcrire_mistral(md)
    assert len(appels) == 1 and gcr.transcriptions == [md, md]


def test_dialogue_premier_envoi_cr_sur_transcription_dit_que_le_texte_part(
        qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)               # a une transcription
    cfg = _config(tmp_path)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    appels = _capturer_confirmer(monkeypatch)
    vue._generer_cr_mistral(md)
    assert appels[0]["description"].startswith("La transcription part vers l’API Mistral")


def test_construire_confirmation_note_et_libelle_annuler(qapp):
    from debrief_meet.ui.dialogues import construire_confirmation
    from PySide6.QtWidgets import QLabel

    dlg = construire_confirmation(None, titre="T", description="D", label_action="Arrêter et quitter",
                                  label_annuler="Continuer", note="Libère environ 40 Mo.")
    assert dlg.bouton_annuler().text() == "Continuer"
    assert dlg.bouton_action().text() == "Arrêter et quitter"
    notes = [lab for lab in dlg.findChildren(QLabel) if lab.objectName() == "noteDialogue"]
    assert [n.text() for n in notes] == ["Libère environ 40 Mo."]


# ══ Quitter pendant un enregistrement (tray) ═════════════════════════════════════

class _FenetreFactice(QObject):
    def __init__(self):
        super().__init__()
        self.montree = 0
        self.machine = None

    def confirmer_sortie(self):
        return confirmer_sortie(self.machine, self)

    def show(self):
        self.montree += 1

    def raise_(self):
        pass

    def activateWindow(self):
        pass


def _tray(tmp_path, machine, monkeypatch):
    from debrief_meet.core.config import Config
    from debrief_meet.ui import tray as mod

    quits = []
    monkeypatch.setattr(mod.QApplication, "quit", lambda *a: quits.append(True))
    fenetre = _FenetreFactice()
    fenetre.machine = machine
    tray = mod.IconeTray(machine, Config(chemin=tmp_path / "c.json"), fenetre_principale=fenetre)
    return tray, quits, mod, fenetre


def test_quitter_au_repos_quitte_sans_question(qapp, tmp_path, monkeypatch):
    machine = MachineEtats()
    tray, quits, mod, _ = _tray(tmp_path, machine, monkeypatch)
    monkeypatch.setattr(mod.dialogues, "confirmer", lambda *a, **k: pytest.fail("pas de question"))
    tray.quitter()
    assert quits == [True]


def test_quitter_pendant_un_enregistrement_continuer_ne_quitte_pas(qapp, tmp_path, monkeypatch):
    machine = MachineEtats()
    machine.toggle_reunion()
    tray, quits, mod, fenetre = _tray(tmp_path, machine, monkeypatch)
    appels = []
    monkeypatch.setattr(mod.dialogues, "confirmer", lambda *a, **k: appels.append(k) or False)
    tray.quitter()
    assert appels[0]["titre"] == "Une réunion est en cours d’enregistrement"
    assert appels[0]["label_action"] == "Arrêter et quitter"
    assert appels[0]["label_annuler"] == "Continuer"
    assert fenetre.montree == 1                      # la fenêtre porte l'overlay
    assert quits == [] and machine.est_actif


def test_quitter_pendant_un_enregistrement_arreter_et_quitter(qapp, tmp_path, monkeypatch):
    machine = MachineEtats()
    machine.toggle_reunion()
    tray, quits, mod, _ = _tray(tmp_path, machine, monkeypatch)
    monkeypatch.setattr(mod.dialogues, "confirmer", lambda *a, **k: True)
    tray.quitter()
    assert not machine.est_actif                     # arrêt NORMAL de la réunion d'abord
    assert quits == [True]


def test_quitter_du_menu_passe_par_la_question(qapp, tmp_path, monkeypatch):
    machine = MachineEtats()
    machine.toggle_reunion()
    tray, quits, mod, _ = _tray(tmp_path, machine, monkeypatch)
    monkeypatch.setattr(mod.dialogues, "confirmer", lambda *a, **k: False)
    action = next(a for a in tray._menu.actions() if a.text() == "Quitter")
    action.trigger()
    assert quits == [] and machine.est_actif


def test_echec_traitement_str_reste_le_message():
    assert str(ErreurTraitement(Categorie.QUOTA, "429", "détail")) == "429"
