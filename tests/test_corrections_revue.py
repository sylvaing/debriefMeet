"""Corrections après les deux revues de la refonte (docs/54 §10, « Corrections après
revue »). Tests d'EFFET : chaque défaut est d'abord reproduit (le test échouait sur
`0a322fd`), puis corrigé."""
from __future__ import annotations

import pytest

from debrief_meet.core.fichiers import chemin_cr_mistral
from debrief_meet.core.modes import MachineEtats
from debrief_meet.ui import reunion_view as rv_module
from debrief_meet.ui.panneau_selection import TOOLTIP_AUDIO_AUCUNE
from debrief_meet.ui.reunion_view import ReunionView
from tests.test_reunion_view import (
    FauxGestionnaire,
    FauxGestionnaireCRMistral,
    _config,
    _reunion_avec_audio,
    _reunion_en_attente,
    _selectionner,
    _selectionner_md,
    faux_dialog_association,  # noqa: F401 — fixture
)


@pytest.fixture
def machine(qapp):
    return MachineEtats()


def _audio(md):
    return [p for p in md.parent.iterdir() if p.suffix in (".wav", ".opus")]


# ── 1. Sélection multiple « Supprimer l'audio (garde le texte) » ─────────────────

def test_selection_supprimer_audio_epargne_audio_seul_et_job(qapp, machine, tmp_path, monkeypatch):
    texte = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    audio_seul = _reunion_en_attente(tmp_path, nom="2026-01-02_10-00-00")
    en_job = _reunion_avec_audio(tmp_path, nom="2026-01-03_10-00-00")
    gcr = FauxGestionnaireCRMistral(job=en_job)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=gcr)
    _selectionner(vue, 0, 1, 2)
    notes = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *a, **k: notes.append(k.get("note", "")) or True)
    assert vue._panneau_selection.bouton_audio.isEnabled()
    vue._panneau_selection.bouton_audio.click()
    assert _audio(texte) == []                  # seule éligible : vidée
    assert len(_audio(audio_seul)) == 2         # « Audio seul » : garde tout
    assert len(_audio(en_job)) == 2             # job en cours : intouchée
    assert "2 réunions sont ignorées" in notes[0]


def test_selection_sans_reunion_eligible_grise_le_bouton(qapp, machine, tmp_path, monkeypatch):
    _reunion_en_attente(tmp_path, nom="2026-01-02_10-00-00")
    _reunion_en_attente(tmp_path, nom="2026-01-03_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner(vue, 0, 1)
    bouton = vue._panneau_selection.bouton_audio
    assert not bouton.isEnabled()
    assert bouton.toolTip() == TOOLTIP_AUDIO_AUCUNE
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: pytest.fail("pas de dialogue"))
    bouton.click()                              # inactif : aucun effet


# ── 2. Rappel d'enregistrement : l'action annoncée est celle qu'on aura ─────────

def _demarrer_enregistrement(vue, machine, tmp_path):
    from datetime import datetime

    from debrief_meet.core.fichiers import chemin_reunion
    from debrief_meet.core.modes import Mode
    md = chemin_reunion(tmp_path, datetime(2026, 11, 28, 10, 0), None)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# Réunion\n", encoding="utf-8")
    machine.toggle_reunion()
    vue.definir_reunion_active(md)
    vue.definir_etat_enregistrement(Mode.REUNION, 0)
    return md


