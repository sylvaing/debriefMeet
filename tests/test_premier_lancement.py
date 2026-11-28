"""Écran de bienvenue du premier lancement (docs/45, refait par docs/54 §4.15).

Tests d'effet : on clique (Vérifier, Commencer, le lien « sur cet ordinateur », le
guide, Retour) et on relit la config sur disque. Le test de clé passe par le vrai
`TesteurConnexionMistral` dans un vrai QThread, réseau simulé par respx."""
from __future__ import annotations

import httpx
import pytest
from PySide6.QtWidgets import QWidget

from debrief_meet.core.config import Config
from debrief_meet.ui.premier_lancement import PremierLancement

URL_MODELES = "https://api.mistral.ai/v1/models"


def _config(tmp_path) -> Config:
    return Config(chemin=tmp_path / "config.json")


def _relire(tmp_path) -> Config:
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.charger()
    return cfg


@pytest.fixture
def carte(qapp, tmp_path):
    hote = QWidget()
    hote.resize(760, 800)
    dlg = PremierLancement(_config(tmp_path), hote)
    dlg.show()
    yield dlg
    hote.deleteLater()


def _fins(dlg):
    fins = []
    dlg.finished.connect(fins.append)
    return fins


# ── Contenu ─────────────────────────────────────────────────────────────────────

def test_rappel_cite_le_raccourci_reel_de_la_config(qapp, tmp_path):
    cfg = _config(tmp_path)
    cfg.set("raccourci_reunion", "Ctrl+Shift+F9")
    dlg = PremierLancement(cfg)
    from PySide6.QtGui import QKeySequence
    attendu = QKeySequence("Ctrl+Shift+F9").toString(QKeySequence.SequenceFormat.NativeText)
    assert attendu in dlg.rappel.text()


def test_rappel_sans_raccourci_ne_cite_que_l_icone(qapp, tmp_path):
    cfg = _config(tmp_path)
    cfg.set("raccourci_reunion", "")
    dlg = PremierLancement(cfg)
    assert dlg.rappel.text().startswith("Pour démarrer une réunion : l'icône")


# ── Clé Mistral : requise, enregistrée seulement une fois vérifiée ──────────────

def test_commencer_inactif_sans_cle(carte):
    assert not carte.bouton_commencer.isEnabled()
    assert carte.bouton_commencer.toolTip()


def test_verifier_enregistre_la_cle_valide(carte, qtbot, tmp_path, respx_mock):
    respx_mock.get(URL_MODELES).mock(return_value=httpx.Response(200, json={"data": []}))
    carte.champ_cle.setText("  sk-test  ")
    carte.bouton_verifier.click()
    assert carte.statut_cle.text() == "Test de la connexion…"
    qtbot.waitUntil(carte.cle_verifiee, timeout=5000)
    assert carte.statut_cle.text() == "✓ Clé vérifiée"
    assert _relire(tmp_path).get("mistral_cle_api") == "sk-test"
    assert _relire(tmp_path).get("accueil_fait") is not True      # pas encore commencé


def test_verifier_cle_refusee_n_enregistre_rien(carte, qtbot, tmp_path, respx_mock):
    respx_mock.get(URL_MODELES).mock(return_value=httpx.Response(401))
    carte.champ_cle.setText("sk-faux")
    carte.bouton_verifier.click()
    qtbot.waitUntil(lambda: carte.statut_cle.text().startswith("Clé refusée"), timeout=5000)
    assert _relire(tmp_path).get("mistral_cle_api") == ""


def test_commencer_avec_cle_verifiee_ouvre_en_ligne(carte, qtbot, tmp_path, respx_mock):
    respx_mock.get(URL_MODELES).mock(return_value=httpx.Response(200, json={"data": []}))
    fins = _fins(carte)
    carte.champ_cle.setText("sk-test")
    carte.bouton_verifier.click()
    qtbot.waitUntil(carte.cle_verifiee, timeout=5000)
    carte.bouton_commencer.click()
    assert fins == [carte.DialogCode.Accepted]
    relu = _relire(tmp_path)
    assert relu.get("mode_transcription") == "distant"
    assert relu.get("accueil_fait") is True


def test_commencer_avec_cle_non_verifiee_la_verifie_d_abord(carte, qtbot, tmp_path, respx_mock):
    route = respx_mock.get(URL_MODELES).mock(return_value=httpx.Response(200, json={"data": []}))
    fins = _fins(carte)
    carte.champ_cle.setText("sk-test")
    carte.bouton_commencer.click()
    assert fins == []                                   # pas avant le verdict
    qtbot.waitUntil(lambda: fins == [carte.DialogCode.Accepted], timeout=5000)
    assert route.called
    relu = _relire(tmp_path)
    assert relu.get("mistral_cle_api") == "sk-test"
    assert relu.get("mode_transcription") == "distant" and relu.get("accueil_fait") is True


