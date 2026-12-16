"""Tray à 3 états de menu et icône à pastilles (docs/54 §4.12 — chantier 6).

Tests d'EFFET : pour chaque état du menu, les entrées VISIBLES et leur ordre, puis le
déclenchement de chacune et ce qu'il produit réellement (réunion démarrée/arrêtée,
fenêtre affichée, page Préférences, procédure de mise à jour) ; côté icône, la
priorité des états dans l'arbitre, la pastille posée à la fin d'un job puis retirée à
l'ouverture de la réunion (y compris par la VRAIE sélection de la liste, et après un
renommage), et les images RENDUES (pixels), jamais les `QIcon`.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QKeySequence

from debrief_meet.core.config import Config
from debrief_meet.core.modes import EtatVisuel, MachineEtats, Mode
from debrief_meet.ui.arbitre_etat_visuel import ArbitreEtatVisuel
from debrief_meet.ui.etat_icone import icone_wavemark_pour_etat
from debrief_meet.ui.fenetre_principale import PAGE_PREFERENCES, FenetrePrincipale
from debrief_meet.ui.theme import C
from debrief_meet.ui.tray import IconeTray

REPOS = ["Démarrer une réunion", "Ouvrir debriefMeet", "Préférences…", "──", "Quitter"]


def _config(tmp_path):
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path / "r"))
    return cfg


@pytest.fixture
def env(qapp, tmp_path):
    machine = MachineEtats()
    cfg = _config(tmp_path)
    fenetre = FenetrePrincipale(machine, cfg)
    tray = IconeTray(machine, cfg, fenetre_principale=fenetre)
    yield machine, cfg, fenetre, tray
    tray._timer_chrono.stop()
    fenetre._recording_controller._timer.stop()
    if machine.est_actif:
        machine.toggle_reunion()


# ══ Menu : entrées visibles et ordre, par état ═══════════════════════════════════

def test_menu_au_repos(env):
    _, _, _, tray = env
    assert tray.entrees_visibles() == REPOS


def test_menu_mise_a_jour_disponible(env):
    _, _, _, tray = env
    tray.definir_maj_disponible("0.5.1")
    assert tray.entrees_visibles() == [
        "Démarrer une réunion", "Ouvrir debriefMeet", "Préférences…", "──",
        "Installer la mise à jour 0.5.1…", "──", "Quitter",
    ]
    tray.definir_maj_disponible(None)
    assert tray.entrees_visibles() == REPOS


def test_menu_pendant_une_reunion(env):
    machine, _, _, tray = env
    tray.definir_maj_disponible("0.5.1")
    machine.toggle_reunion()
    entrees = tray.entrees_visibles()
    assert entrees[0].startswith("Réunion en cours · 00:00:0")
    assert entrees[1:] == ["Arrêter la réunion", "Ouvrir debriefMeet", "──", "Quitter"]
    # Ni Préférences ni mise à jour pendant l'enregistrement…
    assert not any(e.startswith(("Préférences", "Installer")) for e in entrees)
    # …mais la mise à jour revient à l'arrêt.
    machine.toggle_reunion()
    assert "Installer la mise à jour 0.5.1…" in tray.entrees_visibles()


def test_exporter_le_diagnostic_a_quitte_le_tray_dans_tous_les_etats(env):
    machine, _, _, tray = env
    etats = [tray.entrees_visibles()]
    tray.definir_maj_disponible("0.5.1")
    etats.append(tray.entrees_visibles())
    machine.toggle_reunion()
    etats.append(tray.entrees_visibles())
    assert all("Exporter le diagnostic…" not in e for e in etats)
    assert all("Exporter le diagnostic…" != a.text() for a in tray._menu.actions())


def test_en_tete_non_cliquable_avec_titre_et_chrono(env, tmp_path, monkeypatch):
    machine, _, _, tray = env
    dossier = tmp_path / "r" / "2026-11-28_09-30-00_Comite-de-direction"
    dossier.mkdir(parents=True)
    md = dossier / "transcription.md"
    md.write_text("# Comité de direction\n", encoding="utf-8")
    monkeypatch.setattr(machine, "elapsed_seconds", lambda: 23 * 60 + 41)
    machine.toggle_reunion()
    tray._sur_reunion_demarree(md)

    en_tete = tray.action_visible("Comité de direction")
    assert en_tete.text() == "Comité de direction · 00:23:41"
    assert not en_tete.isEnabled()
    # Le chrono avance au tick, sans relire le fichier.
    monkeypatch.setattr(machine, "elapsed_seconds", lambda: 23 * 60 + 42)
    tray._timer_chrono.timeout.emit()
    assert en_tete.text() == "Comité de direction · 00:23:42"


def test_en_tete_titre_par_defaut_et_suit_le_renommage(env, tmp_path):
    machine, _, _, tray = env
    dossier = tmp_path / "r" / "2026-11-28_09-30-00"
    dossier.mkdir(parents=True)
    md = dossier / "transcription.md"
    md.write_text("# Réunion — 2026-11-28 09:30\n", encoding="utf-8")
    machine.toggle_reunion()
    tray._sur_reunion_demarree(md)
    assert tray.entrees_visibles()[0].startswith("Réunion du 28 nov. 09:30 · ")
    # Renommé (association BlueMind) : retrouvé par son préfixe à l'ouverture du menu.
    nouveau = dossier.rename(dossier.with_name("2026-11-28_09-30-00_Point-projet"))
    (nouveau / "transcription.md").write_text("# Point projet\n", encoding="utf-8")
    tray._menu.aboutToShow.emit()
    assert tray.entrees_visibles()[0].startswith("Point projet · ")


def test_raccourci_reel_affiche_sur_demarrer_et_arreter(env):
    machine, cfg, _, tray = env
    attendu = QKeySequence.fromString(cfg.get("raccourci_reunion"))
    assert not attendu.isEmpty()
    assert tray.action_visible("Démarrer une réunion").shortcut() == attendu
    cfg.set("raccourci_reunion", "Ctrl+Shift+M")
    tray.rafraichir_raccourcis()
    machine.toggle_reunion()
    assert tray.action_visible("Arrêter la réunion").shortcut() == QKeySequence("Ctrl+Shift+M")


def test_action_par_defaut_suit_l_etat(env):
    machine, _, _, tray = env
    assert tray._menu.defaultAction().text() == "Démarrer une réunion"
    machine.toggle_reunion()
    assert tray._menu.defaultAction().text() == "Arrêter la réunion"


# ══ Menu : déclenchement ═════════════════════════════════════════════════════════

def test_demarrer_puis_arreter_par_le_menu(env):
    machine, _, _, tray = env
    tray.action_visible("Démarrer une réunion").trigger()
    assert machine.mode is Mode.REUNION
    tray.action_visible("Arrêter la réunion").trigger()
    assert machine.mode is Mode.IDLE


def test_demarrer_ne_bascule_jamais_une_reunion_en_cours(env):
    """Action restée déclenchable par un hôte externe : elle ne doit pas ARRÊTER."""
    machine, _, _, tray = env
    machine.toggle_reunion()
    tray._action_demarrer.trigger()
    assert machine.mode is Mode.REUNION


def test_ouvrir_debriefmeet_affiche_la_fenetre(env):
    _, _, fenetre, tray = env
    tray.action_visible("Ouvrir debriefMeet").trigger()
    assert fenetre.isVisible()


def test_preferences_ouvre_la_page_preferences(env):
    _, _, fenetre, tray = env
    tray.action_visible("Préférences…").trigger()
    assert fenetre.isVisible()
    assert fenetre._pages.currentIndex() == fenetre._index_pages[PAGE_PREFERENCES]


def test_installer_la_mise_a_jour_lance_la_procedure(env):
    _, _, fenetre, tray = env
    tray.definir_maj_disponible("0.5.1")
    recus = []
    tray.maj_demandee.connect(lambda: recus.append(True))
    tray.action_visible("Installer la mise à jour").trigger()
    assert recus == [True] and fenetre.isVisible()


def test_brancher_relie_l_entree_de_mise_a_jour_au_verificateur(env, monkeypatch):
    """De bout en bout avec `maj_actions.brancher` : l'entrée apparaît avec la
    version vue, son clic passe par `gerer_clic_maj` (même procédure que le badge),
    et une vérification sans nouveauté la retire."""
    from debrief_meet.core.verificateur_maj import VerificateurMaj
    from debrief_meet.ui import maj_actions

    _, cfg, fenetre, tray = env
    verif = VerificateurMaj(cfg)
    clics = []
    monkeypatch.setattr(maj_actions, "gerer_clic_maj", lambda f, v: clics.append((f, v)))

    class _App:
        def quit(self):
            pass
    maj_actions.brancher(fenetre, tray, verif, _App())
    verif.maj_disponible.emit("0.5.1", "https://x")
    tray.action_visible("Installer la mise à jour 0.5.1…").trigger()
    assert clics == [(fenetre, verif)]
    verif.verification_terminee.emit(None)
    assert tray.entrees_visibles() == REPOS


@pytest.mark.parametrize("linux", [True, False])
def test_quitter_reste_en_fin_de_menu_dans_les_trois_etats(qapp, tmp_path, monkeypatch, linux):
    """Contrainte du 2026-08-24 conservée : sous Linux « Quitter » est une `QAction`
    simple, ailleurs le widget rouge — et c'est la même action dans chaque état."""
    from PySide6.QtWidgets import QWidgetAction

    from debrief_meet.ui import tray as mod

    monkeypatch.setattr(mod, "_LINUX", linux)
    machine = MachineEtats()
    fenetre = FenetrePrincipale(machine, _config(tmp_path))
    tray = IconeTray(machine, _config(tmp_path), fenetre_principale=fenetre)
    try:
        for preparer in (lambda: None, lambda: tray.definir_maj_disponible("1.0"),
                         machine.toggle_reunion):
            preparer()
            assert tray.entrees_visibles()[-1] == "Quitter"
            action = tray.action_visible("Quitter")
            assert action is tray._action_quitter
            assert isinstance(action, QWidgetAction) is (not linux)
        assert (tray.contextMenu() is tray._menu) is linux
    finally:
        tray._timer_chrono.stop()
        fenetre._recording_controller._timer.stop()
        machine.toggle_reunion()


