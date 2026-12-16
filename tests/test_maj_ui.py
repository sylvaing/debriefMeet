"""docs/53 §3 et docs/54 §4.13 (chantier 7) — UI de la mise à jour : badge de la
barre dans chaque état, popover ancré sous lui et EFFET de chacun de ses boutons
(téléchargement, échec, « Redémarrer maintenant », « À la fermeture » qui déclenche le
passage de main au Quitter et pas avant, Linux, réunion en cours), notification tray
(gardée par `notifications`, différée hors IDLE) et section Préférences."""
from __future__ import annotations

import shlex

import pytest

from debrief_meet import __version__
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from debrief_meet.core import mise_a_jour as maj
from debrief_meet.core.config import Config
from debrief_meet.core.mise_a_jour import Fichier, Manifeste
from debrief_meet.core.modes import MachineEtats, Mode
from debrief_meet.core.verificateur_maj import VerificateurMaj
from debrief_meet.ui import maj_actions, popover_maj
from debrief_meet.ui.fenetre_principale import FenetrePrincipale
from debrief_meet.ui.popover_maj import EtatMaj
from debrief_meet.ui.preferences_view import PreferencesView
from debrief_meet.ui.theme import C
from debrief_meet.ui.tray import IconeTray


def _config(tmp_path):
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path / "r"))
    return cfg


@pytest.fixture
def machine(qapp):
    return MachineEtats()


@pytest.fixture
def fen(qapp, machine, tmp_path):
    fenetre = FenetrePrincipale(machine, _config(tmp_path))
    yield fenetre
    fenetre._recording_controller._timer.stop()


# ── Badge de la barre (docs/54 §4.13) ────────────────────────────────────────

