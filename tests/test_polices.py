from __future__ import annotations

import pytest
from PySide6.QtGui import QFontDatabase, QFontMetricsF

from debrief_meet.ui.polices import _FICHIERS, FONT_DIR, MONO, SANS, charger_polices


def test_charger_polices_definit_la_police_par_defaut(qapp):
    charger_polices(qapp)
    assert qapp.font().family() == SANS


def test_charger_polices_enregistre_sans_et_mono(qapp):
    charger_polices(qapp)
    familles = QFontDatabase.families()
    assert SANS in familles
    assert MONO in familles


def test_les_textes_sont_mesures_avec_une_vraie_police(qapp):
    """Sans aucune police, Qt donne à chaque caractère la même largeur carrée : les
    tests de mise en page ne mesureraient plus rien de réel (Windows offscreen)."""
    mesures = QFontMetricsF(qapp.font())
    assert mesures.horizontalAdvance("iiii") < mesures.horizontalAdvance("MMMM")


@pytest.mark.parametrize("nom", _FICHIERS)
def test_fichier_police_present(nom):
    assert (FONT_DIR / nom).exists(), f"Police IBM Plex manquante : {nom}"


def test_charger_polices_tolere_les_fichiers_absents(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("debrief_meet.ui.polices.FONT_DIR", tmp_path)
    charger_polices(qapp)  # ne doit pas lever, juste se rabattre sur une police système
