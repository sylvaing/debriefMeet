"""Barre du haut (docs/54 §4.1) — bouton « Démarrer une réunion » / « Arrêter ·
HH:MM:SS », recherche, engrenage et retour « ← Réunions ». Porte les tests d'effet de
l'ancienne `CaptureActionBar` (retour visuel immédiat au clic)."""
from __future__ import annotations

from debrief_meet.core.modes import Mode
from debrief_meet.ui.barre_haut import LIBELLE_DEMARRER, BarreHaut, BoutonEnregistrement
from debrief_meet.ui.chrono import formater_chrono
from debrief_meet.ui.dates_fr import formater_chrono_long


def test_formater_chrono():
    assert formater_chrono(0) == "00:00"
    assert formater_chrono(125) == "02:05"
    assert formater_chrono(3661) == "61:01"


def test_formater_chrono_long():
    assert formater_chrono_long(0) == "00:00:00"
    assert formater_chrono_long(23 * 60 + 41) == "00:23:41"
    assert formater_chrono_long(3 * 3600 + 5) == "03:00:05"


def test_repos_demarrer_une_reunion(qapp):
    bouton = BoutonEnregistrement()
    bouton.definir_etat(Mode.IDLE)
    assert bouton.isEnabled()
    assert bouton.text().strip() == LIBELLE_DEMARRER


def test_enregistrement_arreter_avec_chrono(qapp):
    bouton = BoutonEnregistrement()
    bouton.definir_etat(Mode.REUNION, secondes=23 * 60 + 41)
    assert "Arrêter" in bouton.text()
    assert "00:23:41" in bouton.text()


def test_clic_emet_demande_bascule(qapp, qtbot):
    bouton = BoutonEnregistrement()
    with qtbot.waitSignal(bouton.demande_bascule, timeout=1000):
        bouton.click()


def test_clic_demarrage_affiche_l_etat_intermediaire_pendant_la_bascule(qapp):
    bouton = BoutonEnregistrement()
    vu = {}

    def _pendant():
        vu["texte"] = bouton.text()
        vu["actif"] = bouton.isEnabled()
        bouton.definir_etat(Mode.REUNION, secondes=0)   # le contrôleur réapplique l'état réel

    bouton.demande_bascule.connect(_pendant)
    bouton.click()
    assert vu["texte"] == " Démarrage…"
    assert vu["actif"] is False
    assert "Arrêter" in bouton.text()
    assert bouton.isEnabled()


def test_clic_arret_affiche_l_etat_intermediaire(qapp):
    bouton = BoutonEnregistrement()
    bouton.definir_etat(Mode.REUNION, secondes=12)
    vu = {}
    bouton.demande_bascule.connect(lambda: vu.setdefault("texte", bouton.text()))
    bouton.click()
    assert vu["texte"] == " Arrêt…"


def test_clic_refuse_restaure_l_etat_precedent(qapp):
    """Bascule sans effet (aucun mode_change) : retour de « Démarrage… » au repos."""
    bouton = BoutonEnregistrement()
    bouton.click()
    assert bouton.text().strip() == LIBELLE_DEMARRER
    assert bouton.isEnabled()


def test_recherche_emet_le_texte(qapp, qtbot):
    barre = BarreHaut()
    assert barre.recherche.placeholderText() == "Rechercher une réunion…"
    with qtbot.waitSignal(barre.recherche_change, timeout=1000) as bloqueur:
        barre.recherche.setText("devis")
    assert bloqueur.args == ["devis"]


def test_pastille_local_seulement_en_mode_local(qapp):
    local, distant = BarreHaut(local=True), BarreHaut(local=False)
    assert not local.pastille_local.isHidden()
    assert local.pastille_local.text() == "Sur cet ordinateur"
    assert distant.pastille_local.isHidden()


def test_engrenage_et_retour_emettent(qapp, qtbot):
    barre = BarreHaut()
    with qtbot.waitSignal(barre.preferences_demandees, timeout=1000):
        barre.bouton_prefs.click()
    barre.afficher_preferences(True)
    assert barre.en_preferences()
    with qtbot.waitSignal(barre.retour_demande, timeout=1000):
        barre.bouton_retour.click()
