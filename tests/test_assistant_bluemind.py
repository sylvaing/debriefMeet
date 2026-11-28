"""Tests — assistant « Connecter mon agenda BlueMind » (docs/54 §4.15), de bout en
bout avec le vrai testeur (`TesteurConnexionBlueMind`) dans un vrai QThread ; aucun
réseau réel (respx)."""
from __future__ import annotations

import httpx
import respx
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QPushButton

from debrief_meet.core.config import Config
from debrief_meet.ui import assistant_bluemind
from debrief_meet.ui.assistant_bluemind import (
    _PAGE_CONNEXION,
    _PAGE_FIN,
    ETAPE_CONNEXION,
    AssistantBlueMind,
)

API = "https://bm.exemple.com/api"
EMAIL = "alix@exemple.com"


def _config(tmp_path) -> Config:
    return Config(chemin=tmp_path / "config.json")


def _relire(tmp_path) -> Config:
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.charger()
    return cfg


def _route_identite(respx_mock, statut=200):
    return respx_mock.get(f"{API}/users/exemple.com/byEmail/{EMAIL}").mock(
        return_value=httpx.Response(statut, json={"uid": "u1", "value": {"displayName": "Alix"}}))


def _remplir(a, serveur="https://bm.exemple.com", email=EMAIL, cle="cle-bm"):
    a.champ("serveur").setText(serveur)
    a.champ("email").setText(email)
    a.champ("cle").setText(cle)


def test_quatre_etapes_aux_libelles_de_la_maquette(qapp, tmp_path):
    a = AssistantBlueMind(_config(tmp_path))
    assert a.titre_assistant.text() == "Connecter mon agenda BlueMind"
    assert a.numero.text() == "Étape 1 sur 4"
    a._btn_suiv.click()
    a._btn_suiv.click()
    assert a._stack.currentIndex() == _PAGE_CONNEXION
    assert a._btn_suiv.text() == "Tester et enregistrer"
    assert a.champ("serveur").placeholderText() == "https://bm.votre-entreprise.fr"


def test_ouvrir_le_webmail_vise_le_serveur_connu(qapp, tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    cfg.set("bluemind_url", API)
    ouvertes = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: ouvertes.append(url.toString()))
    a = AssistantBlueMind(cfg)
    [bouton] = [b for b in a._stack.widget(0).findChildren(QPushButton)]
    assert bouton.text() == "Ouvrir le webmail"
    bouton.click()
    assert ouvertes == ["https://bm.exemple.com/"]


def test_sans_serveur_connu_pas_de_bouton_webmail(qapp, tmp_path):
    a = AssistantBlueMind(_config(tmp_path))
    assert a._stack.widget(0).findChildren(QPushButton) == []


def test_champs_requis_sans_appel_reseau(qapp, tmp_path):
    a = AssistantBlueMind(_config(tmp_path), etape=ETAPE_CONNEXION)
    _remplir(a, email="")
    a._btn_suiv.click()
    assert a._thread is None
    assert "requis" in a.statut().text()


def test_succes_complete_api_enregistre_et_previent(qapp, qtbot, tmp_path, respx_mock):
    """L'adresse du webmail suffit : « /api » est ajouté, et c'est la forme normalisée
    qui est testée puis enregistrée."""
    route = _route_identite(respx_mock)
    connexions = []
    a = AssistantBlueMind(_config(tmp_path), etape=ETAPE_CONNEXION,
                          sur_connexion=lambda: connexions.append(True))
    _remplir(a, serveur="  bm.exemple.com/webmail/ ")
    a._btn_suiv.click()
    assert a.statut().text() == "Connexion au serveur et lecture de l'agenda…"
    assert a.champ("serveur").text() == API                  # « /api » montré
    qtbot.waitUntil(lambda: a._stack.currentIndex() == _PAGE_FIN, timeout=5000)
    assert route.called
    relu = _relire(tmp_path)
    assert relu.get("bluemind_url") == API
    assert relu.get("bluemind_email") == EMAIL
    assert relu.get("bluemind_token") == "cle-bm"
    assert connexions == [True]
    assert a._btn_suiv.text() == "Terminer"
    fins = []
    a.finished.connect(fins.append)
    a._btn_suiv.click()
    assert fins == [a.DialogCode.Accepted]


def test_echec_reste_a_l_etape_3_sans_rien_enregistrer(qapp, qtbot, tmp_path, respx_mock):
    _route_identite(respx_mock, statut=401)
    connexions = []
    a = AssistantBlueMind(_config(tmp_path), etape=ETAPE_CONNEXION,
                          sur_connexion=lambda: connexions.append(True))
    _remplir(a)
    a._btn_suiv.click()
    qtbot.waitUntil(lambda: a._btn_suiv.isEnabled(), timeout=5000)
    assert a._stack.currentIndex() == _PAGE_CONNEXION
    assert a.statut().text().startswith("La connexion a échoué")
    assert a._btn_suiv.text() == "Tester et enregistrer"
    assert _relire(tmp_path).get("bluemind_url") == ""
    assert connexions == []


def test_ouvrir_assistant_bluemind_rend_le_verdict(qapp, tmp_path, monkeypatch):
    """Point d'entrée exposé (Préférences à la fusion, état vide, échec de Tester)."""
    vus = []

    class Faux:
        DialogCode = AssistantBlueMind.DialogCode

        def __init__(self, config, parent=None, *, etape=0, sur_connexion=None):
            vus.append((etape, sur_connexion))

        def exec(self):
            return self.DialogCode.Accepted

    monkeypatch.setattr(assistant_bluemind, "AssistantBlueMind", Faux)
    rappel = object()
    assert assistant_bluemind.ouvrir_assistant_bluemind(
        _config(tmp_path), None, etape=ETAPE_CONNEXION, sur_connexion=rappel) is True
    assert vus == [(ETAPE_CONNEXION, rappel)]
