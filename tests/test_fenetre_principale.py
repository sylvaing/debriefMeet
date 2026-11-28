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
    assert fen._nav_reunion.isChecked()


def test_afficher_preferences_change_de_page(fen):
    fen.afficher_preferences()
    assert fen._pages.currentIndex() == PAGE_PREFERENCES
    assert fen._bouton_prefs.isChecked()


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
    fen._nav_reunion.click()
    assert fen._pages.currentIndex() == PAGE_REUNION
    assert machine.mode == Mode.REUNION


# ── Barre de navigation : onglet Réunion seul (docs/54 §5) ─────────────────────

@pytest.mark.parametrize("mode", ["mode_local", "mode_distant"])
def test_seul_onglet_reunion_dans_les_deux_modes(qapp, machine, tmp_path, mode, request):
    """Plus d'onglet Dictée ni Journal, y compris en mode local où ils existaient.
    On constate les onglets réellement présents dans la barre, pas des attributs."""
    from PySide6.QtWidgets import QToolButton

    request.getfixturevalue(mode)
    fenetre = FenetrePrincipale(machine, _config(tmp_path))
    try:
        onglets = [b.text() for b in fenetre.findChildren(QToolButton, "navTab")]
        assert onglets == ["Réunion"]
        assert fenetre._pages.count() == 2
    finally:
        fenetre._recording_controller._timer.stop()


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
