"""Client HTTP Mistral — `httpx` sync, appelé depuis un worker de fond uniquement
(jamais le thread UI, cf. docs/42 §2). Auth par header `Authorization: Bearer`.

Timeouts longs (transcription lente, §7.3) : connect 10 s, read 600 s. Reprises sur
erreur réseau transitoire (broken pipe, timeout…) et sur 429 (respect de
`Retry-After`, sinon backoff) — validées en réel par le spike `spike/mistral-cr/`.
"""
from __future__ import annotations

import logging
import time

import httpx

logger = logging.getLogger(__name__)


class ErreurMistral(Exception):
    """Base des erreurs Mistral."""


class ErreurAuthMistral(ErreurMistral):
    """401/403 — clé API invalide ou insuffisante."""


class ErreurPaiementMistral(ErreurMistral):
    """402 — le compte Mistral n'a plus de crédit ou de moyen de paiement valide.

    Refus **définitif** tant que la facturation n'est pas réglée : surtout pas une
    `ErreurServeurMistral`, que `transcription.py` rattrape pour découper — découper
    multiplierait le même refus par le nombre de segments. Terrain 2026-11-20 : un 402
    affiché « Erreur serveur (402) », corps jeté, passé par la compaction puis le
    découpage avant de remonter (docs/42 §10.9)."""


class ErreurQuotaMistral(ErreurMistral):
    """429 — quota/rate-limit dépassé malgré les reprises."""


class ErreurModeleIndisponibleMistral(ErreurMistral):
    """429 dont le plafond par minute vaut **0** — le modèle n'est pas servi.

    Sœur de `ErreurQuotaMistral`, surtout **pas** une sous-classe : `transcription.py`
    rattrape le quota pour basculer sur le découpage, or découper une piste dont le
    modèle est refusé ne ferait que multiplier le même refus par le nombre de segments.
    Celle-ci doit remonter telle quelle."""


class ErreurFormatMistral(ErreurMistral):
    """400/415/422 — fichier ou paramètres refusés."""


class ErreurReseauMistral(ErreurMistral):
    """Timeout, connexion refusée, DNS…"""


class ErreurServeurMistral(ErreurMistral):
    """Autre code d'erreur HTTP (4xx/5xx non mappé ci-dessus)."""


def valider_url(url: str) -> str:
    """Normalise (retire le `/` final superflu) et valide l'URL de base."""
    normalisee = url.strip().rstrip("/")
    if not normalisee:
        raise ErreurMistral("URL de l'API Mistral vide.")
    return normalisee


_TIMEOUT = httpx.Timeout(connect=10.0, read=600.0, write=600.0, pool=10.0)
_TENTATIVES_RESEAU = 3
_TENTATIVES_429 = 3
# Un 5xx est transitoire par nature (surcharge, passerelle) : on retente, comme pour
# une erreur réseau. Budget PLUS COURT que les deux autres, et c'est délibéré — quand
# le 5xx vient de la taille de l'envoi et non d'un hoquet, chaque reprise re-téléverse
# la piste entière pour rien, alors que le vrai remède est le découpage (§10). Deux
# tentatives absorbent le hoquet ; au-delà, on rend la main à la cascade de replis, qui
# découpe. Terrain 2026-08-31 (poste Linux) : 139 min envoyées d'un bloc, 503 aux deux
# tentatives manuelles à 26 min d'écart, aucun repli tenté — CR perdu (docs/42 §10.1).
_TENTATIVES_5XX = 2


def _dormir(secondes: float) -> None:
    """Isolé pour être monkeypatché en test (évite de vraiment dormir)."""
    time.sleep(secondes)


#: Plafond de requêtes par minute annoncé par Mistral. Il vaut **0** quand le modèle
#: n'est pas servi par l'abonnement : l'allocation n'est pas épuisée, elle est nulle, et
#: le statut reste un 429 ordinaire — seul cet en-tête distingue les deux cas. Mesuré le
#: 2026-09-08 (docs/42 §10.7) : `mistral-medium` et `mistral-small` à 0, les `ministral-*`
#: à 30/188/750. Terrain : 4 tentatives en 1 h 35 chez une utilisatrice, dont 3 attentes
#: de 20/40/60 s à chaque fois, pour un refus qui ne pouvait pas cesser.
_ENTETE_PLAFOND_REQ = "x-ratelimit-limit-req-minute"


def _plafond_nul(reponse: httpx.Response) -> bool:
    """Vrai si le serveur annonce explicitement une allocation de zéro requête."""
    valeur = reponse.headers.get(_ENTETE_PLAFOND_REQ)
    if valeur is None:
        return False
    try:
        return float(valeur) == 0.0
    except ValueError:
        return False


def _modele_demande(kwargs: dict) -> str | None:
    """Nom du modèle envoyé — `json` pour le chat, `data` pour l'upload multipart."""
    corps = kwargs.get("json") or kwargs.get("data")
    modele = corps.get("model") if isinstance(corps, dict) else None
    return modele if isinstance(modele, str) else None


