"""Notifications natives à boutons (docs/55).

Tests d'EFFET : un faux adaptateur natif capture chaque notification publiée et son
rappel ; « cliquer » un bouton = appeler ce rappel avec l'identifiant du bouton, comme
le fait l'adaptateur réel sur le thread Qt. On vérifie l'action réellement déclenchée
(machine à états, presse-papiers, fenêtre, gestionnaire CR, installeur), jamais le
seul libellé — cf. les items de menu morts du 2026-08-24, verts sur leur libellé."""
from __future__ import annotations

import threading
import time

import pytest

from debrief_meet.core import mise_a_jour as maj
from debrief_meet.core.config import Config
from debrief_meet.core.fichiers import chemin_cr_mistral, definir_titre, renommer_dossier_reunion
from debrief_meet.core.modes import MachineEtats, Mode
from debrief_meet.core.verificateur_maj import VerificateurMaj
from debrief_meet.platform.interfaces import ACTION_DEFAUT, NotificationsSysteme
from debrief_meet.ui import maj_actions
from debrief_meet.ui import tray as mod_tray
from debrief_meet.ui.fenetre_principale import FenetrePrincipale
from debrief_meet.ui.tray import IconeTray
from tests.fakes.adapters import PressePapiersFake
from tests.test_reunion_view import FauxGestionnaireCRMistral, _reunion_avec_audio


class FauxNatif(NotificationsSysteme):
    def __init__(self, dispo=True, accepte=True):
        self.dispo, self.accepte = dispo, accepte
        self.jeux = None
        self.publiees: list = []          # (notif, sur_action, sur_echec)

    def demarrer(self, jeux_actions):
        self.jeux = list(jeux_actions)

    def disponible(self):
        return self.dispo

    def publier(self, notif, sur_action, sur_echec=None):
        if not self.accepte:
            return False
        self.publiees.append((notif, sur_action, sur_echec))
        return True

    @property
    def derniere(self):
        return self.publiees[-1][0]

    def cliquer(self, identifiant):
        self.publiees[-1][1](identifiant)

    def echouer(self):
        self.publiees[-1][2]()


class FauxOrch:
    def __init__(self):
        self.pre_associes = []

    def definir_evenement_pre_associe(self, evt):
        self.pre_associes.append(evt)


@pytest.fixture
def machine(qapp):
    return MachineEtats()


@pytest.fixture
def env(qapp, machine, tmp_path, monkeypatch):
    """Vraie fenêtre principale + vrai tray, adaptateurs et gestionnaires simulés."""
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path))
    cfg.set("notifications", True)
    cfg.set("mistral_confidentialite_acceptee", True)   # pas de dialogue de 1ᵉʳ envoi
    pp = PressePapiersFake()
    gcr = FauxGestionnaireCRMistral()
    fen = FenetrePrincipale(machine, cfg, presse_papiers=pp, gestionnaire_cr_mistral=gcr)
    natif = FauxNatif()
    orch = FauxOrch()
    tray = IconeTray(machine, cfg, fenetre_principale=fen, orch_reunion=orch,
                     gestionnaire_cr_mistral=gcr, notifications=natif)
    messages: list = []
    monkeypatch.setattr(tray, "showMessage", lambda *a, **k: messages.append(a))

    class Env:
        pass
    e = Env()
    e.cfg, e.pp, e.gcr, e.fen, e.natif, e.orch, e.tray, e.messages = (
        cfg, pp, gcr, fen, natif, orch, tray, messages)
    e.machine = machine
    yield e
    if machine.mode is not Mode.IDLE:
        machine.toggle_reunion()
    fen._recording_controller._timer.stop()
    fen.hide()


def _md(tmp_path, nom="2026-01-01_10-00-00_point-projet", avec_cr=False):
    md = _reunion_avec_audio(tmp_path, nom=nom)
    definir_titre(md, "Point projet")
    if avec_cr:
        chemin_cr_mistral(md).write_text("**Décisions** : on livre.", encoding="utf-8")
    return md