def _couleur_fond(badge) -> QColor:
    """Couleur RENDUE à l'intérieur du badge (milieu, juste sous le contour)."""
    image = badge.grab().toImage()
    return image.pixelColor(image.width() // 2, image.height() // 2 - 12)


def test_badge_cache_par_defaut(fen):
    assert not fen.maj_badge_visible()
    assert fen._label_version.text() == __version__


@pytest.mark.parametrize("etat, attendu, fond, actif", [
    (EtatMaj.DISPONIBLE, "Mise à jour 0.5.1", C.ACCENT_SOFT, True),
    (EtatMaj.TELECHARGEMENT, "Téléchargement 44 %", C.ACCENT_SOFT, True),
    (EtatMaj.PRET, "Redémarrer pour mettre à jour", C.SUCCESS_BG, True),
    (EtatMaj.ECHEC, "Mise à jour impossible", C.DANGER_BG, True),
    (EtatMaj.REUNION, "0.5.1 après la réunion", C.SUNKEN, False),
])
def test_badge_libelle_couleur_et_activite_par_etat(fen, etat, attendu, fond, actif):
    badge = fen.badge_maj
    badge.definir_etat(etat, "0.5.1", 44)
    assert fen.maj_badge_visible()
    assert badge.text().strip() == attendu
    assert badge.isEnabled() is actif
    assert _couleur_fond(badge).name().upper() == QColor(fond).name().upper()
    badge.definir_etat(EtatMaj.CACHE)
    assert not fen.maj_badge_visible()


def test_badge_est_un_bouton_style(fen):
    """Même leçon que les boutons anonymes des assistants (2026-09-02) : un badge
    sans nom de style se peindrait comme du texte, indiscernable d'un libellé."""
    fen.badge_maj.definir_etat(EtatMaj.DISPONIBLE, "0.5.1")
    assert fen.badge_maj.objectName() == "majBadge"
    assert not fen.badge_maj.icon().isNull()


def test_clic_sur_le_badge_emet_maj_cliquee(fen, qtbot):
    fen.badge_maj.definir_etat(EtatMaj.DISPONIBLE, "0.5.1")
    with qtbot.waitSignal(fen.maj_cliquee, timeout=1000):
        fen.badge_maj.click()

# ── Tray ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def tray(qapp, machine, fen, tmp_path):
    return IconeTray(machine, fen._preferences_view._config, fenetre_principale=fen)


def _messages(monkeypatch, tray):
    recus = []
    monkeypatch.setattr(tray, "showMessage", lambda *a, **k: recus.append(a))
    return recus


def test_notification_maj_emise_et_routee_vers_la_fenetre(tray, fen, monkeypatch):
    recus = _messages(monkeypatch, tray)
    tray.notifier_maj_disponible("0.9.0", "https://x")
    assert len(recus) == 1 and "0.9.0" in recus[0][1]
    assert tray._derniere_notif[0] == "maj"
    fen.hide()
    tray._on_notification_cliquee()
    assert fen.isVisible()


def test_notification_maj_gardee_par_notifications(tray, monkeypatch):
    recus = _messages(monkeypatch, tray)
    tray._config.set("notifications", False)
    tray.notifier_maj_disponible("0.9.0")
    assert recus == [] and tray._derniere_notif is None


def test_notification_maj_differee_pendant_un_enregistrement(tray, machine, monkeypatch):
    recus = _messages(monkeypatch, tray)
    assert machine.toggle_reunion() and machine.mode is Mode.REUNION
    tray.notifier_maj_disponible("0.9.0", "https://x")
    assert recus == [], "jamais de notification en réunion"
    assert tray._maj_en_attente == ("0.9.0", "https://x")
    assert machine.toggle_reunion() and machine.mode is Mode.IDLE
    assert len(recus) == 1 and "0.9.0" in recus[0][1]
    assert tray._maj_en_attente is None


# ── Préférences › Général ────────────────────────────────────────────────────

class _FauxVerificateur(VerificateurMaj):
    def __init__(self, config):
        super().__init__(config)
        self.appels = 0
        self.reponse = True

    def verifier(self) -> bool:
        self.appels += 1
        return self.reponse


def test_preferences_case_opt_out_ecrit_la_config(qapp, tmp_path):
    cfg = _config(tmp_path)
    vue = PreferencesView(cfg)
    assert vue._check_maj.isChecked()
    vue._check_maj.setChecked(False)
    assert cfg.get("maj_verifier_auto") is False
    assert "false" in (tmp_path / "config.json").read_text().replace(" ", "")


def test_preferences_sans_verificateur_bouton_inactif(qapp, tmp_path):
    vue = PreferencesView(_config(tmp_path))
    assert not vue._btn_maj.isEnabled()
    assert __version__ in vue._label_maj_statut.text()


def test_preferences_verifier_maintenant_trois_sorties(qapp, tmp_path):
    cfg = _config(tmp_path)
    verif = _FauxVerificateur(cfg)
    vue = PreferencesView(cfg, verificateur_maj=verif)
    vue._btn_maj.click()
    assert verif.appels == 1 and "en cours" in vue._label_maj_statut.text()
    verif.verification_terminee.emit(None)
    assert vue._label_maj_statut.text() == f"✓ À jour ({__version__})"
    verif.verification_terminee.emit("0.9.0")
    assert "0.9.0" in vue._label_maj_statut.text() and "badge" in vue._label_maj_statut.text()
    verif.verification_echouee.emit("DNS")
    assert vue._label_maj_statut.text() == "Échec : DNS"
    verif.reponse = False
    vue._btn_maj.click()
    assert "déjà en cours" in vue._label_maj_statut.text()


def test_cinq_sections_toujours(qapp, tmp_path):
    vue = PreferencesView(_config(tmp_path))
    assert vue._pages.count() == 5


# ── Contrôleur : popover, boutons, états (maj_actions) ──────────────────────

FICHIER_DEB = Fichier(nom="debriefmeet_0.5.1_amd64.deb", url="https://x/deb", sha256="0" * 64, taille=1)
MANIFESTE = Manifeste(version="0.5.1", tag="v0.5.1", date="2026-11-28", notes_url="https://x/notes",
                      fichiers={"windows": FICHIER_DEB, "macos": FICHIER_DEB, "linux": FICHIER_DEB})


class _Verif:
    """Double minimal de VerificateurMaj (méthodes appelées par le contrôleur)."""
    def __init__(self, tmp_path, version="0.5.1", occupe=False, issue="lance"):
        self._version, self.occupe, self.issue = version, occupe, issue
        self.fichier = tmp_path / "debriefMeet-0.5.1.zip"
        self.pret = False
        self.appels = []

    def version_disponible(self):
        return self._version

    def est_occupe(self):
        return self.occupe

    def notes_url(self):
        return "https://x/notes"

    def manifeste(self):
        return MANIFESTE

    def fichier_pret(self):
        return self.fichier if self.pret else None

    def telecharger_et_installer(self):
        self.appels.append("telecharger")
        return self.issue


class _App:
    """Jamais `qapp.quit` patché sur l'instance : ça masquerait la méthode de classe
    pour les autres tests."""
    def __init__(self):
        self.quitte = 0

    def quit(self):
        self.quitte += 1


@pytest.fixture
def urls(monkeypatch):
    ouvertes: list[str] = []
    monkeypatch.setattr(maj_actions.QDesktopServices, "openUrl", lambda u: ouvertes.append(u.toString()))
    return ouvertes


@pytest.fixture
def installable(monkeypatch):
    monkeypatch.setattr(maj, "installation_possible", lambda: True)
    monkeypatch.setattr(maj_actions, "est_linux", lambda: False)


@pytest.fixture(autouse=True)
def _drapeau_baisse(monkeypatch):
    monkeypatch.setattr(maj, "_fichier_demande", None)
    monkeypatch.setattr(maj, "_relancer_apres", True)


@pytest.fixture
def ctx(fen, machine, tmp_path, installable, urls):
    """Fenêtre affichée (géométrie réelle du badge) + contrôleur + double du vérificateur."""
    fen.resize(1280, 800)
    fen.show()
    verif, app = _Verif(tmp_path), _App()
    ctrl = maj_actions.ControleurMaj(fen, verif, app, machine)
    ctrl.definir_version("0.5.1")
    yield ctrl, verif, app
    ctrl.popover.fermer()
    fen.hide()
    if machine.est_actif:
        machine.toggle_reunion()


def _pret(ctrl, verif):
    """Amène le contrôleur à « prête à installer » par le vrai chemin des boutons."""
    ctrl.ouvrir_popover()
    ctrl.popover.boutons[popover_maj.TELECHARGER].click()
    verif.pret = True
    ctrl.sur_telechargement_termine(verif.fichier)


def _textes(popover) -> list[str]:
    return [lab.text() for lab in popover.findChildren(QLabel) if lab.isVisibleTo(popover)]


def test_clic_badge_ouvre_le_popover_ancre_sous_le_badge_puis_le_referme(ctx, fen, qapp):
    ctrl, _, _ = ctx
    fen.badge_maj.click()                                     # vrai clic, via maj_cliquee ?
    assert maj_actions.controleur(fen) is ctrl
    ctrl.popover.fermer()
    assert maj_actions.gerer_clic_maj(fen, None) == "ouvert"
    assert maj_actions.gerer_clic_maj(fen, None) == "ferme"   # 2e clic : bascule
    assert not ctrl.popover.est_ouvert()
    assert maj_actions.gerer_clic_maj(fen, None) == "ouvert"
    qapp.processEvents()
    pop, badge = ctrl.popover, fen.badge_maj
    assert pop.isVisible() and pop.parentWidget() is fen, "un widget de la fenêtre, pas une fenêtre"
    assert not pop.isWindow()
    bas_droite = badge.mapTo(fen, QPoint(badge.width(), badge.height()))
    assert pop.geometry().right() + 1 == bas_droite.x()          # bords droits alignés
    assert pop.y() == bas_droite.y() + popover_maj.ECART_BADGE    # 12 px sous le badge
    assert pop.libelles_boutons() == [popover_maj.PLUS_TARD, popover_maj.TELECHARGER]


def test_clic_badge_perime_le_retire(ctx, fen):
    ctrl, verif, _ = ctx
    verif._version = ""
    assert ctrl.clic_badge() == "aucune"
    assert not fen.maj_badge_visible() and not ctrl.popover.est_ouvert()


def test_clic_hors_du_popover_et_echap_le_referment(ctx, fen):
    ctrl, _, _ = ctx
    ctrl.ouvrir_popover()
    QTest.mouseClick(fen._barre.recherche, Qt.MouseButton.LeftButton)
    assert not ctrl.popover.est_ouvert()
    ctrl.ouvrir_popover()
    QTest.mouseClick(ctrl.popover, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    assert ctrl.popover.est_ouvert(), "un clic DANS la carte la laisse ouverte"
    QTest.keyClick(fen, Qt.Key.Key_Escape)
    assert not ctrl.popover.est_ouvert()


def test_popover_disponible_versions_et_notes(ctx, urls):
    ctrl, _, _ = ctx
    ctrl.ouvrir_popover()
    textes = _textes(ctrl.popover)
    assert "debriefMeet 0.5.1 est disponible" in textes
    assert f"Vous utilisez la {__version__}. Vos réunions et réglages sont conservés." in textes
    ctrl.popover.boutons[popover_maj.NOTES].click()
    assert urls == ["https://x/notes"], "le manifeste ne porte que l'URL des notes"


def test_plus_tard_referme_sans_rien_lancer(ctx, fen):
    ctrl, verif, _ = ctx
    ctrl.ouvrir_popover()
    ctrl.popover.boutons[popover_maj.PLUS_TARD].click()
    assert not ctrl.popover.est_ouvert()
    assert verif.appels == [] and fen.badge_maj.text().strip() == "Mise à jour 0.5.1"


def test_telecharger_et_installer_puis_progression(ctx, fen):
    ctrl, verif, app = ctx
    ctrl.ouvrir_popover()
    ctrl.popover.boutons[popover_maj.TELECHARGER].click()
    assert verif.appels == ["telecharger"]
    assert fen.badge_maj.text().strip() == "Téléchargement 0 %"
    assert ctrl.popover.est_ouvert() and ctrl.popover.jauge.value() == 0
    ctrl.sur_progression(44)
    assert fen.badge_maj.text().strip() == "Téléchargement 44 %"
    assert ctrl.popover.jauge.value() == 44
    assert any("44 % — la signature est vérifiée à la fin" in t for t in _textes(ctrl.popover))
    assert app.quitte == 0 and not maj.est_demande()


def test_telecharger_pendant_un_traitement_affiche_une_note(ctx, fen):
    ctrl, verif, _ = ctx
    verif.issue = "occupe"
    ctrl.ouvrir_popover()
    ctrl.popover.boutons[popover_maj.TELECHARGER].click()
    assert fen.badge_maj.text().strip() == "Mise à jour 0.5.1"
    assert maj_actions.NOTE_OCCUPE_TELECHARGER in _textes(ctrl.popover)


def test_fin_du_telechargement_propose_les_deux_choix_sans_rien_installer(ctx, fen):
    ctrl, verif, app = ctx
    _pret(ctrl, verif)
    assert fen.badge_maj.text().strip() == "Redémarrer pour mettre à jour"
    assert _couleur_fond(fen.badge_maj).name().upper() == QColor(C.SUCCESS_BG).name().upper()
    assert ctrl.popover.libelles_boutons() == [popover_maj.A_LA_FERMETURE, popover_maj.REDEMARRER]
    assert app.quitte == 0 and not maj.est_demande(), "rien sans un choix"


def test_redemarrer_maintenant_programme_l_installeur_et_quitte(ctx):
    ctrl, verif, app = ctx
    _pret(ctrl, verif)
    ctrl.popover.boutons[popover_maj.REDEMARRER].click()
    assert app.quitte == 1
    assert maj.est_demande() and maj._fichier_demande == verif.fichier and maj.relance_demandee()


def test_redemarrer_maintenant_refuse_pendant_un_traitement(ctx):
    ctrl, verif, app = ctx
    _pret(ctrl, verif)
    verif.occupe = True
    ctrl.popover.boutons[popover_maj.REDEMARRER].click()
    assert app.quitte == 0 and not maj.est_demande()
    assert ctrl.popover.est_ouvert()
    assert maj_actions.NOTE_OCCUPE_REDEMARRER in _textes(ctrl.popover)


@pytest.fixture
def handoff_macos(monkeypatch, tmp_path):
    """`appliquer()` réel, plateforme macOS simulée, lancement du script espionné."""
    monkeypatch.setattr(maj, "dossier_telechargements", lambda: tmp_path / "cache")
    monkeypatch.setattr(maj.sys, "platform", "darwin")
    monkeypatch.setattr(maj.sys, "executable", "/Applications/debriefMeet.app/Contents/MacOS/debriefMeet")
    lances: list = []
    monkeypatch.setattr(maj.subprocess, "Popen", lambda *a, **k: lances.append(a[0]))
    return lances


def test_a_la_fermeture_declenche_le_handoff_au_quitter_et_pas_avant(ctx, fen, machine, handoff_macos,
                                                                     tmp_path, monkeypatch):
    from debrief_meet import __main__ as principal
    from debrief_meet.ui import tray as mod_tray

    ctrl, verif, app = ctx
    quitte: list[bool] = []
    monkeypatch.setattr(mod_tray.QApplication, "quit", lambda *a: quitte.append(True))
    tray = IconeTray(machine, fen._preferences_view._config, fenetre_principale=fen)
    _pret(ctrl, verif)
    ctrl.popover.boutons[popover_maj.A_LA_FERMETURE].click()
    # Pas avant : l'app continue, rien n'est lancé, la carte se referme.
    assert app.quitte == 0 and quitte == [] and handoff_macos == []
    assert not ctrl.popover.est_ouvert()
    assert maj.est_demande() and not maj.relance_demandee()
    assert fen.badge_maj.text().strip() == "Redémarrer pour mettre à jour"
    ctrl.ouvrir_popover()
    assert not ctrl.popover.boutons[popover_maj.A_LA_FERMETURE].isEnabled()
    assert "Elle sera installée quand vous quitterez debriefMeet." in _textes(ctrl.popover)
    # Au Quitter normal (menu du tray), puis au retour de `app.exec()` :
    tray.quitter()
    assert quitte == [True]
    assert principal.passer_la_main_apres_exec() == "maj"
    assert handoff_macos == [["/bin/sh", str(tmp_path / "cache" / "installer.sh")]]
    script = (tmp_path / "cache" / "installer.sh").read_text()
    assert f"ZIP={shlex.quote(str(verif.fichier))}" in script
    assert 'open "$APP"' not in script, "l'utilisateur a quitté : pas de relance"
    tray._timer_chrono.stop()


def test_redemarrer_maintenant_relance_apres_le_handoff(ctx, handoff_macos, tmp_path):
    from debrief_meet import __main__ as principal

    ctrl, verif, app = ctx
    _pret(ctrl, verif)
    ctrl.popover.boutons[popover_maj.REDEMARRER].click()
    assert app.quitte == 1
    assert principal.passer_la_main_apres_exec() == "maj"
    assert 'open "$APP"' in (tmp_path / "cache" / "installer.sh").read_text()


def test_a_la_fermeture_puis_redemarrage_de_mode_relance_quand_meme(
        ctx, handoff_macos, tmp_path, monkeypatch):
    """« À la fermeture » choisi, puis « Redémarrer maintenant » dans Préférences ›
    Transcription (changement de mode, docs/45) : l'installeur part AVEC relance —
    la relance demandée était perdue (corrections après revue, point 11)."""
    from debrief_meet import __main__ as principal
    from debrief_meet.core import redemarrage

    monkeypatch.setattr(redemarrage, "_demande", False)
    relances = []
    monkeypatch.setattr(redemarrage, "relancer", lambda: relances.append(True))
    ctrl, verif, _ = ctx
    _pret(ctrl, verif)
    ctrl.popover.boutons[popover_maj.A_LA_FERMETURE].click()
    redemarrage.demander()
    assert principal.passer_la_main_apres_exec() == "maj"
    assert 'open "$APP"' in (tmp_path / "cache" / "installer.sh").read_text()
    assert relances == []      # un seul lanceur : l'installeur relance lui-même


def test_sans_choix_le_quitter_n_installe_rien(ctx, handoff_macos, monkeypatch):
    from debrief_meet import __main__ as principal
    from debrief_meet.core import redemarrage

    monkeypatch.setattr(redemarrage, "est_demande", lambda: False)
    ctrl, verif, _ = ctx
    _pret(ctrl, verif)
    ctrl.popover.fermer()
    assert principal.passer_la_main_apres_exec() == ""
    assert handoff_macos == []


def test_nouvelle_version_annule_un_a_la_fermeture_perime(ctx, fen):
    ctrl, verif, _ = ctx
    _pret(ctrl, verif)
    ctrl.popover.boutons[popover_maj.A_LA_FERMETURE].click()
    assert maj.est_demande()
    ctrl.definir_version("0.5.2")
    assert not maj.est_demande(), "ne jamais installer une version dépassée à la fermeture"
    assert fen.badge_maj.text().strip() == "Mise à jour 0.5.2"


def test_echec_badge_rouge_reessayer_et_site(ctx, fen, urls):
    ctrl, verif, app = ctx
    ctrl.ouvrir_popover()
    ctrl.popover.boutons[popover_maj.TELECHARGER].click()
    ctrl.sur_telechargement_echoue("SHA256 invalide")
    assert fen.badge_maj.text().strip() == "Mise à jour impossible"
    assert _couleur_fond(fen.badge_maj).name().upper() == QColor(C.DANGER_BG).name().upper()
    assert ctrl.popover.libelles_boutons() == [popover_maj.DEPUIS_LE_SITE, popover_maj.REESSAYER]
    assert any(f"debriefMeet {__version__} fonctionne normalement" in t for t in _textes(ctrl.popover))
    assert not maj.est_demande() and app.quitte == 0, "l'app installée n'est pas touchée"
    ctrl.popover.boutons[popover_maj.DEPUIS_LE_SITE].click()
    assert urls == ["https://x/notes"]
    ctrl.ouvrir_popover()
    ctrl.popover.boutons[popover_maj.REESSAYER].click()
    assert verif.appels == ["telecharger", "telecharger"]
    assert fen.badge_maj.text().strip() == "Téléchargement 0 %"


def test_linux_commande_apt_et_page_de_telechargement(ctx, urls, monkeypatch):
    ctrl, verif, _ = ctx
    monkeypatch.setattr(maj, "installation_possible", lambda: False)
    monkeypatch.setattr(maj_actions, "est_linux", lambda: True)
    ctrl.ouvrir_popover()
    pop = ctrl.popover
    assert pop.commande.text() == "sudo apt install ./debriefmeet_0.5.1_amd64.deb"
    assert pop.commande.isReadOnly()
    assert pop.libelles_boutons() == [popover_maj.PLUS_TARD, popover_maj.PAGE_TELECHARGEMENT]
    pop.boutons[popover_maj.PAGE_TELECHARGEMENT].click()
    assert urls == ["https://x/notes"] and verif.appels == []


def test_installation_impossible_hors_linux_renvoie_a_la_page(ctx, monkeypatch, urls):
    ctrl, verif, _ = ctx
    monkeypatch.setattr(maj, "installation_possible", lambda: False)
    ctrl.ouvrir_popover()
    assert ctrl.popover.commande is None
    assert ctrl.popover.libelles_boutons() == [popover_maj.PLUS_TARD, popover_maj.PAGE_TELECHARGEMENT]
    assert ctrl.installer() == "manuel" and urls == ["https://x/notes"] and verif.appels == []


@pytest.mark.parametrize("amener", ["disponible", "pret", "echec"])
def test_pendant_une_reunion_badge_inactif_puis_retour(ctx, fen, machine, amener):
    ctrl, verif, _ = ctx
    if amener == "pret":
        _pret(ctrl, verif)
    elif amener == "echec":
        ctrl.sur_telechargement_echoue("x")
    avant = fen.badge_maj.text()
    ctrl.ouvrir_popover()
    assert machine.toggle_reunion() and machine.mode is Mode.REUNION
    assert fen.badge_maj.text().strip() == "0.5.1 après la réunion"
    assert not fen.badge_maj.isEnabled()
    assert not ctrl.popover.est_ouvert(), "rien n'interrompt l'enregistrement"
    assert ctrl.clic_badge() == "reunion" and not ctrl.popover.est_ouvert()
    assert machine.toggle_reunion() and machine.mode is Mode.IDLE
    assert fen.badge_maj.text() == avant and fen.badge_maj.isEnabled()


def test_telechargement_deja_parti_garde_sa_jauge_en_reunion(ctx, fen, machine):
    ctrl, _, _ = ctx
    ctrl.installer()
    ctrl.sur_progression(30)
    assert machine.toggle_reunion()
    assert fen.badge_maj.text().strip() == "Téléchargement 30 %"


# ── Câblage de bout en bout (brancher) ───────────────────────────────────────

def test_brancher_pose_le_badge_depuis_la_config_et_suit_le_verificateur(
        machine, fen, tray, installable, tmp_path):
    cfg = fen._preferences_view._config
    cfg.set("maj_version_disponible", "999.0.0")
    verif = VerificateurMaj(cfg)
    app = _App()
    ctrl = maj_actions.brancher(fen, tray, verif, app, machine=machine)
    fen.show()
    assert fen.badge_maj.text().strip() == "Mise à jour 999.0.0"
    fen.badge_maj.click()                                  # vrai clic → popover
    assert ctrl.popover.est_ouvert()
    verif.telechargement_progresse.emit(77)
    assert fen.badge_maj.text().strip() == "Téléchargement 77 %"
    verif.telechargement_termine.emit(tmp_path / "x.zip")
    assert fen.badge_maj.text().strip() == "Redémarrer pour mettre à jour"
    assert app.quitte == 0, "la fin du téléchargement ne ferme plus l'app"
    verif.telechargement_echoue.emit("réseau")
    assert fen.badge_maj.text().strip() == "Mise à jour impossible"
    verif.verification_terminee.emit(None)
    assert not fen.maj_badge_visible() and not ctrl.popover.est_ouvert()
    fen.hide()


def test_entree_du_tray_ouvre_le_popover_sur_la_page_reunions(machine, fen, tray, installable):
    cfg = fen._preferences_view._config
    verif = VerificateurMaj(cfg)
    ctrl = maj_actions.brancher(fen, tray, verif, _App(), machine=machine)
    cfg.set("maj_version_disponible", "999.0.0")     # ce que fait la vraie vérification
    verif.maj_disponible.emit("999.0.0", "https://x")
    fen.afficher_preferences()
    tray.action_visible("Installer la mise à jour 999.0.0…").trigger()
    assert fen.isVisible() and not fen._barre.en_preferences()
    assert ctrl.popover.est_ouvert()
    tray.action_visible("Installer la mise à jour 999.0.0…").trigger()
    assert ctrl.popover.est_ouvert(), "l'entrée du tray ouvre toujours, ne bascule pas"
    fen.afficher_preferences()
    assert not ctrl.popover.est_ouvert(), "badge masqué : la carte ne reste pas en l'air"
    fen.hide()