def _refuser_si_plafond_nul(reponse: httpx.Response, chemin: str, kwargs: dict) -> None:
    """Lève sans attendre quand le 429 ne peut pas se résorber."""
    if not _plafond_nul(reponse):
        return
    modele = _modele_demande(kwargs)
    designation = f"Le modèle « {modele} »" if modele else "Ce modèle"
    raise ErreurModeleIndisponibleMistral(
        f"{designation} n'est pas servi par votre abonnement Mistral "
        f"(429 sur {chemin}, plafond annoncé à 0 requête/minute) — réessayer plus tard "
        f"n'y changera rien. Choisir un autre modèle dans Préférences › Transcription › Réglages avancés. "
        f"Réponse : {reponse.text[:200]}")


def detail_429(reponse: httpx.Response) -> str:
    """Pourquoi ce 429, en une ligne : `type (code N) : message` du corps, puis les
    en-têtes de quota que la réponse porte (`x-ratelimit-*`, `Retry-After`).

    Le même statut 429 recouvre deux causes sans rapport (mesuré le 2026-10-27,
    docs/42 §10.8) : `rate_limited` (1300) = notre quota, 3 600 s d'audio par minute
    glissante pour Voxtral ; `backend_out_of_capacity` (3505) = Mistral manque de
    capacité, d'autant plus souvent que l'audio envoyé est long. Seuls le corps et les
    en-têtes les distinguent, et rien ne les écrivait : 71 % des transcriptions du
    poste de Sylvain avaient basculé en découpage sur un 429 sans qu'on puisse dire
    lequel. Corps de réponse serveur et en-têtes uniquement : la clé n'y figure jamais."""
    try:
        corps = reponse.json()
    except ValueError:
        corps = None
    if isinstance(corps, dict) and (corps.get("type") or corps.get("code")):
        detail = f"{corps.get('type') or '?'} (code {corps.get('code') or '?'})"
        if corps.get("message"):
            detail += f" : {str(corps['message'])[:150]}"
    else:
        detail = reponse.text[:200] or "corps vide"
    quotas = [f"{nom.removeprefix('x-ratelimit-')}={valeur}"
              for nom, valeur in sorted(reponse.headers.items())
              if nom.lower().startswith("x-ratelimit-") or nom.lower() == "retry-after"]
    if quotas:
        detail += f" [{', '.join(quotas)}]"
    return detail


def _delai_retry_after(reponse: httpx.Response) -> float | None:
    valeur = reponse.headers.get("Retry-After")
    if not valeur:
        return None
    try:
        return float(valeur)
    except ValueError:
        return None


