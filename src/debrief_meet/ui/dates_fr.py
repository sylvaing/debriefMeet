"""Dates en français pour la liste et le panneau des réunions (docs/54 §4.2-4.3).

Noms de jours et de mois **écrits ici** plutôt que tirés de la locale du système :
`strftime("%a")` rend « Fri » sur un poste anglais, « ven. » ou « Ven » selon la libc,
et l'interface est en français partout. Fonctions pures, testables sans Qt.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
_JOURS_COURTS = ("Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam.", "Dim.")
_MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
         "septembre", "octobre", "novembre", "décembre")
# Abréviations usuelles (Imprimerie nationale) — « juin », « mai », « août » ne
# s'abrègent pas.
_MOIS_COURTS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août",
                "sept.", "oct.", "nov.", "déc.")

GROUPE_EN_COURS = "Maintenant"
GROUPE_CETTE_SEMAINE = "Cette semaine"
GROUPE_SEMAINE_DERNIERE = "Semaine dernière"


def date_courte(dt: datetime | None) -> str:
    """« Ven. 27 nov. » — la date d'une ligne de la liste."""
    if dt is None:
        return "—"
    return f"{_JOURS_COURTS[dt.weekday()]} {dt.day} {_MOIS_COURTS[dt.month - 1]}"


def date_longue(dt: datetime | None) -> str:
    """« vendredi 27 novembre 2026, 09:30 » — l'en-tête du panneau."""
    if dt is None:
        return "Date inconnue"
    return f"{_JOURS[dt.weekday()]} {dt.day} {_MOIS[dt.month - 1]} {dt.year}, {dt:%H:%M}"


def jour_long(dt: datetime | None) -> str:
    """« jeudi 26 novembre » — le jour cité par la feuille d'association."""
    if dt is None:
        return "—"
    return f"{_JOURS[dt.weekday()]} {dt.day} {_MOIS[dt.month - 1]}"


def titre_par_defaut(dt: datetime | None) -> str:
    """« Réunion du 26 nov. 14:00 » — titre affiché tant qu'aucun n'a été saisi."""
    if dt is None:
        return "Réunion"
    return f"Réunion du {dt.day} {_MOIS_COURTS[dt.month - 1]} {dt:%H:%M}"


def groupe_periode(dt: datetime | None, aujourdhui: date) -> str:
    """Groupe d'une réunion dans la liste : *Cette semaine*, *Semaine dernière*, puis
    « Plus tôt en <mois> » pour le reste du mois courant, et un groupe par mois au-delà
    (avec l'année si elle diffère). Semaines du lundi au dimanche."""
    if dt is None:
        return "Date inconnue"
    jour = dt.date()
    lundi = aujourdhui - timedelta(days=aujourdhui.weekday())
    if jour >= lundi:
        return GROUPE_CETTE_SEMAINE
    if jour >= lundi - timedelta(days=7):
        return GROUPE_SEMAINE_DERNIERE
    if (jour.year, jour.month) == (aujourdhui.year, aujourdhui.month):
        return f"Plus tôt en {_MOIS[jour.month - 1]}"
    mois = _MOIS[jour.month - 1].capitalize()
    return mois if jour.year == aujourdhui.year else f"{mois} {jour.year}"


def formater_chrono_long(secondes: int) -> str:
    """« 00:23:41 » — chrono du bouton « Arrêter » de la barre du haut."""
    h, reste = divmod(max(0, int(secondes)), 3600)
    m, s = divmod(reste, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def duree_cumulee(secondes: int) -> str:
    """« 4 h 50 » — durée cumulée d'une sélection multiple (heures toujours écrites,
    comme la maquette : « 0 h 22 » plutôt qu'un mélange de formats dans la phrase)."""
    minutes = max(0, int(secondes)) // 60
    return f"{minutes // 60} h {minutes % 60:02d}"