# ══ Arbitre : ensembles « à voir » / « en échec », priorité ══════════════════════

class FauxOrchestrateur(QObject):
    etat_visuel_change = Signal(object)


class FauxGestionnaire(QObject):
    demarre = Signal(object)
    termine = Signal(object, object)
    echoue = Signal(object, str)


def _md(nom="2026-11-28_09-30-00"):
    return Path("/reunions") / nom / "transcription.md"


def _arbitre(est_affichee=None):
    arbitre = ArbitreEtatVisuel(delai_flash_ms=0, est_affichee=est_affichee)
    orch, g = FauxOrchestrateur(), FauxGestionnaire()
    arbitre.suivre_orchestrateur(orch)
    arbitre.suivre_gestionnaire(g, "g")
    emis: list[EtatVisuel] = []
    arbitre.etat_change.connect(emis.append)
    return arbitre, orch, g, emis


def test_pastille_a_voir_posee_a_la_fin_puis_retiree_a_l_ouverture(qapp):
    arbitre, _, g, emis = _arbitre()
    g.demarre.emit(_md())
    g.termine.emit(_md(), _md())
    qapp.processEvents()
    assert emis[-1] is EtatVisuel.RESULTAT_A_VOIR
    assert arbitre.reunions_a_voir() == {"2026-11-28_09-30-00"}
    arbitre.reunion_ouverte(_md())
    assert emis[-1] is EtatVisuel.REPOS and not arbitre.reunions_a_voir()