def _evt(debut_dans_s=120, invites=()):
    from debrief_meet.core.bluemind.store import Evenement
    debut_ms = int((time.time() + debut_dans_s) * 1000)
    return Evenement(uid="e1", cal_uid="cal", debut_ms=debut_ms, fin_ms=debut_ms + 3_600_000,
                     journee_entiere=False, titre="Comité de direction", lieu="",
                     organisateur={"nom": "Alix", "email": "alix@ex.com"},
                     invites=list(invites))


def _libelles(notif):
    return [a.libelle for a in notif.actions]


# ── Démarrage de l'adaptateur ───────────────────────────────────────────────────

def test_les_jeux_de_boutons_sont_declares_au_demarrage(env):
    assert env.natif.jeux == mod_tray.JEUX_ACTIONS


def test_tout_jeu_publie_a_ete_declare(env, tmp_path, monkeypatch):
    """Un jeu publié sans avoir été déclaré sortirait sans bouton à sa 1ʳᵉ
    apparition (catégorie macOS enregistrée trop tard, docs/55 §3.3)."""
    monkeypatch.setattr(maj, "installation_possible", lambda: True)
    md = _md(tmp_path, avec_cr=True)
    env.tray.notifier_reunion_due(_evt())
    env.gcr.termine.emit(md, chemin_cr_mistral(md))
    env.gcr.transcription_terminee.emit(md, md)
    env.tray.notifier_micro_muet("Le micro est peut-être coupé.")
    env.tray.notifier_maj_disponible("0.5.1")
    publies = {n.actions for n, _, _ in env.natif.publiees if n.actions}
    assert len(publies) == 4
    assert publies <= set(env.natif.jeux)


# ── Rappel BlueMind ─────────────────────────────────────────────────────────────

def test_rappel_textes_de_la_maquette(env):
    invites = [{"nom": "Bastien", "email": "b@ex.com"}, {"nom": "Alix", "email": "alix@ex.com"}]
    env.tray.notifier_reunion_due(_evt(invites=invites))
    n = env.natif.derniere
    assert n.titre == "Comité de direction — dans 5 min"
    assert n.texte == "2 participants. La réunion sera associée automatiquement."
    assert _libelles(n) == ["Démarrer l'enregistrement", "Ignorer"]
    assert env.messages == [], "natif disponible : pas de showMessage en double"


def test_rappel_bouton_demarrer_lance_l_enregistrement_pre_associe(env):
    evt = _evt()
    env.tray.notifier_reunion_due(evt)
    env.natif.cliquer("demarrer")
    assert env.machine.mode is Mode.REUNION
    assert env.orch.pre_associes == [evt]


def test_rappel_bouton_ignorer_ne_demarre_rien(env):
    env.tray.notifier_reunion_due(_evt())
    env.natif.cliquer("ignorer")
    assert env.machine.mode is Mode.IDLE
    assert env.orch.pre_associes == [] and not env.fen.isVisible()


def test_rappel_bouton_demarrer_expire_ne_demarre_plus(env):
    env.tray.notifier_reunion_due(_evt(debut_dans_s=-700))   # début + 10 min dépassé
    env.natif.cliquer("demarrer")
    assert env.machine.mode is Mode.IDLE
    assert env.fen.isVisible(), "expirée : on ouvre l'app au lieu d'enregistrer"


def test_rappel_clic_sur_le_corps_demarre_comme_avant(env):
    env.tray.notifier_reunion_due(_evt())
    env.natif.cliquer(ACTION_DEFAUT)
    assert env.machine.mode is Mode.REUNION


# ── Compte-rendu prêt ───────────────────────────────────────────────────────────

