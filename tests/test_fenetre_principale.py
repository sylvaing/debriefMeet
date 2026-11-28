from __future__ import annotations

import pytest

from debrief_meet.core.config import Config
from debrief_meet.core.modes import EtatVisuel, MachineEtats, Mode
from debrief_meet.ui.fenetre_principale import (
    PAGE_PREFERENCES,
    PAGE_REUNION,
    FenetrePrincipale,
)


def _config(tmp_path):
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path / "r"))
    return cfg


@pytest.fixture
def machine(qapp):
    return MachineEtats()


@pytest.fixture
def fen(qapp, machine, tmp_path):
    """`FenetrePrincipale` avec arrêt garanti du timer de son `RecordingController`
    interne — `qapp` est partagée entre tous les tests (session pytest-qt) : un
    timer répétitif laissé actif (mode non repassé à IDLE) sur une fenêtre devenue
    non référencée peut tirer plus tard, ailleurs, sur un objet détruit (crash natif,
    cf. recording_controller.py)."""
    fenetre = FenetrePrincipale(machine, _config(tmp_path))
    yield fenetre
    fenetre._recording_controller._timer.stop()


def test_deux_pages_reunion_et_preferences(fen):
    """Dictée et Journal retirés (docs/54 §5) : Réunion + Préférences seulement."""
    assert fen._pages.count() == 2
    assert not hasattr(fen, "_dictee_view") and not hasattr(fen, "_journal_view")


def test_reunion_est_la_page_par_defaut(fen):
    assert fen._pages.currentIndex() == PAGE_REUNION
    assert not fen._barre.en_preferences()


def test_afficher_preferences_change_de_page(fen):
    fen.afficher_preferences()
    assert fen._pages.currentIndex() == PAGE_PREFERENCES
    assert fen._barre.en_preferences()          # barre « ← Réunions » + titre


def test_bouton_prefs_change_de_page(fen):
    fen._bouton_prefs.click()
    assert fen._pages.currentIndex() == PAGE_PREFERENCES


def test_demarrer_reunion_ne_change_pas_de_page(fen, machine):
    """Le bouton Démarrer de la section Réunion appelle machine.toggle_reunion
    directement (câblé dans ReunionView) — la page reste celle où on a cliqué."""
    machine.toggle_reunion()
    assert fen._pages.currentIndex() == PAGE_REUNION


def test_definir_etat_visuel_ne_leve_pas(fen):
    for etat in EtatVisuel:
        fen.definir_etat_visuel(etat)


def test_selectionner_reunion_ouvre_la_page_reunion(fen):
    fen.afficher_preferences()
    fen.selectionner_reunion(None)
    assert fen._pages.currentIndex() == PAGE_REUNION


def test_onglets_navigables_pendant_enregistrement(fen, machine):
    """L'enregistrement est un état global indépendant de la page affichée —
    naviguer ailleurs pendant une capture ne l'interrompt pas (CHANGELOG_v2 §6)."""
    machine.toggle_reunion()
    fen._bouton_prefs.click()
    assert fen._pages.currentIndex() == PAGE_PREFERENCES
    fen._bouton_retour.click()
    assert fen._pages.currentIndex() == PAGE_REUNION
    assert not fen._barre.en_preferences()
    assert machine.mode == Mode.REUNION


# ── Barre du haut (docs/54 §4.1) ─────────────────────────────────────────────

@pytest.mark.parametrize("mode", ["mode_local", "mode_distant"])
def test_plus_aucun_onglet_dans_les_deux_modes(qapp, machine, tmp_path, mode, request):
    """Plus d'onglets : la barre porte le bouton principal et l'engrenage. On constate
    ce qui est réellement présent dans la barre, pas des attributs."""
    from PySide6.QtWidgets import QToolButton

    request.getfixturevalue(mode)
    fenetre = FenetrePrincipale(machine, _config(tmp_path))
    try:
        assert fenetre.findChildren(QToolButton, "navTab") == []
        assert fenetre._bouton_enregistrement.text().strip() == "Démarrer une réunion"
        assert fenetre._pages.count() == 2
        # La pastille « Sur cet ordinateur » ne dit que le mode local.
        assert fenetre._barre.pastille_local.isHidden() == (mode == "mode_distant")
    finally:
        fenetre._recording_controller._timer.stop()