def test_ouvrir_une_autre_reunion_ne_retire_pas_la_pastille(qapp):
    arbitre, _, g, emis = _arbitre()
    g.termine.emit(_md(), _md())
    qapp.processEvents()
    arbitre.reunion_ouverte(_md("2026-11-27_14-00-00"))
    assert emis[-1] is EtatVisuel.RESULTAT_A_VOIR


def test_pastille_retiree_meme_apres_un_renommage(qapp):
    """Clé = identité horodatée : l'association BlueMind renomme le dossier entre la
    fin du job et l'ouverture, la pastille tombe quand même."""
    arbitre, _, g, emis = _arbitre()
    g.termine.emit(_md(), _md())
    g.echoue.emit(_md("2026-11-27_14-00-00"), "boum")
    qapp.processEvents()
    arbitre.reunion_ouverte(_md("2026-11-28_09-30-00_Comite-de-direction"))
    arbitre.reunion_ouverte(_md("2026-11-27_14-00-00_Point-projet"))
    assert emis[-1] is EtatVisuel.REPOS


def test_erreur_prioritaire_sur_a_voir(qapp):
    arbitre, _, g, emis = _arbitre()
    g.termine.emit(_md("2026-11-28_09-30-00"), None)
    g.echoue.emit(_md("2026-11-27_14-00-00"), "boum")
    qapp.processEvents()
    assert emis[-1] is EtatVisuel.ERREUR
    arbitre.reunion_ouverte(_md("2026-11-27_14-00-00"))       # la réunion en échec
    assert emis[-1] is EtatVisuel.RESULTAT_A_VOIR             # le bleu réapparaît


