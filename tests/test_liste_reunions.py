"""Volet liste (docs/54 §4.2) : délégué peint, en-têtes de groupe non cliquables,
filtre et recherche du proxy."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QPoint

from debrief_meet.core.fichiers import chemin_cr_mistral, definir_titre
from debrief_meet.ui.capture_model import CaptureModel
from debrief_meet.ui.liste_reunions import ListeReunions


def _reunion(dossier, nom, titre=None, cr=False):
    (dossier / nom).mkdir(parents=True)
    md = dossier / nom / "transcription.md"
    md.write_text(f"# Réunion — {nom[:10]} {nom[11:13]}:{nom[14:16]}\n\ntexte\n", encoding="utf-8")
    if titre:
        definir_titre(md, titre)
    if cr:
        chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")
    return md


def _volet(tmp_path):
    _reunion(tmp_path, "2026-11-27_09-30-00", "Point hebdo commerce", cr=True)
    _reunion(tmp_path, "2026-11-26_14-00-00")
    _reunion(tmp_path, "2026-11-20_09-00-00", "Atelier partenaires")
    modele = CaptureModel(tmp_path)
    modele.definir_aujourdhui(date(2026, 11, 28))
    modele.recharger()
    volet = ListeReunions(modele)
    volet.resize(372, 600)
    return volet, modele


def test_groupes_et_en_tete_seulement_sur_la_premiere_ligne_du_groupe(qapp, tmp_path):
    volet, _ = _volet(tmp_path)
    vue = volet.vue
    hauteurs = [vue.sizeHintForIndex(volet.proxy.index(r, 0)).height() for r in range(3)]
    # Ligne 0 : en-tête « Cette semaine » ; ligne 1 : même groupe ; ligne 2 : nouveau groupe.
    assert hauteurs[0] > hauteurs[1] < hauteurs[2]


def test_la_zone_d_en_tete_n_est_pas_une_zone_de_selection(qapp, tmp_path):
    """L'en-tête de groupe est peint DANS la première ligne du groupe : un clic dessus
    ne doit pas sélectionner la réunion. (Les clics simulés ne sélectionnent pas sur
    une vue jamais montrée, et `show()` est proscrit dans la suite : on vérifie la
    zone que `mousePressEvent` écarte.)"""
    volet, _ = _volet(tmp_path)
    vue = volet.vue
    vue.resize(372, 500)          # widget non montré : le layout ne dimensionne pas la vue
    vue.doItemsLayout()
    premiere = vue.visualRect(volet.proxy.index(0, 0))
    seconde = vue.visualRect(volet.proxy.index(1, 0))
    assert vue._dans_entete(QPoint(40, premiere.top() + 5))
    assert not vue._dans_entete(QPoint(40, premiere.bottom() - 10))
    assert not vue._dans_entete(QPoint(40, seconde.top() + 5))     # pas d'en-tête : même groupe


def test_recherche_sur_le_titre_affiche(qapp, tmp_path):
    volet, _ = _volet(tmp_path)
    volet.proxy.definir_texte("réunion du 26")       # titre par défaut, pas le H1
    assert volet.proxy.rowCount() == 1
    volet.proxy.definir_texte("ATELIER")
    assert volet.proxy.rowCount() == 1
    volet.proxy.definir_texte("")
    assert volet.proxy.rowCount() == 3


def test_filtre_sans_cr_vide_affiche_le_message(qapp, tmp_path):
    _reunion(tmp_path, "2026-11-27_09-30-00", "Point", cr=True)
    modele = CaptureModel(tmp_path)
    modele.recharger()
    volet = ListeReunions(modele)
    volet.filtres.choisir("sans_cr")
    assert volet.proxy.rowCount() == 0
    assert not volet.vide.isHidden()
    assert "tout a son compte-rendu" in volet.vide.text()


def test_rendu_des_lignes_sans_exception(qapp, tmp_path):
    volet, modele = _volet(tmp_path)
    modele.definir_ligne_en_cours(True, 65)
    image = volet.grab().toImage()
    assert not image.isNull()
