"""Échecs des traitements a posteriori, classés pour l'interface (docs/54 §4.8).

Un job (CR Mistral, transcription Mistral, transcription locale, locuteurs) qui
échoue ne se résume plus à une chaîne passée à un dialogue bloquant : le panneau de
la réunion affiche un **bandeau** dont le ton, le titre et les boutons dépendent de
la CAUSE. Cette cause se lit sur le **type** de l'exception, jamais sur son texte —
les messages sont faits pour être lus, ils changent sans prévenir.

Le classement se fait dans le worker, là où l'exception existe encore : au-delà, les
signaux `echoue(md, message)` ne portent plus qu'une chaîne (et doivent la garder,
`ArbitreEtatVisuel.PAIRES_FIN` et les connexions existantes en dépendent).

Pur Python : aucun import Qt ni OS. Les classes Mistral sont importées à l'appel,
pour que ce module reste importable sans `httpx`.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ErreurAucunAudio(RuntimeError):
    """Aucune piste n'a de son exploitable (toutes absentes ou silencieuses).

    Sous-classe de `RuntimeError` : tout code qui rattrapait l'ancien `RuntimeError`
    générique continue de la rattraper."""


class Categorie(str, Enum):
    QUOTA = "quota"              # 429 Mistral (saturation / quota), après repli
    PAIEMENT = "paiement"        # 402 Mistral
    CLE = "cle"                  # 401/403 Mistral : clé refusée
    MODELE = "modele"            # 429 à plafond nul : le modèle n'est pas servi
    RESEAU = "reseau"            # Mistral injoignable
    SERVEUR = "serveur"          # 5xx Mistral
    AUCUN_AUDIO = "aucun_audio"  # rien d'exploitable à transcrire
    AUTRE = "autre"              # tout le reste : message brut, Réessayer


@dataclass(frozen=True)
class ErreurTraitement:
    """Ce que l'interface sait d'un échec : sa cause, le message lisible et le détail
    complet (type d'exception compris) que « Copier le détail » met au presse-papiers."""
    categorie: Categorie
    message: str
    detail: str = ""

    def __str__(self) -> str:  # un `str(erreur)` reste le message, comme avant
        return self.message


def classer(exc: BaseException) -> ErreurTraitement:
    """Catégorie d'une exception levée par un pipeline de traitement."""
    message = str(exc) or type(exc).__name__
    detail = f"{type(exc).__name__} : {message}"
    return ErreurTraitement(_categorie(exc), message, detail)


def depuis_message(message: str) -> ErreurTraitement:
    """Échec connu par son seul texte (signal à chaîne, ancien appelant) : générique."""
    return ErreurTraitement(Categorie.AUTRE, message, message)


def _categorie(exc: BaseException) -> Categorie:
    if isinstance(exc, ErreurAucunAudio):
        return Categorie.AUCUN_AUDIO
    try:
        from debrief_meet.core.mistral.client import (
            ErreurAuthMistral,
            ErreurModeleIndisponibleMistral,
            ErreurPaiementMistral,
            ErreurQuotaMistral,
            ErreurReseauMistral,
            ErreurServeurMistral,
        )
    except ImportError:  # pragma: no cover — httpx absent : aucune erreur Mistral possible
        return Categorie.AUTRE
    # `ErreurModeleIndisponibleMistral` (429 à plafond nul) n'est PAS un quota :
    # « réessayez dans quelques minutes » serait faux, il faut changer de modèle.
    if isinstance(exc, ErreurQuotaMistral):
        return Categorie.QUOTA
    if isinstance(exc, ErreurPaiementMistral):
        return Categorie.PAIEMENT
    if isinstance(exc, ErreurAuthMistral):
        return Categorie.CLE
    if isinstance(exc, ErreurModeleIndisponibleMistral):
        return Categorie.MODELE
    if isinstance(exc, ErreurReseauMistral):
        return Categorie.RESEAU
    if isinstance(exc, ErreurServeurMistral):
        return Categorie.SERVEUR
    return Categorie.AUTRE