def test_rappel_mode_distant_annonce_transcrire(qapp, machine, tmp_path, mode_distant):
    vue = ReunionView(_config(tmp_path), machine, gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    _demarrer_enregistrement(vue, machine, tmp_path)
    assert vue._panneau_enr.detail().action_apres == "Transcrire"
    assert "« Transcrire »" in vue._panneau_enr.rappel_detail.text()


def test_rappel_mode_local_live_annonce_generer_le_cr(qapp, machine, tmp_path, mode_local):
    cfg = _config(tmp_path)
    cfg.set("transcription_live", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    _demarrer_enregistrement(vue, machine, tmp_path)
    assert vue._panneau_enr.detail().action_apres == "Générer le CR"


# ── 3. ⌘T sans clé Mistral ouvre l'assistant ─────────────────────────────────────

def test_raccourci_transcrire_sans_cle_ouvre_l_assistant(qapp, machine, tmp_path, monkeypatch):
    from tests.test_reunion_view import _raccourci_transcrire
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral(dispo=False))
    ouverts = []
    monkeypatch.setattr(vue, "_ouvrir_assistant_mistral", lambda etape=0: ouverts.append(etape))
    _selectionner_md(vue, md)
    _raccourci_transcrire(vue).activated.emit()
    assert ouverts == [0]


# ── 4. « Régénérer… » grisé pendant un job ───────────────────────────────────────

def test_regenerer_grise_pendant_un_job(qapp, machine, tmp_path):
    from debrief_meet.ui import actions_reunion as A
    from debrief_meet.ui.panneau_reunion import ONGLET_CR
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")
    autre = _reunion_avec_audio(tmp_path, nom="2026-01-02_10-00-00")
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "A", "contenu": "a"}, {"titre": "B", "contenu": "b"}])
    gcr = FauxGestionnaireCRMistral(job=autre)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=gcr)
    _selectionner_md(vue, md)
    vue._panneau.choisir_onglet(ONGLET_CR)
    lien = vue._panneau.regenerer
    assert not lien.isHidden()
    assert not lien.isEnabled() and lien.toolTip() == A.TOOLTIP_JOB_ACTIF
    assert vue._panneau.menu_regenerer() is None
    gcr._job = None                         # le job se termine
    vue.recharger()
    assert lien.isEnabled() and vue._panneau.menu_regenerer() is not None


# ── 5. Flèches des boutons scindés nommées ───────────────────────────────────────

def test_fleches_ont_infobulle_et_nom_accessible(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "A", "contenu": "a"}, {"titre": "B", "contenu": "b"}])
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    _selectionner_md(vue, md)
    p = vue._panneau
    assert not p.principale.fleche.isHidden()       # « Générer le CR ▾ »
    assert p.principale.fleche.toolTip() == "Choisir une variante"
    assert p.principale.fleche.accessibleName() == "Choisir une variante"
    assert p.copie.fleche.toolTip() == "Choisir le format de copie"
    assert p.copie.fleche.accessibleName() == "Choisir le format de copie"
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")
    vue.recharger()                                  # « Copier le CR ▾ »
    assert p.principale.fleche.accessibleName() == "Choisir le format de copie"


# ── 6. « Associer… » et participants atteignables au clavier ─────────────────────

@pytest.mark.parametrize("touche", ["Return", "Enter", "Space"])
def test_bouton_associer_au_clavier(qapp, machine, tmp_path, touche, faux_dialog_association):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton
    from tests.test_reunion_view import _store_correspondant
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_correspondant(tmp_path))
    vue.show()
    _selectionner_md(vue, md)
    zone = vue._panneau.findChild(QPushButton, "boutonAssocier")
    assert zone is not None and zone.focusPolicy() & Qt.FocusPolicy.TabFocus
    assert zone.accessibleName() == "Associer à un événement BlueMind"
    zone.setFocus()
    QTest.keyClick(zone, getattr(Qt.Key, f"Key_{touche}"))
    assert len(faux_dialog_association.instances) == 1     # la feuille s'est ouverte


# ── 8. Le texte vide de l'onglet CR ne promet une flèche que si elle existe ──────

def _texte_vide_cr(vue):
    from debrief_meet.ui.panneau_reunion import ONGLET_CR
    vue._panneau.choisir_onglet(ONGLET_CR)
    return vue._panneau.vide_texte.text()


def test_texte_vide_cr_sans_fleche_ne_la_promet_pas(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "Seul", "contenu": "a"}])
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    _selectionner_md(vue, md)
    assert vue._panneau.principale.fleche.isHidden()
    assert "flèche" not in _texte_vide_cr(vue)


def test_texte_vide_cr_avec_fleche_la_mentionne(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "A", "contenu": "a"}, {"titre": "B", "contenu": "b"}])
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    _selectionner_md(vue, md)
    assert not vue._panneau.principale.fleche.isHidden()
    assert "flèche" in _texte_vide_cr(vue)


def test_texte_vide_cr_sans_cle_ne_promet_pas_de_fleche(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "A", "contenu": "a"}, {"titre": "B", "contenu": "b"}])
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral(dispo=False))
    _selectionner_md(vue, md)
    assert "flèche" not in _texte_vide_cr(vue)


# ── 9. Illustration BlueMind 2 : le texte de l'encart tient dans l'encart ────────