def test_cr_pret_textes_et_boutons(env, tmp_path):
    md = _md(tmp_path, avec_cr=True)
    env.gcr.termine.emit(md, chemin_cr_mistral(md))
    n = env.natif.derniere
    assert n.titre == "Compte-rendu prêt"
    assert n.texte.startswith("Point projet · ") and "cliquez" not in n.texte
    assert _libelles(n) == ["Copier le CR", "Ouvrir"]


def test_cr_pret_bouton_copier_copie_le_cr_mis_en_forme_sans_ouvrir(env, tmp_path):
    md = _md(tmp_path, avec_cr=True)
    env.gcr.termine.emit(md, chemin_cr_mistral(md))
    env.natif.cliquer("copier_cr")
    assert env.pp.historique == ["**Décisions** : on livre."]
    assert "<b>Décisions</b>" in env.pp.historique_html[-1] or "<strong>" in env.pp.historique_html[-1]
    assert not env.fen.isVisible()


def test_cr_pret_copier_apres_renommage_du_dossier(env, tmp_path):
    """Le dossier est renommé entre la notification et le clic (association
    BlueMind, titre — docs/43 §16) : le bouton retrouve la réunion."""
    md = _md(tmp_path, avec_cr=True)
    env.gcr.termine.emit(md, chemin_cr_mistral(md))
    nouveau = renommer_dossier_reunion(md, "Comité de direction")
    assert nouveau != md and not md.exists()
    env.natif.cliquer("copier_cr")
    assert env.pp.historique == ["**Décisions** : on livre."]


def test_cr_pret_bouton_ouvrir_montre_la_reunion(env, tmp_path):
    md = _md(tmp_path, avec_cr=True)
    env.gcr.termine.emit(md, chemin_cr_mistral(md))
    env.natif.cliquer("ouvrir")
    assert env.fen.isVisible()
    assert env.fen._reunion_view.reunion_affichee() == md


# ── Transcription terminée ──────────────────────────────────────────────────────

def test_transcription_terminee_bouton_generer_lance_le_cr(env, tmp_path):
    md = _md(tmp_path)
    env.gcr.transcription_terminee.emit(md, md)
    n = env.natif.derniere
    assert n.titre == "Transcription terminée" and n.texte.startswith("Point projet")
    assert _libelles(n) == ["Générer le CR"]
    env.natif.cliquer("generer_cr")
    assert env.gcr.lances == [md]
    assert env.fen.isVisible() and env.fen._reunion_view.reunion_affichee() == md


def test_transcription_terminee_sans_mistral_pas_de_bouton(env, tmp_path):
    md = _md(tmp_path)
    env.gcr._dispo = False
    env.gcr.transcription_terminee.emit(md, md)
    assert env.natif.derniere.actions == ()


def test_echec_jamais_de_bouton(env, tmp_path):
    md = _md(tmp_path)
    env.tray.notifier_fin_reunion(md, mod_tray.TITRE_TRANSCRIPTION_ECHOUEE, echec=True)
    assert env.natif.derniere.actions == ()


# ── Aucun son capté ─────────────────────────────────────────────────────────────

def test_aucun_son_sans_bouton_et_clic_ouvre_l_app(env):
    env.tray.notifier_micro_muet("Le micro est peut-être coupé ou débranché.")
    n = env.natif.derniere
    assert n.titre == "Aucun son capté" and n.actions == ()
    env.natif.cliquer(ACTION_DEFAUT)
    assert env.fen.isVisible()


# ── Mise à jour disponible ──────────────────────────────────────────────────────

@pytest.fixture
def verif(env, monkeypatch):
    monkeypatch.setattr(maj, "installation_possible", lambda: True)
    monkeypatch.setattr(maj_actions, "est_linux", lambda: False)
    v = VerificateurMaj(env.cfg)
    appels: list = []
    monkeypatch.setattr(v, "telecharger_et_installer", lambda: appels.append(1) or "lance")
    maj_actions.brancher(env.fen, env.tray, v, object(), machine=env.machine)
    v.appels = appels
    return v


