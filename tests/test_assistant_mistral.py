"""Tests — mini-didacticiel clé API Mistral (docs/42 §9.4), sur le gabarit commun
(docs/54 §4.15). Miroir de `test_assistant_diarization.py` : navigation + worker via
QThread réel (qtbot), aucun réseau réel (respx)."""
from __future__ import annotations

import httpx
import respx
from PySide6.QtWidgets import QLabel

from debrief_meet.ui.assistant_etape import DOSSIER_ASSETS
from debrief_meet.ui.assistant_mistral import _PAGE_CLE, _PAGE_FIN, AssistantMistral

URL = "https://api.mistral.ai"


def _config(tmp_path):
    from debrief_meet.core.config import Config
    return Config(chemin=tmp_path / "config.json")


# ── Navigation ───────────────────────────────────────────────────────────────────

def test_navigation_avance_et_recule(qapp, tmp_path):
    a = AssistantMistral(_config(tmp_path))
    assert a._stack.currentIndex() == 0
    a._suivant()
    a._suivant()
    assert a._stack.currentIndex() == _PAGE_CLE
    a._precedent()
    assert a._stack.currentIndex() == 1
    assert a._btn_prec.isEnabled() is True


def test_precedent_absent_a_la_premiere_etape(qapp, tmp_path):
    """Maquette `Assistants` : pas de « Précédent » à la 1ʳᵉ étape (ni à la dernière)."""
    a = AssistantMistral(_config(tmp_path))
    assert a._btn_prec.isEnabled() is False
    assert a._btn_prec.isHidden()
    assert a._btn_suiv.text() == "Suivant"
    assert a.numero.text() == "Étape 1 sur 4"


def test_cle_vide_affiche_l_erreur_sans_quitter_l_etape(qapp, tmp_path):
    a = AssistantMistral(_config(tmp_path))
    a._stack.setCurrentIndex(_PAGE_CLE)
    a._champ_cle.setText("")
    a._btn_suiv.click()
    assert a._stack.currentIndex() == _PAGE_CLE
    assert "étape 2" in a.statut().text()


def test_cle_vide_ne_lance_pas_de_test(qapp, tmp_path):
    a = AssistantMistral(_config(tmp_path))
    a._stack.setCurrentIndex(_PAGE_CLE)
    a._champ_cle.setText("")
    a._suivant()
    assert a._thread is None


# ── Illustrations (assets SVG rendus) ───────────────────────────────────────────

def test_assets_illustrations_presents():
    for i in range(1, 5):
        assert (DOSSIER_ASSETS / f"mistral_etape_{i}.svg").exists()


def test_etape_de_succes_inatteignable_sans_test_reussi(qapp, tmp_path):
    """Elle affirme « Connexion réussie » : la montrer pendant le test (ou après un
    échec) contredirait ce qui se passe (maquettes d'arrivée, 2026-09-02)."""
    a = AssistantMistral(_config(tmp_path))
    a.assistant.aller(_PAGE_FIN)
    assert a._stack.currentIndex() == 0
    assert a._illustration_fin.isVisibleTo(a) is False


def test_chaque_etape_a_son_illustration(qapp, tmp_path):
    a = AssistantMistral(_config(tmp_path))
    for i in range(a._stack.count()):
        labels = a._stack.widget(i).findChildren(QLabel)
        assert any(not lab.pixmap().isNull() for lab in labels), f"étape {i} sans illustration"


# ── Test de connexion (worker en arrière-plan) ──────────────────────────────────

@respx.mock
def test_verifier_teste_puis_succes(qapp, qtbot, tmp_path):
    respx.get(f"{URL}/v1/models").mock(return_value=httpx.Response(200, json={"data": []}))
    config = _config(tmp_path)
    a = AssistantMistral(config)
    a._stack.setCurrentIndex(_PAGE_CLE)
    a._champ_cle.setText("cle-valide")
    a._btn_suiv.click()
    # Pendant le test : on reste sur l'étape, l'attente est dite, les boutons gelés.
    assert a._stack.currentIndex() == _PAGE_CLE
    assert a.statut().text() == "Test de la connexion…"
    assert not a._btn_suiv.isEnabled()
    # Synchronisation sur l'observable asservie (l'étape affichée), pas sur un drapeau
    # interne : attendre autre chose que ce qu'on asserte est une course (flake VM
    # 2026-07-30).
    qtbot.waitUntil(lambda: a._stack.currentIndex() == _PAGE_FIN, timeout=5000)
    assert a._succes is True
    assert a._btn_suiv.text() == "Terminer"
    assert config.get("mistral_cle_api") == "cle-valide"     # persistée sur succès
    assert a._illustration_fin.isVisibleTo(a) is True        # maquette révélée au succès
    termines = []
    a.finished.connect(termines.append)
    a._btn_suiv.click()                                      # « Terminer » = accept
    assert termines == [a.DialogCode.Accepted]


@respx.mock
def test_echec_permet_de_reessayer(qapp, qtbot, tmp_path):
    respx.get(f"{URL}/v1/models").mock(return_value=httpx.Response(401))
    config = _config(tmp_path)
    a = AssistantMistral(config)
    a._stack.setCurrentIndex(_PAGE_CLE)
    a._champ_cle.setText("mauvaise-cle")
    a._btn_suiv.click()
    qtbot.waitUntil(lambda: a._btn_suiv.isEnabled(), timeout=5000)
    assert a._succes is False
    assert a._stack.currentIndex() == _PAGE_CLE               # on reste pour corriger
    assert a.statut().text() and a.statut().text() != "Test de la connexion…"
    assert a._btn_suiv.text() == "Vérifier et enregistrer"    # même bouton = réessayer
    assert config.get("mistral_cle_api") == ""                # pas persistée sur échec
    assert a._illustration_fin.isVisibleTo(a) is False        # jamais de succès affiché


def test_annuler_ferme_sans_rien_enregistrer(qapp, tmp_path):
    config = _config(tmp_path)
    a = AssistantMistral(config)
    fins = []
    a.finished.connect(fins.append)
    a._stack.setCurrentIndex(_PAGE_CLE)
    a._champ_cle.setText("sk-pas-testee")
    a._btn_annuler.click()
    assert fins == [a.DialogCode.Rejected]
    assert config.get("mistral_cle_api") == ""