def test_priorite_enregistrement_traitement_erreur_a_voir_repos(qapp):
    arbitre, orch, g, emis = _arbitre()
    g.termine.emit(_md("2026-11-28_09-30-00"), None)
    g.echoue.emit(_md("2026-11-27_14-00-00"), "boum")
    qapp.processEvents()
    g.demarre.emit(_md("2026-11-26_10-00-00"))
    assert emis[-1] is EtatVisuel.TRANSCRIPTION              # Traitement › Erreur
    orch.etat_visuel_change.emit(EtatVisuel.ENREGISTREMENT)
    assert emis[-1] is EtatVisuel.ENREGISTREMENT             # Enregistrement › tout
    orch.etat_visuel_change.emit(EtatVisuel.REPOS)
    assert emis[-1] is EtatVisuel.TRANSCRIPTION              # les pastilles attendent
    g.echoue.emit(_md("2026-11-26_10-00-00"), "boum")
    assert emis[-1] is EtatVisuel.ERREUR


def test_flash_vert_avant_la_pastille(qapp):
    _, _, g, emis = _arbitre()
    g.demarre.emit(_md())
    g.termine.emit(_md(), None)
    assert emis[-1] is EtatVisuel.TERMINE                    # flash d'abord
    qapp.processEvents()
    assert emis[-1] is EtatVisuel.RESULTAT_A_VOIR


def test_relancer_le_traitement_efface_l_echec(qapp):
    arbitre, _, g, emis = _arbitre()
    g.echoue.emit(_md(), "boum")
    g.demarre.emit(_md())
    assert not arbitre.reunions_en_echec()
    g.termine.emit(_md(), None)
    qapp.processEvents()
    assert emis[-1] is EtatVisuel.RESULTAT_A_VOIR


def test_succes_efface_un_echec_precedent(qapp):
    arbitre, _, g, _ = _arbitre()
    g.echoue.emit(_md(), "boum")
    g.termine.emit(_md(), None)
    assert not arbitre.reunions_en_echec()


def test_reunion_deja_sous_les_yeux_pas_de_pastille(qapp):
    """L'utilisateur regarde la réunion quand le job finit : il voit le résultat (ou
    le bandeau d'échec) — une pastille resterait jusqu'à une re-sélection absurde."""
    _, _, g, emis = _arbitre(est_affichee=lambda md: md.parent.name.startswith("2026-11-28"))
    g.termine.emit(_md(), None)
    g.echoue.emit(_md(), "boum")
    qapp.processEvents()
    assert emis[-1] is EtatVisuel.REPOS


def test_ligne_en_cours_sentinelle_ignoree(qapp):
    """`Path()` (ligne « en cours ») n'est pas une réunion : rien à mémoriser."""
    arbitre, _, g, _ = _arbitre()
    g.termine.emit(Path(), None)
    assert not arbitre.reunions_a_voir()


def test_selection_reelle_dans_la_liste_retire_la_pastille(qapp, tmp_path):
    """De bout en bout : la VRAIE sélection d'une ligne de `ReunionView`, relayée par
    `FenetrePrincipale.reunion_ouverte` (câblage de `__main__`), vide la pastille."""
    from tests.test_reunion_view import _reunion_avec_audio, _selectionner_md

    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path))
    md = _reunion_avec_audio(tmp_path, "2026-11-28_09-30-00")
    autre = _reunion_avec_audio(tmp_path, "2026-11-27_14-00-00")
    machine = MachineEtats()
    fenetre = FenetrePrincipale(machine, cfg)
    try:
        arbitre, _, g, emis = _arbitre()
        fenetre.reunion_ouverte.connect(arbitre.reunion_ouverte)
        g.termine.emit(md, None)
        qapp.processEvents()
        vue = fenetre._reunion_view
        vue.recharger()
        _selectionner_md(vue, autre)
        assert emis[-1] is EtatVisuel.RESULTAT_A_VOIR
        _selectionner_md(vue, md)
        assert emis[-1] is EtatVisuel.REPOS
    finally:
        fenetre._recording_controller._timer.stop()