def test_encart_bluemind_etape_2_ne_deborde_pas(qapp):
    """Mesure le texte de l'encart jaune avec la police de rendu, marge de 10 %
    (le moteur SVG de Qt et QFontMetrics ne tombent pas au pixel près)."""
    import xml.etree.ElementTree as ET
    from pathlib import Path

    from PySide6.QtGui import QFont, QFontMetricsF

    import debrief_meet.ui as ui
    svg = Path(ui.__file__).parent / "assets" / "bluemind_etape_2.svg"
    ns = {"s": "http://www.w3.org/2000/svg"}
    racine = ET.parse(svg).getroot()
    encart = next(r for r in racine.findall("s:rect", ns) if r.get("fill") == "#FFF6E5")
    droite = float(encart.get("x")) + float(encart.get("width"))
    haut, bas = float(encart.get("y")), float(encart.get("y")) + float(encart.get("height"))
    textes = [t for t in racine.findall("s:text", ns) if haut <= float(t.get("y")) <= bas]
    assert textes
    for t in textes:
        police = QFont("Helvetica Neue")
        police.setPixelSize(round(float(t.get("font-size"))))
        largeur = QFontMetricsF(police).horizontalAdvance(t.text) * 1.1
        assert float(t.get("x")) + largeur <= droite, t.text


# ── 10. Notifications de fin de traitement (docs/54 §4.14) ───────────────────────

class _FenetreNotif:
    def __init__(self):
        self.montree = None              # identité de la réunion affichée
        self.selectionnees = []
        self.affichages = 0

    def montre_reunion(self, md):
        from debrief_meet.core.fichiers import identite_reunion
        return self.montree is not None and identite_reunion(md) == self.montree

    def selectionner_reunion(self, md):
        self.selectionnees.append(md)

    def show(self):
        self.affichages += 1

    def raise_(self):
        pass

    def activateWindow(self):
        pass


def _tray_notif(tmp_path, machine, monkeypatch, notifications=True):
    from debrief_meet.core.config import Config
    from debrief_meet.ui import tray as mod
    cfg = Config(chemin=tmp_path / "c.json")
    cfg.set("notifications", notifications)
    fen = _FenetreNotif()
    diar = FauxGestionnaire()
    gcr = FauxGestionnaireCRMistral()
    tray = mod.IconeTray(machine, cfg, fenetre_principale=fen, gestionnaire=diar,
                         gestionnaire_cr_mistral=gcr)
    recus = []
    monkeypatch.setattr(tray, "showMessage", lambda *a, **k: recus.append(a))
    return tray, fen, diar, gcr, recus


def _md(tmp_path, nom="2026-01-01_10-00-00_point-projet"):
    from debrief_meet.core.fichiers import definir_titre
    md = _reunion_avec_audio(tmp_path, nom=nom)
    definir_titre(md, "Point projet")
    return md


def test_notification_cr_pret_et_clic_ouvre_la_reunion(qapp, machine, tmp_path, monkeypatch):
    tray, fen, _, gcr, recus = _tray_notif(tmp_path, machine, monkeypatch)
    md = _md(tmp_path)
    gcr.termine.emit(md, chemin_cr_mistral(md))
    assert recus[-1][0] == "Compte-rendu prêt"
    assert "« Point projet »" in recus[-1][1] and "Historique" not in recus[-1][1]
    tray.messageClicked.emit()
    assert fen.selectionnees == [md] and fen.affichages == 1


def test_notification_transcription_terminee(qapp, machine, tmp_path, monkeypatch):
    tray, _, diar, gcr, recus = _tray_notif(tmp_path, machine, monkeypatch)
    md = _md(tmp_path)
    gcr.transcription_terminee.emit(md, md)
    assert recus[-1][0] == "Transcription terminée"
    diar._job, diar._type_job = md, "transcription"
    diar.demarre.emit(md)
    diar._job = None
    diar.termine.emit(md, md)
    assert recus[-1][0] == "Transcription terminée"


def test_notification_echec_locuteurs_vocabulaire_actuel(qapp, machine, tmp_path, monkeypatch):
    _, _, diar, _, recus = _tray_notif(tmp_path, machine, monkeypatch)
    md = _md(tmp_path)
    diar._job, diar._type_job = md, "diarization"
    diar.demarre.emit(md)
    diar._job = None
    diar.echoue.emit(md, "boom")
    assert recus[-1][0] == "Identification des locuteurs échouée"
    assert "Diarization" not in recus[-1][0]


def test_pas_de_notification_si_la_reunion_est_affichee(qapp, machine, tmp_path, monkeypatch):
    from debrief_meet.core.fichiers import identite_reunion
    _, fen, _, gcr, recus = _tray_notif(tmp_path, machine, monkeypatch)
    md = _md(tmp_path)
    fen.montree = identite_reunion(md)
    gcr.termine.emit(md, chemin_cr_mistral(md))
    assert recus == []