def test_maj_textes_et_boutons(env, verif):
    env.tray.notifier_maj_disponible("0.5.1")
    n = env.natif.derniere
    assert n.titre == "debriefMeet 0.5.1 est disponible"
    assert n.texte == "Installation en un clic, réunions et réglages conservés."
    assert _libelles(n) == ["Installer", "Plus tard"]


def test_maj_bouton_installer_lance_le_telechargement(env, verif):
    env.tray.notifier_maj_disponible("0.5.1")
    env.natif.cliquer("installer")
    assert verif.appels == [1], "« en un clic » : l'installation part, pas seulement le popover"
    assert env.fen.isVisible()


def test_maj_bouton_plus_tard_ne_fait_rien(env, verif):
    env.tray.notifier_maj_disponible("0.5.1")
    env.natif.cliquer("plus_tard")
    assert verif.appels == [] and not env.fen.isVisible()


def test_maj_texte_manuel_quand_l_installation_n_est_pas_possible(env, monkeypatch):
    monkeypatch.setattr(maj, "installation_possible", lambda: False)
    env.tray.notifier_maj_disponible("0.5.1")
    assert "en un clic" not in env.natif.derniere.texte


# ── Règles inchangées (docs/54 §4.14) ───────────────────────────────────────────

def test_rien_pendant_une_reunion_sauf_alerte_audio(env, tmp_path):
    md = _md(tmp_path, avec_cr=True)
    env.machine.toggle_reunion()
    env.gcr.termine.emit(md, chemin_cr_mistral(md))
    env.tray.notifier_maj_disponible("0.5.1")
    assert env.natif.publiees == [] and env.messages == []
    env.tray.notifier_micro_muet("Aucun son depuis 2 min.")
    assert [n.titre for n, _, _ in env.natif.publiees] == ["Aucun son capté"]


def test_reglage_notifications_coupe_aussi_le_natif(env, tmp_path):
    env.cfg.set("notifications", False)
    env.tray.notifier_reunion_due(_evt())
    env.tray.notifier_micro_muet("x")
    assert env.natif.publiees == [] and env.messages == []


# ── Repli showMessage ──────────────────────────────────────────────────────────

def test_repli_quand_le_natif_est_indisponible(env, tmp_path):
    env.natif.dispo = False
    md = _md(tmp_path, avec_cr=True)
    env.gcr.termine.emit(md, chemin_cr_mistral(md))
    assert env.natif.publiees == []
    titre, texte = env.messages[-1][:2]
    assert titre == "Compte-rendu prêt"
    assert texte == "« Point projet » — cliquez pour ouvrir la réunion.", \
        "sans bouton, le texte d'avant dit ce que fait le clic"
    env.tray.messageClicked.emit()
    assert env.fen.isVisible() and env.fen._reunion_view.reunion_affichee() == md


def test_repli_quand_le_natif_refuse_la_publication(env):
    env.natif.accepte = False
    evt = _evt()
    env.tray.notifier_reunion_due(evt)
    assert env.messages[-1][0] == "« Comité de direction »"
    env.tray.messageClicked.emit()
    assert env.machine.mode is Mode.REUNION and env.orch.pre_associes == [evt]


def test_echec_asynchrone_republie_en_repli(env, tmp_path):
    md = _md(tmp_path, avec_cr=True)
    env.gcr.termine.emit(md, chemin_cr_mistral(md))
    assert env.messages == []
    env.natif.echouer()
    assert env.messages[-1][0] == "Compte-rendu prêt"
    env.tray.messageClicked.emit()
    assert env.fen._reunion_view.reunion_affichee() == md


def test_sans_adaptateur_natif_comportement_d_avant(qapp, machine, tmp_path, monkeypatch):
    cfg = Config(chemin=tmp_path / "c.json")
    cfg.set("notifications", True)
    fen = FenetrePrincipale(machine, cfg)
    tray = IconeTray(machine, cfg, fenetre_principale=fen)
    messages: list = []
    monkeypatch.setattr(tray, "showMessage", lambda *a, **k: messages.append(a))
    tray.notifier_micro_muet("x")
    assert messages[-1][:2] == ("Aucun son capté", "x")
    fen._recording_controller._timer.stop()