def test_montre_reunion_exige_fenetre_active_et_reunion_affichee(qapp, tmp_path):
    from tests.test_reunion_view import _reunion_avec_audio, _selectionner_md

    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path))
    md = _reunion_avec_audio(tmp_path, "2026-11-28_09-30-00")
    fenetre = FenetrePrincipale(MachineEtats(), cfg)
    try:
        vue = fenetre._reunion_view
        vue.recharger()
        _selectionner_md(vue, md)
        assert fenetre.montre_reunion(md) is False            # fenêtre cachée
        fenetre.show()
        fenetre.activateWindow()
        qapp.processEvents()
        if not fenetre.isActiveWindow():
            pytest.skip("plateforme offscreen sans fenêtre active")
        renomme = md.parent.with_name("2026-11-28_09-30-00_Titre") / "transcription.md"
        assert fenetre.montre_reunion(renomme) is True        # même identité
        fenetre.afficher_preferences()
        assert fenetre.montre_reunion(md) is False
    finally:
        fenetre._recording_controller._timer.stop()
        fenetre.hide()


# ══ Icônes rendues ═══════════════════════════════════════════════════════════════

def _image(etat, barre_sombre):
    return icone_wavemark_pour_etat(etat, 22, barre_sombre=barre_sombre).pixmap(22, 22).toImage()


def _pixel_pastille(image) -> QColor:
    from debrief_meet.ui.wavemark import PASTILLE_CENTRE
    w = image.width()
    cx, cy = PASTILLE_CENTRE
    return image.pixelColor(int(cx / 100 * w), int(cy / 100 * w))


def _proche(c: QColor, hex_attendu: str, tol: int = 40) -> bool:
    a = QColor(hex_attendu)
    return (c.alpha() > 200 and abs(c.red() - a.red()) <= tol
            and abs(c.green() - a.green()) <= tol and abs(c.blue() - a.blue()) <= tol)


@pytest.mark.parametrize("barre_sombre", [False, True])
@pytest.mark.parametrize("etat, couleur", [
    (EtatVisuel.RESULTAT_A_VOIR, C.TRAY_PASTILLE_A_VOIR),
    (EtatVisuel.ERREUR, C.TRAY_PASTILLE_ERREUR),
])
def test_pastille_de_la_bonne_couleur_sur_l_icone_de_repos(qapp, etat, couleur, barre_sombre):
    image = _image(etat, barre_sombre)
    assert _proche(_pixel_pastille(image), couleur)
    assert _pixel_pastille(_image(EtatVisuel.REPOS, barre_sombre)).alpha() < 200 or \
        not _proche(_pixel_pastille(_image(EtatVisuel.REPOS, barre_sombre)), couleur)