def test_pas_de_notification_pendant_un_enregistrement(qapp, machine, tmp_path, monkeypatch):
    _, _, _, gcr, recus = _tray_notif(tmp_path, machine, monkeypatch)
    machine.toggle_reunion()
    gcr.termine.emit(_md(tmp_path), None)
    assert recus == []


def test_pas_de_notification_si_reglage_coupe(qapp, machine, tmp_path, monkeypatch):
    _, _, diar, gcr, recus = _tray_notif(tmp_path, machine, monkeypatch, notifications=False)
    md = _md(tmp_path)
    gcr.termine.emit(md, None)
    diar.echoue.emit(md, "boom")
    assert recus == []


# ── 17. « Redémarrer maintenant » des Préférences pendant un enregistrement ──────

def _fenetre_redemarrage(tmp_path, machine, monkeypatch, reponse):
    from PySide6.QtWidgets import QApplication

    from debrief_meet.core import redemarrage
    from debrief_meet.ui import dialogues
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    monkeypatch.setattr(redemarrage, "_demande", False)
    quits, questions = [], []
    monkeypatch.setattr(QApplication, "quit", lambda *a: quits.append(True))
    monkeypatch.setattr(dialogues, "confirmer",
                        lambda *a, **k: questions.append(k["label_action"]) or reponse)
    fen = FenetrePrincipale(machine, _config(tmp_path))
    prefs = fen._preferences_view
    prefs._radio_local.setChecked(not prefs._radio_local.isChecked())   # change de mode
    return fen, prefs, quits, questions, redemarrage


def test_redemarrer_pendant_enregistrement_continuer_ne_quitte_pas(qapp, machine, tmp_path, monkeypatch):
    machine.toggle_reunion()
    fen, prefs, quits, questions, redemarrage = _fenetre_redemarrage(
        tmp_path, machine, monkeypatch, reponse=False)
    prefs._bandeau_redemarrage.bouton.click()
    assert questions == ["Arrêter et quitter"]
    assert quits == [] and machine.est_actif and not redemarrage.est_demande()
    fen._recording_controller.deleteLater()


def test_redemarrer_pendant_enregistrement_arreter_puis_relancer(qapp, machine, tmp_path, monkeypatch):
    machine.toggle_reunion()
    _, prefs, quits, _, redemarrage = _fenetre_redemarrage(
        tmp_path, machine, monkeypatch, reponse=True)
    prefs._bandeau_redemarrage.bouton.click()
    assert not machine.est_actif                 # arrêt NORMAL d'abord
    assert quits == [True] and redemarrage.est_demande()


def test_redemarrer_au_repos_sans_question(qapp, machine, tmp_path, monkeypatch):
    _, prefs, quits, questions, redemarrage = _fenetre_redemarrage(
        tmp_path, machine, monkeypatch, reponse=False)
    prefs._bandeau_redemarrage.bouton.click()
    assert questions == [] and quits == [True] and redemarrage.est_demande()


# ── 12. Pastilles orphelines d'une réunion supprimée ─────────────────────────────



def test_pastille_d_une_reunion_supprimee_sans_ouverture_tombe(qapp, machine, tmp_path, monkeypatch):
    """Câblage réel liste → arbitre (comme `__main__`) : la réunion en échec est
    supprimée en sélection multiple sans avoir été ouverte seule."""
    from debrief_meet.core.modes import EtatVisuel
    from debrief_meet.ui.arbitre_etat_visuel import ArbitreEtatVisuel
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_10-00-00")
    gcr = FauxGestionnaireCRMistral()
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=gcr)
    arb = ArbitreEtatVisuel(delai_flash_ms=1)
    arb.suivre_gestionnaire(gcr, "cr")
    vue.reunions_listees.connect(arb.reconcilier)
    etats = []
    arb.etat_change.connect(etats.append)
    gcr.demarre.emit(a)
    gcr.echoue.emit(a, "boom")
    assert etats[-1] is EtatVisuel.ERREUR
    _selectionner(vue, 0, 1)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *x, **k: True)
    vue._panneau_selection.bouton_supprimer.click()
    assert not a.exists()
    assert arb.reunions_en_echec() == frozenset()
    assert etats[-1] is EtatVisuel.REPOS


def test_reconcilier_garde_les_pastilles_des_reunions_presentes(qapp):
    from debrief_meet.ui.arbitre_etat_visuel import ArbitreEtatVisuel
    arb = ArbitreEtatVisuel()
    arb._a_voir = {"2026-01-01_10-00-00", "2026-01-02_10-00-00"}
    arb.reconcilier(frozenset({"2026-01-02_10-00-00"}))
    assert arb.reunions_a_voir() == frozenset({"2026-01-02_10-00-00"})


