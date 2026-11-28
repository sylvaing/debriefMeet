"""Client HTTP BlueMind — `httpx` sync, appelé depuis des threads de fond
uniquement (jamais le thread UI, cf. docs/40 §1.1/§9).

Auth par header `X-BM-ApiKey`. Timeouts courts (connect 3 s, total 10 s) :
un serveur BlueMind injoignable ne doit jamais faire attendre l'app.
"""
from __future__ import annotations

import logging
import warnings
from urllib.parse import urlsplit, urlunsplit

import httpx

logger = logging.getLogger(__name__)


class ErreurBlueMind(Exception):
    """Base des erreurs BlueMind — jamais affichée sauf action explicite (§1.1)."""


class ErreurConfigurationBlueMind(ErreurBlueMind):
    """Adresse du serveur vide ou sans hôte."""


class ErreurAuthBlueMind(ErreurBlueMind):
    """401/403 — clé API invalide ou insuffisante."""


class ErreurIntrouvable(ErreurBlueMind):
    """404."""


class ErreurReseauBlueMind(ErreurBlueMind):
    """Timeout, connexion refusée, DNS…"""


class ErreurServeurBlueMind(ErreurBlueMind):
    """Autre code d'erreur HTTP (4xx/5xx non mappé ci-dessus)."""


def normaliser_url(url: str) -> str:
    """Adresse saisie → URL de base de l'API (`https://hôte/api`), fonction pure.

    L'utilisateur colle l'adresse de son **webmail** ; l'API vit sous `/api` du même
    hôte. Oublier ce suffixe était l'erreur la plus fréquente à la saisie (docs/40 §9,
    diagnostic du 2026-09-11) : on l'ajoute au lieu de la refuser (docs/54 §4.15).

    - espaces autour retirés ; schéma absent → `https://` ;
    - requête et fragment retirés (`…/webmail/?_task=mail#x`) ;
    - chemin contenant un segment `api` → tronqué juste après lui (garde un préfixe de
      reverse proxy : `https://h/bluemind/api/x` → `https://h/bluemind/api`) ;
    - sinon le chemin est celui d'une page du webmail (`/webmail/`, `/mail/`…) : il est
      **remplacé** par `/api`. Un BlueMind publié sous un préfixe doit donc être saisi
      avec son `/api` — cas jamais rencontré, BlueMind occupe son propre hôte.

    Chaîne vide (ou blanche) → chaîne vide : « interco non configurée », pas une URL.
    """
    brute = url.strip()
    if not brute:
        return ""
    if "://" not in brute:
        brute = "https://" + brute.lstrip("/")
    morceaux = urlsplit(brute)
    schema = (morceaux.scheme or "https").lower()
    hote = morceaux.netloc
    segments = [s for s in morceaux.path.split("/") if s]
    if "api" in segments:
        segments = segments[: segments.index("api") + 1]
    else:
        segments = ["api"]
    return urlunsplit((schema, hote, "/" + "/".join(segments), "", ""))


def valider_url(url: str) -> str:
    """Normalise (`normaliser_url`) puis valide l'URL de base.

    Lève `ErreurConfigurationBlueMind` si l'adresse est vide ou sans hôte — l'absence
    du suffixe `/api` n'est plus une erreur depuis docs/54 §4.15 : il est ajouté."""
    normalisee = normaliser_url(url)
    if not normalisee or not urlsplit(normalisee).netloc:
        raise ErreurConfigurationBlueMind(
            "Adresse du serveur BlueMind manquante ou invalide "
            "(ex. https://bm.exemple.com)."
        )
    return normalisee


_TIMEOUT = httpx.Timeout(connect=3.0, read=10.0, write=10.0, pool=10.0)


class ClientBlueMind:
    """Enveloppe fine autour de `httpx.Client` — un client par appel réseau
    (créé dans le worker, jamais partagé avec le thread UI)."""

    def __init__(self, url: str, token: str, verifier_tls: bool = True) -> None:
        self._base_url = valider_url(url)
        if not verifier_tls:
            # httpx.Client(verify=False) émet un avertissement à chaque requête
            # sans TLS vérifié — filtré une bonne fois pour ne pas polluer les
            # logs (docs/40 §9), sans masquer les autres avertissements.
            warnings.filterwarnings("ignore", message=".*[Cc]ertificate verif.*")
        self._client = httpx.Client(
            base_url=self._base_url + "/",
            headers={"X-BM-ApiKey": token},
            verify=verifier_tls,
            timeout=_TIMEOUT,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ClientBlueMind":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ── Requêtes ─────────────────────────────────────────────────────────────

    def get(self, chemin: str, params: dict | None = None) -> httpx.Response:
        return self._requete("GET", chemin, params=params)

    def post(self, chemin: str, json: object | None = None, params: dict | None = None) -> httpx.Response:
        return self._requete("POST", chemin, json=json, params=params)

    def _requete(self, methode: str, chemin: str, **kwargs) -> httpx.Response:
        try:
            r = self._client.request(methode, chemin.lstrip("/"), **kwargs)
        except httpx.TimeoutException as exc:
            raise ErreurReseauBlueMind(f"Délai dépassé ({self._base_url}) : {exc}") from exc
        except httpx.HTTPError as exc:
            raise ErreurReseauBlueMind(f"Connexion impossible ({self._base_url}) : {exc}") from exc

        if r.status_code in (401, 403):
            raise ErreurAuthBlueMind(f"Authentification refusée ({r.status_code}) sur {chemin}")
        if r.status_code == 404:
            raise ErreurIntrouvable(f"Introuvable (404) sur {chemin}")
        if r.status_code >= 400:
            raise ErreurServeurBlueMind(f"Erreur serveur ({r.status_code}) sur {chemin}")
        return r
