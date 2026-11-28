from __future__ import annotations

from datetime import date, datetime

from debrief_meet.ui.dates_fr import (
    date_courte,
    date_longue,
    duree_cumulee,
    groupe_periode,
    titre_par_defaut,
)

SAMEDI = date(2026, 11, 28)


def test_dates_de_la_maquette():
    dt = datetime(2026, 11, 27, 9, 30)
    assert date_courte(dt) == "Ven. 27 nov."
    assert date_longue(dt) == "vendredi 27 novembre 2026, 09:30"
    assert titre_par_defaut(datetime(2026, 11, 26, 14, 0)) == "Réunion du 26 nov. 14:00"
    assert date_courte(datetime(2026, 6, 1, 8, 0)) == "Lun. 1 juin"


def test_groupes_par_periode():
    assert groupe_periode(datetime(2026, 11, 23, 8), SAMEDI) == "Cette semaine"   # lundi
    assert groupe_periode(datetime(2026, 11, 22, 23), SAMEDI) == "Semaine dernière"
    assert groupe_periode(datetime(2026, 11, 16, 8), SAMEDI) == "Semaine dernière"
    assert groupe_periode(datetime(2026, 11, 15, 8), SAMEDI) == "Plus tôt en novembre"
    assert groupe_periode(datetime(2026, 10, 3, 8), SAMEDI) == "Octobre"
    assert groupe_periode(datetime(2025, 12, 3, 8), SAMEDI) == "Décembre 2025"
    assert groupe_periode(None, SAMEDI) == "Date inconnue"


def test_semaine_derniere_a_cheval_sur_deux_mois():
    """Début de mois : la semaine dernière déborde sur le mois précédent — elle
    reste « Semaine dernière », pas un groupe de mois."""
    assert groupe_periode(datetime(2026, 11, 28, 8), date(2026, 12, 2)) == "Semaine dernière"


def test_duree_cumulee():
    assert duree_cumulee(194 * 60) == "3 h 14"
    assert duree_cumulee(22 * 60) == "0 h 22"