class ClientMistral:
    """Enveloppe fine autour de `httpx.Client` — un client par appel (créé dans le
    worker, jamais partagé avec le thread UI)."""

    def __init__(self, url: str, cle_api: str) -> None:
        self._base_url = valider_url(url)
        self._client = httpx.Client(
            base_url=self._base_url + "/",
            headers={"Authorization": f"Bearer {cle_api}"},
            timeout=_TIMEOUT,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ClientMistral":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ── Requêtes ─────────────────────────────────────────────────────────────

    def get(self, chemin: str) -> httpx.Response:
        return self._requete("GET", chemin)

    def post_json(self, chemin: str, corps: dict) -> httpx.Response:
        return self._requete("POST", chemin, json=corps)

    def poster_transcription(self, chemin: str, data: dict, nom_fichier: str,
                             contenu: bytes, mime: str, *,
                             retries_429: bool = True) -> httpx.Response:
        """Upload multipart. `contenu` en bytes (pas un flux) : un flux déjà consommé
        lors d'une première tentative serait vide au retry (reprise §7.3).

        `retries_429=False` : lève `ErreurQuotaMistral` dès le premier 429 — pour une
        piste entière trop grosse pour la fenêtre tokens/minute du tier, réessayer ne
        peut pas aboutir (429 persistant sur 2 tentatives à 3 min d'écart, vécu le
        2026-08-05 sur 74 min) ; l'appelant bascule sur le découpage (§10)."""
        return self._requete("POST", chemin, retries_429=retries_429,
                             data=data, files={"file": (nom_fichier, contenu, mime)})

    def _requete(self, methode: str, chemin: str, *,
                 retries_429: bool = True, **kwargs) -> httpx.Response:
        chemin = chemin.lstrip("/")
        derniere_exc: Exception | None = None
        reponse: httpx.Response | None = None
        for tentative in range(1, _TENTATIVES_RESEAU + 1):
            try:
                reponse = self._client.request(methode, chemin, **kwargs)
                break
            except httpx.TimeoutException as exc:
                derniere_exc = exc
                if tentative == _TENTATIVES_RESEAU:
                    raise ErreurReseauMistral(f"Délai dépassé ({self._base_url}) : {exc}") from exc
                logger.warning("Timeout Mistral (tentative %d/%d) — reprise",
                               tentative, _TENTATIVES_RESEAU)
                _dormir(2 * tentative)
            except httpx.HTTPError as exc:
                derniere_exc = exc
                if tentative == _TENTATIVES_RESEAU:
                    raise ErreurReseauMistral(f"Connexion impossible ({self._base_url}) : {exc}") from exc
                logger.warning("Erreur réseau Mistral (tentative %d/%d) — reprise",
                               tentative, _TENTATIVES_RESEAU)
                _dormir(2 * tentative)
        if reponse is None:
            raise ErreurReseauMistral(f"Connexion impossible ({self._base_url})") from derniere_exc
        return self._gerer_reponse(reponse, methode, chemin, kwargs, retries_429=retries_429)

    def _reessayer_5xx(self, reponse: httpx.Response, methode: str, chemin: str,
                       kwargs: dict) -> httpx.Response:
        """Rejoue la requête tant qu'elle rend un 5xx, dans la limite de
        `_TENTATIVES_5XX`. Rend la dernière réponse obtenue — 5xx comprise, que
        l'appelant classera.

        Le corps multipart est passé en **bytes** (cf. `poster_transcription`), donc
        rejouer est sûr : rien n'a été consommé. `Retry-After` est honoré quand le
        serveur le fournit (les 503 en portent souvent un)."""
        for tentative in range(1, _TENTATIVES_5XX):
            attente = _delai_retry_after(reponse)
            if attente is None:
                attente = 2.0 * tentative
            logger.warning("Erreur serveur Mistral (%d) sur %s — reprise dans %.1fs "
                           "(tentative %d/%d)",
                           reponse.status_code, chemin, attente, tentative, _TENTATIVES_5XX)
            _dormir(attente)
            reponse = self._client.request(methode, chemin, **kwargs)
            if reponse.status_code < 500:
                break
        return reponse

    def _gerer_reponse(self, reponse: httpx.Response, methode: str, chemin: str, kwargs: dict,
                       *, retries_429: bool = True) -> httpx.Response:
        # AVANT les autres classifications : une reprise peut rendre un 429 ou un 4xx,
        # qui doivent alors recevoir leur traitement normal (le 429 sa propre attente).
        if reponse.status_code >= 500:
            reponse = self._reessayer_5xx(reponse, methode, chemin, kwargs)
        if reponse.status_code == 429:
            # AVANT toute attente : un plafond à 0 ne se résorbe jamais.
            _refuser_si_plafond_nul(reponse, chemin, kwargs)
            if not retries_429:
                raise ErreurQuotaMistral(
                    f"Quota dépassé (429) sur {chemin} : {detail_429(reponse)}")
            for tentative in range(1, _TENTATIVES_429 + 1):
                attente = _delai_retry_after(reponse)
                if attente is None:
                    # Sans Retry-After, les attentes doivent TRAVERSER une fenêtre
                    # tokens/minute complète (cumul > 60 s avant la dernière tentative) :
                    # un gros appel qui vient de réussir laisse la fenêtre pleine, et
                    # 5/10/15 s (cumul 30 s) échouaient dans la même fenêtre — vécu le
                    # 2026-08-05 sur le 1er segment du repli découpage (deux fois).
                    attente = 20.0 * tentative
                logger.warning("429 Mistral sur %s — attente %.1fs (tentative %d/%d) : %s",
                               chemin, attente, tentative, _TENTATIVES_429,
                               detail_429(reponse))
                _dormir(attente)
                reponse = self._client.request(methode, chemin, **kwargs)
                if reponse.status_code != 429:
                    break
                _refuser_si_plafond_nul(reponse, chemin, kwargs)
            else:
                raise ErreurQuotaMistral(
                    f"Quota dépassé (429) sur {chemin} : {detail_429(reponse)}")
        if reponse.status_code in (401, 403):
            # Le corps porte la vraie cause — cas réel du 2026-08-31 : 403
            # tier_not_allowed (mistral-large restreint à un tier supérieur), que le
            # statut seul faisait passer pour une clé invalide. Corps de réponse
            # serveur uniquement : la clé API n'y figure jamais.
            raise ErreurAuthMistral(
                f"Authentification refusée ({reponse.status_code}) sur {chemin} : "
                f"{reponse.text[:300]}")
        if reponse.status_code == 402:
            raise ErreurPaiementMistral(
                f"Paiement requis (402) sur {chemin} — crédit ou moyen de paiement du "
                f"compte Mistral à régulariser sur console.mistral.ai : {reponse.text[:300]}")
        if reponse.status_code in (400, 415, 422):
            raise ErreurFormatMistral(
                f"Requête refusée ({reponse.status_code}) sur {chemin} : {reponse.text[:300]}")
        if reponse.status_code >= 400:
            # Corps joint comme pour 401/403/4xx : un statut nu oblige à rejouer l'appel
            # à la main pour en connaître la cause (même angle mort que §10.7).
            raise ErreurServeurMistral(
                f"Erreur serveur ({reponse.status_code}) sur {chemin} : {reponse.text[:300]}")
        return reponse