# ── 13. Filtre « Sans CR » + CR qui arrive sur la réunion regardée ───────────────

def test_cr_termine_sous_filtre_sans_cr_garde_la_reunion_affichee(qapp, machine, tmp_path):
    d = tmp_path / "2026-01-01_10-00-00"
    d.mkdir()
    md = d / "transcription.md"
    md.write_text("# R\n\ntexte", encoding="utf-8")
    gcr = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=gcr)
    vue._volet.filtres.choisir("sans_cr")
    _selectionner_md(vue, md)
    assert vue.reunion_affichee() == md
    vue._generer_cr_mistral(md)
    chemin_cr_mistral(md).write_text("CR", encoding="utf-8")      # le job écrit CR.md
    gcr._job = None
    gcr.termine.emit(md, chemin_cr_mistral(md))
    assert vue.reunion_affichee() == md                            # toujours sous les yeux
    assert vue._volet.filtres.filtre() == "toutes"
    assert vue._panneau.detail().texte_cr == "CR"


# ── 14. Pastille d'une réunion déjà affichée : retour dans l'app ─────────────────

def test_retour_sur_la_page_reunions_ouvre_la_reunion_affichee(qapp, machine, tmp_path, monkeypatch):
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    md = _reunion_avec_audio(tmp_path)
    fen = FenetrePrincipale(machine, _config(tmp_path))
    ouvertes = []
    fen.reunion_ouverte.connect(ouvertes.append)
    monkeypatch.setattr(fen, "isActiveWindow", lambda: True)
    fen.afficher_preferences()
    fen.afficher_reunion()                     # ← Réunions, sans toucher la sélection
    assert ouvertes == [md]


