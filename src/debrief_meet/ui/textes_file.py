"""Textes de la file de traitements, partagés par le bandeau de la liste, le panneau de
détail, les dialogues et les notifications. Fonctions pures, sans widget."""
from __future__ import annotations

from dataclasses import dataclass

from debrief_meet.core.erreurs_traitement import Categorie
from debrief_meet.core.file_traitements import Element, Etape, nom_etape

# Gestes proposés par une file en pause (bandeau) ou à droite d'une réunion.
CORRIGER_CLE = "corriger_cle"
CONSOLE_MISTRAL = "console_mistral"
CHOISIR_MODELE = "choisir_modele"
REPRENDRE = "reprendre"


@dataclass(frozen=True)
class TextePause:
    titre: str            # bandeau de la liste, après « File en pause : »
    cause: str            # titre du bandeau de la réunion en tête
    remede: str           # ce qu'il faut faire avant de reprendre
    geste: tuple[str, str] | None = None   # (libellé, clé), à côté de « Reprendre »
    ambre: bool = False   # passager : rien à corriger


PAUSES: dict[Categorie, TextePause] = {
    Categorie.CLE: TextePause(
        "clé Mistral refusée", "La clé Mistral a été refusée",
        "Corrigez la clé depuis la file, elle repartira de cette réunion.",
        ("Corriger la clé", CORRIGER_CLE)),
    Categorie.PAIEMENT: TextePause(
        "paiement Mistral requis", "Votre compte Mistral demande un paiement",
        "Réglez-le sur la console Mistral, puis reprenez la file, elle repartira de "
        "cette réunion.",
        ("Ouvrir la console Mistral ↗", CONSOLE_MISTRAL)),
    Categorie.MODELE: TextePause(
        "modèle Mistral refusé", "Le modèle Mistral choisi n'est pas disponible",
        "Choisissez-en un autre, puis reprenez la file, elle repartira de cette réunion.",
        ("Choisir un autre modèle", CHOISIR_MODELE)),
    Categorie.RESEAU: TextePause(
        "Mistral injoignable", "Mistral est injoignable",
        "Vérifiez la connexion internet, puis reprenez la file, elle repartira de cette "
        "réunion."),
    Categorie.QUOTA: TextePause(
        "Mistral est saturé", "Mistral est saturé pour le moment",
        "Reprenez la file dans quelques minutes, elle repartira de cette réunion.",
        ambre=True),
    Categorie.SERVEUR: TextePause(
        "erreur chez Mistral", "Mistral rencontre un problème",
        "Reprenez la file dans quelques minutes, elle repartira de cette réunion.",
        ambre=True),
}


def ordinal(rang: int) -> str:
    return "1ʳᵉ" if rang == 1 else f"{rang}ᵉ"


def nombre_en_attente(n: int) -> str:
    """« 3 réunions en attente »."""
    if n == 0:
        return "Rien d'autre en attente"
    return f"{n} réunion{'s' if n > 1 else ''} en attente"


def titre_en_cours(element: Element, titre: str) -> str:
    """« Compte-rendu · Comité produit »."""
    return f"{nom_etape(element.etape)} · {titre}"


def titre_pause(categorie: Categorie) -> str:
    return f"File en pause : {PAUSES[categorie].titre}"


def ligne_menu(etat: str, en_attente: int) -> str:
    """« Compte-rendu · Comité produit — 3 réunions en attente », en tête du menu de
    l'icône."""
    return f"{etat} — {nombre_en_attente(en_attente)}" if en_attente else etat


def texte_bilan(total: int, echecs: list[str]) -> str:
    """Corps de « File terminée ». `total` compte les échecs."""
    texte = f"{total} réunion{'s' if total > 1 else ''} traitée{'s' if total > 1 else ''}"
    if echecs:
        texte += f", {len(echecs)} en échec : {', '.join(echecs[:3])}"
        if len(echecs) > 3:
            texte += "…"
    return f"{texte}."


def texte_notification_pause(categorie: Categorie, en_attente: int) -> str:
    attend = "1 réunion attend" if en_attente == 1 else f"{en_attente} réunions attendent"
    return f"{PAUSES[categorie].cause}. {attend}, rien n'est perdu."


def note_avant_ajout(rang: int) -> str:
    return f"Passera en {ordinal(rang)} position dans la file"


def texte_pause_reunion(categorie: Categorie) -> tuple[str, str]:
    """Titre et texte du bandeau de la réunion en tête d'une file arrêtée."""
    t = PAUSES[categorie]
    pourquoi = ("La file est en pause après deux échecs de suite."
                if t.ambre else
                "La file est en pause : les réunions suivantes auraient échoué aussi.")
    return t.cause, f"{pourquoi} {t.remede}"


def texte_attente(element: Element, precedente: str | None, apres_reunion: bool) -> tuple[str, str]:
    """Titre et texte de l'onglet encore vide d'une réunion qui attend."""
    quoi = ("Compte-rendu" if element.etapes == [Etape.CR] and not element.cr_transcrit
            else nom_etape(element.etapes[0]) if not element.cr_transcrit else "Transcription")
    if apres_reunion:
        debut = "Reprendra après la réunion en cours d'enregistrement."
    elif precedente:
        debut = f"Commencera après « {precedente} »."
    else:
        debut = "Commencera dès que possible."
    return (f"{quoi} en attente",
            f"{debut} D'ici là, vous pouvez renommer la réunion ou l'associer à un événement.")


def texte_attente_en_pause(element: Element) -> tuple[str, str]:
    if element.etapes == [Etape.CR] and not element.cr_transcrit:
        return "Le compte-rendu attend", "La transcription est intacte."
    return "La transcription attend", "L'audio est intact."