@pytest.mark.parametrize("barre_sombre", [False, True])
def test_hors_pastille_l_icone_est_celle_du_repos(qapp, barre_sombre):
    """Moitié basse (loin de la pastille) identique au pixel près au repos de la même
    barre — blanc sur le bandeau sombre GNOME, gris ardoise ailleurs."""
    repos = _image(EtatVisuel.REPOS, barre_sombre)
    for etat in (EtatVisuel.RESULTAT_A_VOIR, EtatVisuel.ERREUR):
        img = _image(etat, barre_sombre)
        h = img.height()
        for y in range(h // 2, h):
            for x in range(img.width()):
                assert img.pixelColor(x, y) == repos.pixelColor(x, y), (etat, x, y)


def test_anneau_transparent_autour_de_la_pastille(qapp):
    """Le disque est détouré par un anneau TRANSPARENT (lisible sur toute barre) : le
    coin du contour, opaque au repos, est effacé sous l'anneau. Rendu à 100 px pour
    que l'anneau fasse plusieurs pixels de large."""
    import math

    from debrief_meet.ui.wavemark import PASTILLE_ANNEAU, PASTILLE_CENTRE, PASTILLE_RAYON
    cx, cy = PASTILLE_CENTRE
    for sombre in (False, True):
        repos = icone_wavemark_pour_etat(EtatVisuel.REPOS, 100, barre_sombre=sombre) \
            .pixmap(100, 100).toImage()
        img = icone_wavemark_pour_etat(EtatVisuel.RESULTAT_A_VOIR, 100, barre_sombre=sombre) \
            .pixmap(100, 100).toImage()
        efface = 0
        for y in range(100):
            for x in range(100):
                d = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
                if PASTILLE_RAYON + 1.5 <= d <= PASTILLE_RAYON + PASTILLE_ANNEAU - 1.5:
                    assert img.pixelColor(x, y).alpha() == 0, (sombre, x, y)
                    efface += repos.pixelColor(x, y).alpha() > 200
        assert efface > 5, "l'anneau ne recoupe pas le contour : il ne détoure rien"


def test_template_seulement_au_repos_sans_pastille(qapp):
    assert icone_wavemark_pour_etat(EtatVisuel.REPOS, barre_sombre=False).isMask() is True
    for etat in (EtatVisuel.RESULTAT_A_VOIR, EtatVisuel.ERREUR):
        for sombre in (False, True):
            assert icone_wavemark_pour_etat(etat, barre_sombre=sombre).isMask() is False


def test_les_sept_rendus_sont_distincts(qapp):
    rendus = {
        "repos": _image(EtatVisuel.REPOS, False),
        "repos_linux": _image(EtatVisuel.REPOS, True),
        "enregistrement": _image(EtatVisuel.ENREGISTREMENT, False),
        "traitement": _image(EtatVisuel.TRANSCRIPTION, False),
        "termine": _image(EtatVisuel.TERMINE, False),
        "a_voir": _image(EtatVisuel.RESULTAT_A_VOIR, False),
        "erreur": _image(EtatVisuel.ERREUR, False),
    }
    noms = list(rendus)
    for i, a in enumerate(noms):
        for b in noms[i + 1:]:
            assert rendus[a] != rendus[b], (a, b)


def test_le_tray_affiche_l_image_de_l_etat_arbitre(env):
    """Câblage réel : l'état reçu par le tray devient son icône (image comparée)."""
    _, _, _, tray = env
    for etat in (EtatVisuel.RESULTAT_A_VOIR, EtatVisuel.ERREUR, EtatVisuel.REPOS):
        tray.definir_etat_visuel(etat)
        assert tray.icon().pixmap(22, 22).toImage() == \
            icone_wavemark_pour_etat(etat).pixmap(22, 22).toImage()


# ══ Contour de l'icône à pastille selon la barre réelle (macOS) ══════════════════

@pytest.fixture
def env_barre(qapp, tmp_path):
    barre = {"sombre": True}
    machine = MachineEtats()
    cfg = _config(tmp_path)
    fenetre = FenetrePrincipale(machine, cfg)
    tray = IconeTray(machine, cfg, fenetre_principale=fenetre,
                     lire_barre_sombre=lambda: barre["sombre"])
    yield barre, tray
    tray._timer_barre.stop()
    tray._timer_chrono.stop()
    fenetre._recording_controller._timer.stop()


def _image_tray(tray):
    return tray.icon().pixmap(22, 22).toImage()


@pytest.mark.parametrize("etat", [EtatVisuel.RESULTAT_A_VOIR, EtatVisuel.ERREUR])
def test_contour_de_la_pastille_suit_la_barre(env_barre, etat):
    barre, tray = env_barre
    tray.definir_etat_visuel(etat)
    assert _image_tray(tray) == _image(etat, True)
    barre["sombre"] = False                    # le fond d'écran change, pastille affichée
    tray._timer_barre.timeout.emit()
    assert _image_tray(tray) == _image(etat, False)
    assert _image(etat, True) != _image(etat, False)


def test_barre_illisible_garde_la_couleur_de_la_plateforme(env_barre):
    barre, tray = env_barre
    barre["sombre"] = None
    tray.definir_etat_visuel(EtatVisuel.RESULTAT_A_VOIR)
    assert _image_tray(tray) == _image(EtatVisuel.RESULTAT_A_VOIR, None)


def test_au_repos_icone_par_defaut_et_aucune_relecture(env_barre):
    """Sans pastille, macOS reteint le template : la barre lue ne doit pas s'en mêler."""
    _, tray = env_barre
    tray.definir_etat_visuel(EtatVisuel.RESULTAT_A_VOIR)
    assert tray._timer_barre.isActive()
    tray.definir_etat_visuel(EtatVisuel.REPOS)
    assert not tray._timer_barre.isActive()
    assert _image_tray(tray) == _image(EtatVisuel.REPOS, None)
    assert tray.icon().isMask() is icone_wavemark_pour_etat(EtatVisuel.REPOS).isMask()