def test_reactivation_de_la_fenetre_ouvre_la_reunion_affichee(qapp, machine, tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    md = _reunion_avec_audio(tmp_path)
    fen = FenetrePrincipale(machine, _config(tmp_path))
    ouvertes = []
    fen.reunion_ouverte.connect(ouvertes.append)
    monkeypatch.setattr(fen, "isActiveWindow", lambda: True)
    QApplication.sendEvent(fen, QEvent(QEvent.Type.ActivationChange))
    assert ouvertes == [md]


def test_fenetre_inactive_ou_preferences_n_ouvre_rien(qapp, machine, tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    _reunion_avec_audio(tmp_path)
    fen = FenetrePrincipale(machine, _config(tmp_path))
    ouvertes = []
    fen.reunion_ouverte.connect(ouvertes.append)
    QApplication.sendEvent(fen, QEvent(QEvent.Type.ActivationChange))   # inactive
    monkeypatch.setattr(fen, "isActiveWindow", lambda: True)
    fen.afficher_preferences()
    QApplication.sendEvent(fen, QEvent(QEvent.Type.ActivationChange))   # page Préférences
    assert ouvertes == []


# ── 15. Premier lancement : une vérification tardive ne réécrit plus le choix ────

def _relire(tmp_path):
    from debrief_meet.core.config import Config
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.charger()
    return cfg


def test_mode_local_non_ecrase_par_verification_tardive(qapp, tmp_path, monkeypatch):
    from debrief_meet.core.config import Config
    from debrief_meet.ui.premier_lancement import PremierLancement
    dlg = PremierLancement(Config(chemin=tmp_path / "config.json"))
    monkeypatch.setattr(dlg, "verifier", lambda: None)        # test réseau « en vol »
    dlg.champ_cle.setText("cle-non-verifiee")
    dlg.commencer()                                            # attend la vérification
    dlg.choisir_local()                                        # l'utilisateur change d'avis
    dlg._sur_cle_ok("cle-non-verifiee")                        # la réponse arrive ensuite
    relu = _relire(tmp_path)
    assert relu.get("mode_transcription") == "local"
    assert not relu.get("mistral_cle_api")


def test_echap_pendant_la_verification_ignore_le_succes(qapp, tmp_path, monkeypatch):
    from debrief_meet.core.config import Config
    from debrief_meet.ui.premier_lancement import PremierLancement
    dlg = PremierLancement(Config(chemin=tmp_path / "config.json"))
    monkeypatch.setattr(dlg, "verifier", lambda: None)
    dlg.champ_cle.setText("cle")
    dlg.commencer()
    dlg.reject()
    dlg._sur_cle_ok("cle")
    assert not _relire(tmp_path).get("mistral_cle_api")
    assert not dlg._commencer_apres_verif


def test_lien_local_inactif_pendant_le_test(qapp, tmp_path):
    from debrief_meet.core.config import Config
    from debrief_meet.ui.premier_lancement import PremierLancement

    class _ThreadEnCours:
        def isRunning(self):
            return True

    dlg = PremierLancement(Config(chemin=tmp_path / "config.json"))
    dlg.champ_cle.setText("cle")
    assert dlg.lien_local.isEnabled()
    dlg._thread = _ThreadEnCours()
    dlg._maj_commencer()
    assert not dlg.lien_local.isEnabled()


def test_configurer_plus_tard_sortie_visible_en_ligne_sans_cle(qapp, tmp_path):
    from debrief_meet.core.config import Config
    from debrief_meet.ui.premier_lancement import PremierLancement
    dlg = PremierLancement(Config(chemin=tmp_path / "config.json"))
    assert dlg.lien_plus_tard.text() == "Configurer plus tard"
    dlg.lien_plus_tard.click()
    relu = _relire(tmp_path)
    assert relu.get("mode_transcription") == "distant" and relu.get("accueil_fait")
    assert dlg.result() == dlg.DialogCode.Rejected


# ── 16. Assistants fermés par Échap pendant le test ──────────────────────────────

def test_assistant_mistral_ferme_pendant_le_test_n_enregistre_rien(qapp, tmp_path, monkeypatch):
    from debrief_meet.core.config import Config
    from debrief_meet.ui import assistant_mistral as mod
    cfg = Config(chemin=tmp_path / "config.json")
    dlg = mod.AssistantMistral(cfg, etape=mod.ETAPE_CLE)
    monkeypatch.setattr(dlg.assistant, "_tester", lambda valeurs: None)   # test en vol
    dlg.champ("cle").setText("sk-tardive")
    dlg.assistant._suivant()
    assert dlg.assistant._en_test
    dlg.reject()                                    # Échap
    dlg.assistant._sur_succes("sk-tardive")         # le succès arrive après
    assert not _relire(tmp_path).get("mistral_cle_api")


def test_assistant_bluemind_ferme_pendant_le_test_n_enregistre_rien(qapp, tmp_path, monkeypatch):
    from debrief_meet.core.config import Config
    from debrief_meet.ui import assistant_bluemind as mod
    cfg = Config(chemin=tmp_path / "config.json")
    connexions = []
    dlg = mod.AssistantBlueMind(cfg, etape=mod.ETAPE_CONNEXION,
                                sur_connexion=lambda: connexions.append(1))
    monkeypatch.setattr(dlg.assistant, "_tester", lambda valeurs: setattr(
        dlg.assistant, "_a_enregistrer", ("https://bm.exemple.com/api", "a@b.fr", "k")))
    dlg.champ("serveur").setText("https://bm.exemple.com")
    dlg.champ("email").setText("a@b.fr")
    dlg.champ("cle").setText("k")
    dlg.assistant._suivant()
    dlg.reject()
    dlg.assistant._sur_succes("Alix", "a@b.fr")
    relu = _relire(tmp_path)
    assert not relu.get("bluemind_token") and connexions == []


def test_assistant_reste_fonctionnel_sans_fermeture(qapp, tmp_path, monkeypatch):
    from debrief_meet.core.config import Config
    from debrief_meet.ui import assistant_mistral as mod
    cfg = Config(chemin=tmp_path / "config.json")
    dlg = mod.AssistantMistral(cfg, etape=mod.ETAPE_CLE)
    monkeypatch.setattr(dlg.assistant, "_tester", lambda valeurs: None)
    dlg.champ("cle").setText("sk-ok")
    dlg.assistant._suivant()
    dlg.assistant._sur_succes("sk-ok")
    assert _relire(tmp_path).get("mistral_cle_api") == "sk-ok"


def test_retour_d_un_assistant_de_bienvenue_pendant_le_test_l_abandonne(qapp, tmp_path, monkeypatch):
    from debrief_meet.core.config import Config
    from debrief_meet.ui.premier_lancement import PremierLancement
    dlg = PremierLancement(Config(chemin=tmp_path / "config.json"))
    dlg.ouvrir_guide_mistral()
    corps = dlg.assistant
    monkeypatch.setattr(corps, "_tester", lambda valeurs: None)
    corps.aller(2)
    corps.champ("cle").setText("sk-tardive")
    corps._suivant()
    dlg.reject()                                  # Échap = Retour à l'accueil
    corps._sur_succes("sk-tardive")
    assert not _relire(tmp_path).get("mistral_cle_api")
    # Le corps retiré est en `deleteLater` : le détruire ICI, tant que la carte vit,
    # plutôt que dans la boucle imbriquée d'un test suivant (segfault constaté).
    del corps
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ═══ Préférences (revue du 2026-11-28, points 18 à 26) ═══════════════════════════

def _prefs(tmp_path, **kw):
    from debrief_meet.core.config import Config
    from debrief_meet.ui.preferences_view import PreferencesView
    return PreferencesView(Config(chemin=tmp_path / "config.json"), **kw)


# ── 18. Journal toujours écrit ───────────────────────────────────────────────────

def test_journal_actif_au_demarrage_meme_si_logs_actifs_faux(tmp_path):
    from debrief_meet import __main__ as principal
    from debrief_meet.core.config import Config
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("logs_actifs", False)                 # défaut macOS hérité
    cfg.set("logs_debug", False)
    assert principal.options_logs(cfg) == {"actifs": True, "debug": False}
    cfg.set("logs_debug", True)
    assert principal.options_logs(cfg)["debug"] is True


def test_case_journal_detaille_ne_pilote_que_le_niveau(qapp, tmp_path, monkeypatch):
    from debrief_meet.ui.preferences import diagnostic
    appels = []
    monkeypatch.setattr(diagnostic, "configurer_logs", lambda **k: appels.append(k))
    vue = _prefs(tmp_path)
    vue._config.set("logs_actifs", False)
    # État de départ explicite : `logs_debug` vaut True par défaut sous Windows/Linux
    # (docs/49 L5) — sans ça, cocher ne change rien et n'émet aucun `toggled` (CI .deb).
    vue._check_debug.blockSignals(True)
    vue._check_debug.setChecked(False)
    vue._check_debug.blockSignals(False)
    vue._check_debug.setChecked(True)
    vue._check_debug.setChecked(False)
    assert appels == [{"actifs": True, "debug": True}, {"actifs": True, "debug": False}]


# ── 19. La molette ne change pas un champ survolé pendant le défilement ──────────

def _molette(widget):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    centre = QPointF(widget.rect().center())
    ev = QWheelEvent(centre, QPointF(widget.mapToGlobal(widget.rect().center())), QPoint(0, 0),
                     QPoint(0, -120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                     Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, ev)


def test_molette_sans_focus_ne_change_ni_combo_ni_spinbox(qapp, tmp_path):
    from PySide6.QtCore import Qt
    vue = _prefs(tmp_path)
    vue.show()
    for champ in (vue._combo_langue, vue._spin_bm_avance):
        champ.setEnabled(True)
        avant = champ.currentIndex() if hasattr(champ, "currentIndex") else champ.value()
        _molette(champ)
        apres = champ.currentIndex() if hasattr(champ, "currentIndex") else champ.value()
        assert apres == avant, champ
        assert champ.focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert vue._combo_modele.focusPolicy() == Qt.FocusPolicy.StrongFocus


def test_molette_avec_focus_change_le_champ(qapp, tmp_path):
    vue = _prefs(tmp_path)
    vue.show()
    vue._combo_langue.setFocus()
    qapp.processEvents()
    if not vue._combo_langue.hasFocus():
        pytest.skip("focus indisponible sur cette plateforme offscreen")
    avant = vue._combo_langue.currentIndex()
    _molette(vue._combo_langue)
    assert vue._combo_langue.currentIndex() != avant


# ── 20-21. Aide du raccourci lisible ; Linux sans raccourcis globaux ─────────────

def test_aide_du_raccourci_sous_le_champ_et_entiere(qapp, tmp_path, monkeypatch):
    from debrief_meet.ui.preferences import general
    monkeypatch.setattr(general, "raccourcis_globaux_disponibles", lambda: True)
    vue = _prefs(tmp_path)
    vue.resize(1100, 800)
    vue.show()
    qapp.processEvents()
    aide = next(iter(vue._aides_raccourcis.values()))
    edit = next(iter(vue._edits_raccourcis.values()))
    assert aide.text() == "Vide = désactivé. Fonctionne même fenêtre fermée."
    assert aide.mapTo(vue, aide.rect().topLeft()).y() > edit.mapTo(vue, edit.rect().topLeft()).y()
    assert aide.minimumWidth() == 0
    # Le texte tient dans la largeur reçue (pas de rognage « …fenêtre ferm »).
    marges = aide.contentsMargins()
    assert aide.fontMetrics().horizontalAdvance(aide.text()) <= aide.width() - marges.left()


def test_raccourci_non_disponible_sous_linux(qapp, tmp_path, monkeypatch):
    from debrief_meet.ui.preferences import general
    monkeypatch.setattr(general, "raccourcis_globaux_disponibles", lambda: False)
    vue = _prefs(tmp_path)
    edit = next(iter(vue._edits_raccourcis.values()))
    aide = next(iter(vue._aides_raccourcis.values()))
    assert not edit.isEnabled()
    assert aide.text() == general.TEXTE_RACCOURCI_INDISPONIBLE


# ── 22. « Tester » inactif pendant un test ──────────────────────────────────────

def test_tester_bluemind_inactif_jusqu_au_verdict(qapp, tmp_path, monkeypatch):
    from debrief_meet.ui.preferences import bluemind
    lances = []

    class _Testeur(bluemind.TesteurConnexionBlueMind):
        def executer(self):
            lances.append(1)                          # aucun réseau, aucun verdict

    monkeypatch.setattr(bluemind, "TesteurConnexionBlueMind", _Testeur)
    vue = _prefs(tmp_path)
    vue._edit_bm_url.setText("https://bm.exemple.com/api")
    vue._edit_bm_email.setText("a@b.fr")
    vue._edit_bm_token.setText("k")
    vue._btn_test_bm.click()
    assert not vue._btn_test_bm.isEnabled()
    vue._sur_test_bluemind_echec("refus")
    assert vue._btn_test_bm.isEnabled()
    vue._thread_test_bm.quit()
    vue._thread_test_bm.wait(2000)


def test_tester_mistral_inactif_jusqu_au_verdict(qapp, tmp_path, monkeypatch):
    from debrief_meet.ui import remote_ia_view
    from debrief_meet.ui.remote_ia_view import CompteMistral

    class _Testeur(remote_ia_view.TesteurConnexionMistral):
        def executer(self):
            pass

    monkeypatch.setattr(remote_ia_view, "TesteurConnexionMistral", _Testeur)
    from debrief_meet.core.config import Config
    vue = CompteMistral(Config(chemin=tmp_path / "config.json"))
    vue._edit_cle.setText("sk")
    vue._btn_tester.click()
    assert not vue._btn_tester.isEnabled()
    vue._sur_test_reussi("ok")
    assert vue._btn_tester.isEnabled()
    vue._thread_test.quit()
    vue._thread_test.wait(2000)


# ── 23. Placeholder du serveur BlueMind ──────────────────────────────────────────

def test_placeholder_serveur_sans_api(qapp, tmp_path):
    assert _prefs(tmp_path)._edit_bm_url.placeholderText() == "https://bm.exemple.com"


# ── 24. « Quelles réunions » grisées sans rappel ─────────────────────────────────

def test_quelles_reunions_grisees_sans_rappel(qapp, tmp_path):
    vue = _prefs(tmp_path)
    vue._check_bm_notif.setChecked(True)
    cases = (vue._check_bm_solo, vue._check_bm_refuses, vue._check_bm_journee)
    assert all(c.isEnabled() for c in cases)
    vue._check_bm_notif.setChecked(False)
    assert not any(c.isEnabled() for c in cases)


# ── 25. Sauvegarde différée écrite au Quitter ────────────────────────────────────

def test_sauvegarde_differee_ecrite_au_quitter(qapp, tmp_path):
    vue = _prefs(tmp_path)
    vue._definir_differe("lexique_corrections", [{"entendu": "a", "ecrire": "b"}])
    assert vue._timer_autosave.isActive()
    qapp.aboutToQuit.emit()                       # l'app quitte avant les 400 ms
    assert _relire(tmp_path).get("lexique_corrections") == [{"entendu": "a", "ecrire": "b"}]


# ── 26. « Vider » le journal demande confirmation ────────────────────────────────

def test_vider_le_journal_demande_confirmation(qapp, tmp_path, monkeypatch):
    from debrief_meet.ui import dialogues
    journal = tmp_path / "debriefmeet.log"
    journal.write_text("ligne", encoding="utf-8")
    vue = _prefs(tmp_path)
    reponses = [False]
    monkeypatch.setattr(dialogues, "confirmer", lambda *a, **k: reponses[0])
    vue._vider_log(journal)
    assert journal.read_text(encoding="utf-8") == "ligne"      # Annuler : intact
    reponses[0] = True
    vue._vider_log(journal)
    assert journal.read_text(encoding="utf-8") == ""