# ── NotificationsMacOS (logique, sur un faux pont) ──────────────────────────────

class FauxPont:
    def __init__(self):
        self.categories = None
        self.publiees: list = []          # (ident, titre, texte, categorie, sur_erreur)
        self.rappel_reponse = None
        self.rappel_autorisation = None
        self.lectures = 0

    def definir_rappel_reponse(self, rappel):
        self.rappel_reponse = rappel

    def enregistrer_categories(self, categories):
        self.categories = dict(categories)

    def demander_autorisation(self, rappel):
        self.rappel_autorisation = rappel

    def lire_autorisation(self, rappel):
        self.lectures += 1
        self.rappel_autorisation = rappel

    def publier(self, ident, titre, texte, categorie, sur_erreur):
        self.publiees.append((ident, titre, texte, categorie, sur_erreur))


@pytest.fixture
def macos(qapp):
    from debrief_meet.platform.macos.notifications_un import NotificationsMacOS
    pont = FauxPont()
    natif = NotificationsMacOS(pont)
    natif.demarrer(mod_tray.JEUX_ACTIONS)
    return natif, pont


def _notif(*actions):
    from debrief_meet.platform.interfaces import NotificationNative
    return NotificationNative("T", "x", tuple(actions))


def test_macos_categories_declarees_et_autorisation_demandee(macos):
    natif, pont = macos
    assert set(pont.categories) == {
        "debriefmeet.demarrer.ignorer", "debriefmeet.copier_cr.ouvrir",
        "debriefmeet.generer_cr", "debriefmeet.installer.plus_tard",
        "debriefmeet.voir_echec", "debriefmeet.corriger_cle", "debriefmeet.console_mistral",
        "debriefmeet.choisir_modele", "debriefmeet.reprendre"}
    assert pont.rappel_autorisation is not None


def test_macos_avant_verdict_on_se_replie_et_on_relit(macos):
    natif, pont = macos
    assert not natif.disponible()
    assert natif.publier(_notif(), lambda _a: None) is False
    assert pont.publiees == [] and pont.lectures == 1


def test_macos_refus_puis_autorisation_en_cours_de_session(macos):
    natif, pont = macos
    pont.rappel_autorisation(False)
    assert natif.publier(_notif(), lambda _a: None) is False
    pont.rappel_autorisation(True)          # autorisé dans Réglages Système entre-temps
    assert natif.publier(_notif(), lambda _a: None) is True


def test_macos_reponse_routee_vers_le_bon_rappel(macos):
    natif, pont = macos
    pont.rappel_autorisation(True)
    recus_a, recus_b = [], []
    natif.publier(_notif(mod_tray.ACTION_COPIER_CR, mod_tray.ACTION_OUVRIR), recus_a.append)
    natif.publier(_notif(), recus_b.append)
    (id_a, _, _, cat_a, _), (id_b, _, _, cat_b, _) = pont.publiees
    assert cat_a == "debriefmeet.copier_cr.ouvrir" and cat_b is None and id_a != id_b
    pont.rappel_reponse(id_a, "copier_cr")
    pont.rappel_reponse(id_a, "copier_cr")          # au plus une fois
    pont.rappel_reponse("inconnue", ACTION_DEFAUT)   # session précédente : ignorée
    assert recus_a == ["copier_cr"] and recus_b == []


def test_macos_reponse_d_un_thread_gcd_livree_sur_le_thread_qt(macos, qtbot):
    natif, pont = macos
    pont.rappel_autorisation(True)
    threads = []
    natif.publier(_notif(), lambda a: threads.append(threading.current_thread()))
    ident = pont.publiees[-1][0]
    t = threading.Thread(target=pont.rappel_reponse, args=(ident, ACTION_DEFAUT))
    t.start()
    t.join()
    qtbot.waitUntil(lambda: bool(threads), timeout=1000)
    assert threads == [threading.main_thread()]


