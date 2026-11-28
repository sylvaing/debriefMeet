"""Tests — bloc « Compte Mistral » de Préférences › Transcription (docs/54 §4.11,
docs/42 §9.1). Sans réseau réel pour le test de connexion (respx). La case « Toujours
transcrire avec Mistral » a rejoint le bloc local : tests dans test_preferences_view."""
from __future__ import annotations

import pytest

import httpx
import respx

from debrief_meet.core.config import MODELES_CR, Config
from debrief_meet.ui.remote_ia_view import CompteMistral


URL = "https://api.mistral.ai"


def _config(tmp_path):
    return Config(chemin=tmp_path / "config.json")


def test_cle_api_persiste(qapp, tmp_path):
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    vue._edit_cle.setText("s3cr3t")
    vue._edit_cle.editingFinished.emit()
    relu = Config(chemin=tmp_path / "config.json")
    relu.charger()
    assert relu.get("mistral_cle_api") == "s3cr3t"


def test_combo_modele_transcription_persiste(qapp, tmp_path):
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    assert vue._combo_modele_transcription.currentData() == "voxtral-mini-latest"


def test_combo_modele_cr_persiste(qapp, tmp_path):
    # Pas le premier item : c'est le défaut, le sélectionner n'émettrait pas
    # currentIndexChanged et le test ne persisterait rien.
    autre = MODELES_CR[1]
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    idx = vue._combo_modele_cr.findData(autre)
    vue._combo_modele_cr.setCurrentIndex(idx)
    relu = Config(chemin=tmp_path / "config.json")
    relu.charger()
    assert relu.get("mistral_modele_cr") == autre


def test_combo_modele_cr_demarre_sur_le_defaut(qapp, tmp_path):
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    assert vue._combo_modele_cr.currentData() == "ministral-14b-latest"


@pytest.mark.parametrize("mort", ["mistral-large-latest", "mistral-medium-latest",
                                  "mistral-small-latest", "magistral-medium-latest"])
def test_modeles_non_servis_retires_du_selecteur(qapp, tmp_path, mort):
    """Mesuré le 2026-09-08 : large répond 403 tier_not_allowed, tout le reste de la
    famille mistral-* répond 429 avec une limite de 0 req/min. Les proposer envoie
    l'utilisateur sur 2 min d'attente puis « Quota dépassé », sans issue."""
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    assert vue._combo_modele_cr.findData(mort) == -1


def test_selecteur_et_migration_partagent_la_meme_liste(qapp, tmp_path):
    """Un sélecteur qui divergerait de `MODELES_CR` proposerait un modèle que la
    migration v6 remplacerait au démarrage suivant — choix sans effet, en silence."""
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    proposes = [vue._combo_modele_cr.itemData(i)
                for i in range(vue._combo_modele_cr.count())]
    assert proposes == list(MODELES_CR)


def test_tester_connexion_sans_cle_affiche_message(qapp, tmp_path):
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    vue._edit_cle.setText("")
    vue._tester_connexion()
    assert "requise" in vue._label_statut.text().lower()


@respx.mock
def test_tester_connexion_succes(qapp, qtbot, tmp_path):
    respx.get(f"{URL}/v1/models").mock(return_value=httpx.Response(200, json={"data": []}))
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    vue._edit_cle.setText("cle-valide")
    vue._tester_connexion()
    qtbot.waitUntil(lambda: not vue._icone_statut.isHidden(), timeout=5000)
    assert "Échec" not in vue._label_statut.text()


@respx.mock
def test_tester_connexion_echec(qapp, qtbot, tmp_path):
    respx.get(f"{URL}/v1/models").mock(return_value=httpx.Response(401))
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    vue._edit_cle.setText("mauvaise-cle")
    vue._tester_connexion()
    qtbot.waitUntil(lambda: "Échec" in vue._label_statut.text(), timeout=5000)


def test_duree_max_reglable_et_persiste(qapp, tmp_path):
    """Le message d'erreur du pipeline renvoie vers ce réglage : il doit exister."""
    cfg = _config(tmp_path)
    vue = CompteMistral(cfg)
    assert vue._spin_duree_max.value() == 180

    vue._spin_duree_max.setValue(240)

    relu = Config(chemin=tmp_path / "config.json")
    relu.charger()
    assert relu.get("mistral_duree_max_min") == 240


# ── Refonte docs/54 §4.11 ────────────────────────────────────────────────────

def test_reglages_avances_replies_puis_depliables(qapp, tmp_path):
    """Modèles et durée max vivent dans « Réglages avancés », repliés par défaut."""
    vue = CompteMistral(_config(tmp_path))
    assert not vue._avance.deplie()
    assert vue._spin_duree_max.isHidden() is False        # le widget existe…
    assert not vue._avance.contenu.isVisibleTo(vue)       # …mais son bloc est caché
    vue._avance.entete.click()
    assert vue._avance.contenu.isVisibleTo(vue)
    assert "▾" in vue._avance.entete.text()


def test_lien_aide_ouvre_l_assistant_et_relit_la_cle(qapp, tmp_path, monkeypatch):
    import debrief_meet.ui.remote_ia_view as module
    cfg = _config(tmp_path)
    ouverts = []

    class _FauxAssistant:
        def __init__(self, config, parent):
            ouverts.append(parent)

        def exec(self):
            cfg.set("mistral_cle_api", "cle-de-l-assistant")

    monkeypatch.setattr(module, "AssistantMistral", _FauxAssistant)
    vue = CompteMistral(cfg)
    signaux = []
    vue.cle_changee.connect(lambda: signaux.append(1))
    vue._lien_assistant.click()
    assert ouverts == [vue]
    assert vue._edit_cle.text() == "cle-de-l-assistant"
    assert signaux == [1]


def test_saisie_de_cle_emet_cle_changee(qapp, tmp_path):
    vue = CompteMistral(_config(tmp_path))
    signaux = []
    vue.cle_changee.connect(lambda: signaux.append(1))
    vue._edit_cle.setText("nouvelle")
    vue._edit_cle.editingFinished.emit()
    vue._edit_cle.editingFinished.emit()          # même valeur : pas de 2ᵉ signal
    assert signaux == [1]
