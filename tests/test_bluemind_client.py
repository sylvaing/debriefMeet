from __future__ import annotations

import httpx
import pytest
import respx

from debrief_meet.core.bluemind.client import (
    ClientBlueMind,
    ErreurAuthBlueMind,
    ErreurConfigurationBlueMind,
    ErreurIntrouvable,
    ErreurReseauBlueMind,
    ErreurServeurBlueMind,
    normaliser_url,
    valider_url,
)

URL = "https://bm.example.com/api"


def test_valider_url_ok():
    assert valider_url(URL) == URL


def test_valider_url_retire_slash_final():
    assert valider_url(URL + "/") == URL


def test_valider_url_sans_api_complete_au_lieu_de_refuser():
    """docs/54 §4.15 : l'adresse du webmail suffit, « /api » est ajouté."""
    assert valider_url("https://bm.example.com") == URL


@pytest.mark.parametrize("saisie", ["", "   ", "https://", "https:///api"])
def test_valider_url_vide_ou_sans_hote_refusee(saisie):
    with pytest.raises(ErreurConfigurationBlueMind):
        valider_url(saisie)


@pytest.mark.parametrize("saisie, attendu", [
    ("https://bm.example.com/api", URL),                       # déjà complète
    ("https://bm.example.com/api/", URL),                      # slash final
    ("https://bm.example.com", URL),                           # sans /api
    ("https://bm.example.com/", URL),                          # slash final, sans /api
    ("bm.example.com", URL),                                   # schéma manquant → https
    ("bm.example.com/api", URL),
    ("  https://bm.example.com  ", URL),                       # espaces
    ("\thttps://bm.example.com/api/ \n", URL),
    ("https://bm.example.com/webmail/", URL),                  # adresse du webmail
    ("https://bm.example.com/webmail/?_task=mail#inbox", URL),  # requête et fragment
    ("HTTPS://bm.example.com", URL),                           # schéma en majuscules
    ("http://bm.local:8080", "http://bm.local:8080/api"),      # http et port conservés
    ("https://h.example.com/bluemind/api/x", "https://h.example.com/bluemind/api"),
    ("", ""),
    ("   ", ""),
])
def test_normaliser_url(saisie, attendu):
    assert normaliser_url(saisie) == attendu


def test_normaliser_url_idempotente():
    assert normaliser_url(normaliser_url("bm.example.com/webmail")) == URL


@respx.mock
def test_client_accepte_l_adresse_du_webmail():
    """Effet bout en bout : une config enregistrée sans /api (Préférences, saisie
    antérieure) atteint quand même l'API."""
    route = respx.get(f"{URL}/hello").mock(return_value=httpx.Response(200, json={}))
    client = ClientBlueMind("bm.example.com/webmail/", "token")
    client.get("hello")
    client.close()
    assert route.called


@respx.mock
def test_get_ok():
    respx.get(f"{URL}/hello").mock(return_value=httpx.Response(200, json={"ok": True}))
    client = ClientBlueMind(URL, "token")
    r = client.get("hello")
    assert r.json() == {"ok": True}


@pytest.mark.parametrize("code", [401, 403])
@respx.mock
def test_erreur_auth(code):
    respx.get(f"{URL}/hello").mock(return_value=httpx.Response(code))
    client = ClientBlueMind(URL, "token")
    with pytest.raises(ErreurAuthBlueMind):
        client.get("hello")


@respx.mock
def test_erreur_introuvable():
    respx.get(f"{URL}/hello").mock(return_value=httpx.Response(404))
    client = ClientBlueMind(URL, "token")
    with pytest.raises(ErreurIntrouvable):
        client.get("hello")


@respx.mock
def test_erreur_serveur():
    respx.get(f"{URL}/hello").mock(return_value=httpx.Response(500))
    client = ClientBlueMind(URL, "token")
    with pytest.raises(ErreurServeurBlueMind):
        client.get("hello")


@respx.mock
def test_timeout_leve_erreur_reseau():
    respx.get(f"{URL}/hello").mock(side_effect=httpx.ConnectTimeout("timeout"))
    client = ClientBlueMind(URL, "token")
    with pytest.raises(ErreurReseauBlueMind):
        client.get("hello")


@respx.mock
def test_connexion_refusee_leve_erreur_reseau():
    respx.get(f"{URL}/hello").mock(side_effect=httpx.ConnectError("refused"))
    client = ClientBlueMind(URL, "token")
    with pytest.raises(ErreurReseauBlueMind):
        client.get("hello")


@respx.mock
def test_header_apikey_envoye():
    route = respx.get(f"{URL}/hello").mock(return_value=httpx.Response(200, json={}))
    client = ClientBlueMind(URL, "s3cr3t")
    client.get("hello")
    assert route.calls.last.request.headers["X-BM-ApiKey"] == "s3cr3t"


@respx.mock
def test_post_json():
    route = respx.post(f"{URL}/search").mock(return_value=httpx.Response(200, json={"values": []}))
    client = ClientBlueMind(URL, "token")
    client.post("search", json={"q": "x"})
    assert route.calls.last.request.content == httpx.Request(
        "POST", "https://x", json={"q": "x"}
    ).content
