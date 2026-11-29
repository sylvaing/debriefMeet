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
    assert volet.vide.titre.text() == "Tout a son compte-rendu"


# ── États vides (docs/54 §4.10, maquettes `EtatsVides`, `RechercheVide`) ────────

def test_aucune_reunion_remplace_filtres_aide_et_liste(qapp, tmp_path):
    modele = CaptureModel(tmp_path)
    modele.recharger()
    volet = ListeReunions(modele)
    assert volet.aucune_reunion()
    assert not volet.aucune.isHidden()
    assert volet.aucune.titre.text() == "Aucune réunion pour l'instant"
    assert volet.filtres.isHidden() and volet.aide.isHidden() and volet.vue.isHidden()
    assert volet.vide.isHidden()


def test_premiere_reunion_en_cours_quitte_l_etat_vide(qapp, tmp_path):
    """Le premier enregistrement fait apparaître la ligne « En cours » : la liste
    revient, sans attendre de rechargement."""
    modele = CaptureModel(tmp_path)
    modele.recharger()
    volet = ListeReunions(modele)
    modele.definir_ligne_en_cours(True, 5)
    assert not volet.aucune_reunion()
    assert volet.aucune.isHidden() and not volet.vue.isHidden()


def test_recherche_sans_resultat_puis_effacer(qapp, tmp_path):
    volet, _ = _volet(tmp_path)
    effacements = []
    volet.effacement_recherche_demande.connect(lambda: effacements.append(True))
    volet.definir_recherche("  portail client ")
    assert volet.vue.isHidden() and not volet.vide.isHidden()
    assert volet.vide.titre.text() == "Aucune réunion ne contient « portail client »"
    assert volet.vide.texte.text() == "La recherche porte sur les titres des réunions."
    assert volet.vide.icone.isHidden()
    assert volet.vide.bouton.text() == "Effacer la recherche"
    assert not volet.filtres.isHidden()                 # filtres toujours là
    volet.vide.bouton.click()
    assert effacements == [True]                        # la fenêtre vide le champ
    assert volet.proxy.texte() == "" and volet.proxy.rowCount() == 3
    assert volet.vide.isHidden() and not volet.vue.isHidden()


def test_filtre_vide_voir_toutes_les_reunions(qapp, tmp_path):
    _reunion(tmp_path, "2026-11-27_09-30-00", "Point", cr=True)
    modele = CaptureModel(tmp_path)
    modele.recharger()
    volet = ListeReunions(modele)
    volet.filtres.puces["sans_cr"].click()
    assert volet.vide.texte.text() == "Aucune réunion ne reste à traiter."
    assert volet.vide.bouton.text() == "Voir toutes les réunions"
    assert not volet.vide.icone.isHidden()
    volet.vide.bouton.click()
    assert volet.filtres.filtre() == "toutes"
    assert volet.filtres.puces["toutes"].isChecked()
    assert volet.proxy.rowCount() == 1 and not volet.vue.isHidden()


def test_filtre_non_associees_vide(qapp, tmp_path):
    from debrief_meet.core.bluemind.association import Association, ecrire
    md = _reunion(tmp_path, "2026-11-27_09-30-00", "Point")
    ecrire(md, Association(event_uid="e", cal_uid="c", titre="Point",
                           debut="2026-11-27T09:30:00", invites=[]))
    modele = CaptureModel(tmp_path)
    modele.recharger()
    volet = ListeReunions(modele)
    volet.filtres.choisir("non_associees")
    assert volet.vide.titre.text() == "Toutes les réunions sont associées"
    volet.vide.bouton.click()
    assert volet.filtres.filtre() == "toutes" and volet.proxy.rowCount() == 1


def test_rendu_des_lignes_sans_exception(qapp, tmp_path):
    volet, modele = _volet(tmp_path)
    modele.definir_ligne_en_cours(True, 65)
    image = volet.grab().toImage()
    assert not image.isNull()


# ── Les 3 puces de filtre tiennent dans le volet (test réel du 2026-11-29) ───────
# « Non associées 113 » sortait du volet : la 3ᵉ puce était rognée à gauche. Mesuré
# avec la police et la feuille de style réelles, à 4 chiffres (pire cas plausible).

def test_les_trois_puces_tiennent_dans_le_volet_a_4_chiffres(qapp):
    from debrief_meet.ui import liste_reunions as L
    from debrief_meet.ui import theme
    from debrief_meet.ui.polices import charger_polices
    charger_polices(qapp)
    theme.charger_theme(qapp)
    barre = L.BarreFiltres()
    for puce in barre.puces.values():
        puce.definir_compte(1888)
        puce.ensurePolished()
    lay = barre.layout()
    marges = lay.contentsMargins()
    dispo = (L.LARGEUR_VOLET - marges.left() - marges.right()
             - lay.spacing() * (len(barre.puces) - 1))
    largeur = sum(p.sizeHint().width() for p in barre.puces.values())
    assert largeur <= dispo, f"puces {largeur} px > volet {dispo} px"


def test_libelle_et_infobulle_du_filtre_a_associer(qapp):
    from debrief_meet.ui import liste_reunions as L
    puce = L.BarreFiltres().puces[L.FILTRE_NON_ASSOCIEES]
    puce.definir_compte(12)
    assert puce.text() == "À associer 12"
    assert "BlueMind" in puce.toolTip()