def test_bouton_principal_demarre_puis_arrete_la_reunion(fen, machine):
    """Effet du clic : la machine passe en réunion, le bouton devient « Arrêter ·
    chrono » (rouge) ; un second clic arrête."""
    fen._bouton_enregistrement.click()
    assert machine.mode == Mode.REUNION
    assert "Arrêter" in fen._bouton_enregistrement.text()
    assert "00:00:0" in fen._bouton_enregistrement.text()
    # La ligne « en cours » est en tête de la liste.
    assert fen._reunion_view._modele.info_ligne(0).en_cours
    fen._bouton_enregistrement.click()
    assert machine.mode == Mode.IDLE
    assert fen._bouton_enregistrement.text().strip() == "Démarrer une réunion"


def test_recherche_de_la_barre_filtre_la_liste(qapp, machine, tmp_path):
    from debrief_meet.core.fichiers import definir_titre

    cfg = _config(tmp_path)
    racine = tmp_path / "r"
    for nom, titre in (("2026-11-27_09-30-00", "Point hebdo commerce"),
                       ("2026-11-24_11-00-00", "Comité produit")):
        (racine / nom).mkdir(parents=True)
        md = racine / nom / "transcription.md"
        md.write_text("# x\n\ntexte\n", encoding="utf-8")
        definir_titre(md, titre)
    fenetre = FenetrePrincipale(machine, cfg)
    try:
        vue = fenetre._reunion_view
        assert vue._proxy.rowCount() == 2
        fenetre._barre.recherche.setText("comité")
        assert vue._proxy.rowCount() == 1
        fenetre._barre.recherche.clear()
        assert vue._proxy.rowCount() == 2
    finally:
        fenetre._recording_controller._timer.stop()


def test_logo_porte_l_etat_d_activite(fen):
    """Le logo remplace l'ancienne icône d'état de la barre : rouge pendant
    l'enregistrement, couleur de marque au repos."""
    repos = fen._barre.logo.pixmap().toImage()
    fen.definir_etat_visuel(EtatVisuel.ENREGISTREMENT)
    assert fen._barre.logo.pixmap().toImage() != repos
    fen.definir_etat_visuel(EtatVisuel.REPOS)
    assert fen._barre.logo.pixmap().toImage() == repos


def test_les_pages_restent_atteignables_par_identifiant(qapp, machine, tmp_path):
    """Les constantes PAGE_* sont des identifiants, pas des index de pile :
    `afficher_preferences()` / `afficher_reunion()` passent par `_index_pages`."""
    fenetre = FenetrePrincipale(machine, _config(tmp_path))
    try:
        fenetre.afficher_preferences()
        assert fenetre._pages.currentWidget() is fenetre._preferences_view
        fenetre.afficher_reunion()
        assert fenetre._pages.currentWidget() is fenetre._reunion_view
    finally:
        fenetre._recording_controller._timer.stop()


# ── Liseré de fenêtre sous Wayland (docs/49) ──────────────────────────────────