def test_commencer_avec_cle_refusee_reste_sur_l_accueil(carte, qtbot, tmp_path, respx_mock):
    respx_mock.get(URL_MODELES).mock(return_value=httpx.Response(401))
    fins = _fins(carte)
    carte.champ_cle.setText("sk-faux")
    carte.bouton_commencer.click()
    qtbot.waitUntil(lambda: carte.statut_cle.text().startswith("Clé refusée"), timeout=5000)
    assert fins == []
    assert _relire(tmp_path).get("accueil_fait") is not True


def test_modifier_une_cle_verifiee_annule_la_verification(carte, qtbot, respx_mock):
    respx_mock.get(URL_MODELES).mock(return_value=httpx.Response(200, json={"data": []}))
    carte.champ_cle.setText("sk-test")
    carte.bouton_verifier.click()
    qtbot.waitUntil(carte.cle_verifiee, timeout=5000)
    carte.champ_cle.setText("sk-autre")
    assert not carte.cle_verifiee() and carte.statut_cle.isHidden()


# ── Lien « sur cet ordinateur » ─────────────────────────────────────────────────

def test_lien_local_choisit_le_mode_local_sans_cle(carte, tmp_path):
    fins = _fins(carte)
    carte.champ_cle.setText("sk-pas-verifiee")         # tapée puis abandonnée
    carte.lien_local.click()
    assert fins == [carte.DialogCode.Accepted]
    relu = _relire(tmp_path)
    assert relu.get("mode_transcription") == "local"
    assert relu.get("accueil_fait") is True
    assert relu.get("mistral_cle_api") == ""            # jamais une clé non vérifiée


def test_lien_local_libelle_de_la_maquette(carte):
    assert carte.lien_local.text() == "Je préfère transcrire sur cet ordinateur, sans envoi"


# ── Échap : défaut sûr, sans harcèlement (invariant docs/45) ────────────────────

def test_fermer_vaut_distant_sans_harcelement(carte, tmp_path):
    carte.champ_cle.setText("sk-pas-verifiee")
    carte.reject()
    relu = _relire(tmp_path)
    assert relu.get("mode_transcription") == "distant"
    assert relu.get("accueil_fait") is True
    assert relu.get("mistral_cle_api") == ""


# ── Assistants DANS la carte ────────────────────────────────────────────────────

def test_guide_mistral_s_ouvre_dans_la_carte_et_retour_y_revient(carte):
    carte.lien_guide.click()
    assert carte.assistant is not None
    assert carte.assistant.parent() is carte._carte          # pas un dialogue empilé
    assert carte.accueil.isHidden() and not carte.assistant.isHidden()
    assert carte.assistant._btn_annuler.text() == "Retour"
    carte.assistant._btn_annuler.click()
    assert carte.assistant is None
    assert not carte.accueil.isHidden()


def test_echap_pendant_le_guide_revient_a_l_accueil(carte, tmp_path):
    fins = _fins(carte)
    carte.lien_guide.click()
    carte.reject()
    assert fins == [] and not carte.accueil.isHidden()
    assert _relire(tmp_path).get("accueil_fait") is not True


def test_guide_mistral_reussi_remplit_la_cle_verifiee(carte, qtbot, tmp_path, respx_mock):
    respx_mock.get(URL_MODELES).mock(return_value=httpx.Response(200, json={"data": []}))
    carte.lien_guide.click()
    assistant = carte.assistant
    assistant.aller(2)
    assistant.champ("cle").setText("sk-guide")
    assistant._btn_suiv.click()
    qtbot.waitUntil(lambda: assistant.reussi(), timeout=5000)
    assistant._btn_suiv.click()                              # « Terminer »
    assert not carte.accueil.isHidden()
    assert carte.champ_cle.text() == "sk-guide" and carte.cle_verifiee()
    assert carte.bouton_commencer.isEnabled()
    assert _relire(tmp_path).get("mistral_cle_api") == "sk-guide"


def test_agenda_bluemind_dans_la_carte_puis_connecte(carte, qtbot, tmp_path, respx_mock):
    respx_mock.get("https://bm.exemple.com/api/users/exemple.com/byEmail/alix@exemple.com").mock(
        return_value=httpx.Response(200, json={"uid": "u1", "value": {"displayName": "Alix"}}))
    carte.bouton_agenda.click()
    assistant = carte.assistant
    assert assistant.titre_assistant.text() == "Connecter mon agenda BlueMind"
    assistant.aller(2)
    assistant.champ("serveur").setText("bm.exemple.com")
    assistant.champ("email").setText("alix@exemple.com")
    assistant.champ("cle").setText("cle-bm")
    assistant._btn_suiv.click()
    qtbot.waitUntil(lambda: assistant.reussi(), timeout=5000)
    assistant._btn_suiv.click()
    assert not carte.accueil.isHidden()
    assert "Agenda connecté" in carte.statut_agenda.text() and not carte.statut_agenda.isHidden()
    assert _relire(tmp_path).get("bluemind_url") == "https://bm.exemple.com/api"