def test_macos_echec_asynchrone_rappelle_sur_echec_et_coupe_le_natif(macos):
    natif, pont = macos
    pont.rappel_autorisation(True)
    echecs = []
    natif.publier(_notif(), lambda _a: None, lambda: echecs.append(1))
    pont.publiees[-1][4]("UNErrorDomain Code=1")
    assert echecs == [1] and not natif.disponible() and pont.lectures == 1


def test_macos_jeu_non_declare_enregistre_a_la_volee(macos):
    from debrief_meet.platform.interfaces import ActionNotification
    natif, pont = macos
    pont.rappel_autorisation(True)
    natif.publier(_notif(ActionNotification("x", "X")), lambda _a: None)
    assert "debriefmeet.x" in pont.categories


# ── Pont pyobjc (seulement là où pyobjc est installé) ───────────────────────────

def test_pont_delegue_traduit_les_identifiants_systeme():
    pytest.importorskip("UserNotifications")
    import UserNotifications as UN

    from debrief_meet.platform.macos._pont_un import _DelegueDebriefMeet

    class _Rep:
        def __init__(self, action, ident="debriefmeet-1"):
            self._a, self._i = action, ident

        def actionIdentifier(self):
            return self._a

        def notification(self):
            return self

        def request(self):
            return self

        def identifier(self):
            return self._i

    delegue = _DelegueDebriefMeet.alloc().init()
    recus, acquittes = [], []
    delegue.rappel = lambda i, a: recus.append((i, a))
    rep = delegue.userNotificationCenter_didReceiveNotificationResponse_withCompletionHandler_
    rep(None, _Rep(UN.UNNotificationDefaultActionIdentifier), lambda: acquittes.append(1))
    rep(None, _Rep("copier_cr"), lambda: acquittes.append(1))
    rep(None, _Rep(UN.UNNotificationDismissActionIdentifier), lambda: acquittes.append(1))
    assert recus == [("debriefmeet-1", ACTION_DEFAUT), ("debriefmeet-1", "copier_cr")]
    assert acquittes == [1, 1, 1], "toute réponse est acquittée, fermeture comprise"


def test_pont_completion_handlers_rendent_none():
    """Un bloc ObjC `void` qui rend autre chose que None fait lever pyobjc sur le
    thread GCD, où personne ne rattrape : le process entier s'arrête (mesuré en
    fumée : `lambda: signal.emit(...)` rend un booléen). Ici, le rappel donné (comme
    `Signal.emit`) rend True ; les handlers que le pont passe au centre doivent
    quand même rendre None."""
    pytest.importorskip("UserNotifications")
    from debrief_meet.platform.macos._pont_un import PontUN

    class _Reglages:
        def authorizationStatus(self):
            return 2

    class _Centre:
        def __init__(self):
            self.retours = []

        def getNotificationSettingsWithCompletionHandler_(self, fin):
            self.retours.append(fin(_Reglages()))

        def requestAuthorizationWithOptions_completionHandler_(self, _options, fin):
            self.retours.append(fin(True, None))

        def addNotificationRequest_withCompletionHandler_(self, _requete, fin):
            self.retours.append(fin("UNErrorDomain Code=1"))

    pont = object.__new__(PontUN)
    pont._centre = _Centre()
    recus = []
    rappel = lambda *a: recus.append(a) or True   # noqa: E731 — comme Signal.emit
    pont.lire_autorisation(rappel)
    pont.demander_autorisation(rappel)
    pont.publier("id", "T", "x", None, rappel)
    assert recus == [(True,), (True,), ("UNErrorDomain Code=1",)]
    assert pont._centre.retours == [None, None, None]