def test_bordure_dessinee_quand_le_wm_n_en_fournit_pas(qapp, tmp_path, monkeypatch):
    """Sous Wayland, GNOME impose les décorations côté client et le plugin Qt
    `adwaita` ne dessine aucune ombre portée : une fenêtre blanche devient
    indiscernable d'un fond blanc (constaté chez le premier utilisateur Linux). On
    trace donc notre propre liseré, indépendant du plugin de décoration."""
    from debrief_meet.ui import fenetre_principale as mod
    from debrief_meet.ui.theme import C

    monkeypatch.setattr(mod, "_BORDURE_FENETRE", True)
    fenetre = mod.FenetrePrincipale(MachineEtats(), _config(tmp_path))
    feuille = fenetre.centralWidget().styleSheet()

    assert "#fenetreCentre" in feuille, "le sélecteur doit viser le widget central seul"
    assert "border: 1px solid" in feuille
    assert C.CONTOUR_FENETRE in feuille
    # Sans marges, les enfants recouvrent le liseré (cf. test des 4 bords).
    assert fenetre.centralWidget().layout().contentsMargins().left() == 1


def _couleurs_des_bords(fenetre) -> dict[str, str]:
    image = fenetre.centralWidget().grab().toImage()
    h, w = image.height(), image.width()
    return {
        "haut": image.pixelColor(w // 2, 0).name(),
        "bas": image.pixelColor(w // 2, h - 1).name(),
        "gauche": image.pixelColor(0, h // 2).name(),
        "droite": image.pixelColor(w - 1, h // 2).name(),
    }


def test_liseré_visible_sur_les_quatre_bords(qapp, tmp_path, monkeypatch):
    """Vérification par les PIXELS, pas par la feuille de style : la première version
    livrée posait bien un `border:` mais laissait les marges à zéro, si bien que les
    widgets enfants peignaient par-dessus — seul le bord haut survivait, et le défaut
    est revenu tel quel chez l'utilisateur (2026-08-18)."""
    from debrief_meet.ui import fenetre_principale as mod
    from debrief_meet.ui.theme import C

    monkeypatch.setattr(mod, "_BORDURE_FENETRE", True)
    fenetre = mod.FenetrePrincipale(MachineEtats(), _config(tmp_path))
    # `grab()` rend le widget sans l'afficher : surtout PAS de `show()` ici — une
    # fenêtre laissée visible fait entrer un test ultérieur dans une boucle
    # d'événements imbriquée dont il ne ressort pas (suite bloquée > 10 min).
    fenetre.resize(400, 300)

    attendu = C.CONTOUR_FENETRE.lower()
    bords = _couleurs_des_bords(fenetre)
    assert all(v == attendu for v in bords.values()), (
        f"liseré absent ou recouvert sur un bord : {bords} (attendu {attendu} partout)")


def test_liseré_contraste_avec_un_fond_blanc(qapp, tmp_path):
    """Le liseré existe pour distinguer la fenêtre d'un fond blanc : une teinte trop
    proche du blanc ne résoudrait rien (le `C.BORDER` du premier essai était à peine
    perceptible)."""
    from debrief_meet.ui.theme import C

    from PySide6.QtGui import QColor

    contour = QColor(C.CONTOUR_FENETRE)
    assert max(contour.red(), contour.green(), contour.blue()) < 210, (
        f"{C.CONTOUR_FENETRE} est trop clair pour se détacher d'un fond blanc")


def test_pas_de_bordure_la_ou_le_wm_en_dessine_une(qapp, tmp_path, monkeypatch):
    """macOS et Windows dessinent leur propre cadre et leur ombre : un liseré y
    ferait doublon."""
    from debrief_meet.ui import fenetre_principale as mod

    monkeypatch.setattr(mod, "_BORDURE_FENETRE", False)
    fenetre = mod.FenetrePrincipale(MachineEtats(), _config(tmp_path))

    assert fenetre.centralWidget().styleSheet() == ""


def test_verifier_le_micro_ouvre_preferences_transcription(fen):
    """« Vérifier le micro » d'un échec « aucun son » (docs/54 §4.8) : le micro vit dans
    Préférences › Transcription — la page s'ouvre sur cette section."""
    fen._reunion_view.preferences_demandees.emit()
    prefs = fen._preferences_view
    assert fen._pages.currentWidget() is prefs
    assert prefs._nav.currentItem().text() == "Transcription"
