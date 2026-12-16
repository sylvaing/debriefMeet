"""Tests — parcours d'import dans la page Réunions (#26), avec la VRAIE feuille et un vrai
ffmpeg : seuls le sélecteur de fichier natif et les dialogues bloquants sont remplacés.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QPushButton

from debrief_meet.core import ffmpeg
from debrief_meet.core import import_audio as coeur
from debrief_meet.core.fichiers import lister_reunions, titre_reunion
from debrief_meet.core.modes import MachineEtats, Mode
from debrief_meet.ui import import_audio as ui
from debrief_meet.ui import reunion_view as rv_module
from debrief_meet.ui.fenetre_principale import FenetrePrincipale
from debrief_meet.ui.reunion_view import ReunionView
from tests.test_import_audio import ECHANTILLONS, vrai_ffmpeg  # noqa: F401 — fixture
from tests.test_panneau_import import dossier, reunion_importee  # noqa: F401 — fixture
from tests.test_reunion_view import FauxGestionnaire, FauxGestionnaireCRMistral

M4A = ECHANTILLONS / "sinus.m4a"


@pytest.fixture
def dialogues(monkeypatch):
    """Dialogues montrés (titre, description) ; `reponse` = clic sur l'action."""
    class Journal(list):
        reponse = True

    journal = Journal()

    def _noter(_parent, *, titre, description, **_k):
        journal.append((titre, description))
        return journal.reponse

    monkeypatch.setattr(rv_module.dialogues, "avertir", _noter)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", _noter)
    return journal


@pytest.fixture
def vue(qtbot, config_tmp, dossier, vrai_ffmpeg, dialogues):  # noqa: F811
    config_tmp.set("mistral_confidentialite_acceptee", True)

    def _creer(machine=None, local=None, mistral=None):
        v = ReunionView(config_tmp, machine or MachineEtats(), gestionnaire=local,
                        gestionnaire_cr_mistral=mistral)
        qtbot.addWidget(v)
        v.resize(1200, 780)
        v.show()
        return v
    return _creer


def _agir(qtbot, vue, action):
    """Joue `action(feuille)` quand la feuille a fini son analyse. L'échec d'une assertion
    dans un QTimer ne remonterait pas : il est rejoué par l'appelant."""
    erreurs: list[BaseException] = []

    def _guetter():
        feuille = vue.window().findChild(ui.FeuilleImport)
        if feuille is None or not feuille._analyse_faite:
            QTimer.singleShot(10, _guetter)
            return
        try:
            action(feuille)
        except BaseException as exc:  # noqa: BLE001
            erreurs.append(exc)
            feuille.reject()

    QTimer.singleShot(0, _guetter)
    return erreurs


def _importer(qtbot, vue, action=None, source=M4A):
    erreurs = _agir(qtbot, vue, lambda f: ((action(f) if action else None),
                                           f.bouton_importer.click()))
    vue.importer_enregistrement(source)
    if erreurs:
        raise erreurs[0]


# ── Arrivée dans la liste ───────────────────────────────────────────────────────

def test_import_selectionne_la_reunion_malgre_filtre_et_recherche(
        qtbot, vue, dossier, mode_local):  # noqa: F811
    (dossier / "2026-12-01_09-00-00").mkdir()
    (dossier / "2026-12-01_09-00-00" / "transcription.md").write_text(
        "# Point hebdo\n\ntexte\n", encoding="utf-8")
    v = vue(local=FauxGestionnaire())
    effacees = []
    v.recherche_effacee.connect(lambda: effacees.append(1))
    v._volet.filtres.choisir("sans_cr")
    v.definir_recherche("hebdo")

    _importer(qtbot, v, lambda f: f.champ_titre.setText("Point chantier"))

    md = v.reunion_affichee()
    assert titre_reunion(md) == "Point chantier"
    assert md.parent.name.startswith("2026-11-19_")      # date lue dans le fichier
    assert v._volet.filtres.filtre() == "toutes" and effacees
    assert "Réunion importée" in v._panneau.toast.text()


def test_reunion_transcrite_des_l_import_en_local(qtbot, vue, mode_local):
    g, m = FauxGestionnaire(), FauxGestionnaireCRMistral()
    v = vue(local=g, mistral=m)
    notes = []
    _importer(qtbot, v, lambda f: notes.append(
        (f.case_transcrire.isChecked(), f.note_transcrire.text())))
    assert notes == [(True, ui.NOTE_LOCAL)]
    assert g.lances_transcription == [v.reunion_affichee()]
    assert m.transcriptions == []                        # rien n'est envoyé


def test_reunion_transcrite_des_l_import_en_distant(qtbot, vue, mode_distant):
    m = FauxGestionnaireCRMistral()
    v = vue(mistral=m)
    notes = []
    _importer(qtbot, v, lambda f: notes.append(f.note_transcrire.text()))
    assert notes == [ui.NOTE_MISTRAL]
    assert m.transcriptions == [v.reunion_affichee()]


def test_case_decochee_aucun_traitement_et_choix_non_memorise(qtbot, vue, mode_distant):
    m = FauxGestionnaireCRMistral()
    v = vue(mistral=m)
    _importer(qtbot, v, lambda f: f.case_transcrire.setChecked(False))
    assert v.reunion_affichee() is not None and m.transcriptions == []
    cochee = []
    _importer(qtbot, v, lambda f: cochee.append(f.case_transcrire.isChecked()))
    assert cochee == [True]


def test_un_traitement_tourne_deja_la_reunion_importee_rejoint_la_file(
        qtbot, vue, dossier, dialogues, mode_distant):  # noqa: F811
    autre = reunion_importee(dossier, titre="Autre")
    m = FauxGestionnaireCRMistral(job=autre)
    v = vue(mistral=m)
    notes = []
    _importer(qtbot, v, lambda f: notes.append(f.note_transcrire.text()))
    assert notes == [f"{ui.NOTE_MISTRAL} Passera en 1ʳᵉ position dans la file."]
    assert len(lister_reunions(dossier)) == 2
    assert m.transcriptions == [] and dialogues == []
    assert v.file.rang(v.reunion_affichee()) == 1


def test_premier_envoi_refuse_garde_la_reunion(qtbot, vue, config_tmp, dialogues, mode_distant):
    config_tmp.set("mistral_confidentialite_acceptee", False)
    dialogues.reponse = False
    m = FauxGestionnaireCRMistral()
    v = vue(mistral=m)
    _importer(qtbot, v)
    assert dialogues[0][0] == "Envoyer cette réunion à Mistral ?"
    assert "1 piste" in dialogues[0][1]
    assert m.transcriptions == [] and v.reunion_affichee() is not None


def test_distant_sans_cle_import_possible_sans_transcription(qtbot, vue, mode_distant,
                                                             monkeypatch):
    m = FauxGestionnaireCRMistral(dispo=False)
    v = vue(mistral=m)
    assistants = []
    monkeypatch.setattr(v, "_ouvrir_assistant_mistral", lambda: assistants.append(1))
    vus = []

    def _regarder(f):
        vus.append((f.case_transcrire.isEnabled(), f.case_transcrire.isChecked(),
                    f.note_transcrire.text(), f.lien_mistral.isVisible()))

    _importer(qtbot, v, _regarder)
    assert vus == [(False, False, ui.NOTE_SANS_CLE, True)]
    assert v.reunion_affichee() is not None
    assert m.transcriptions == [] and assistants == []


def test_configurer_mistral_depuis_la_feuille_rend_la_case(qtbot, vue, mode_distant, monkeypatch):
    m = FauxGestionnaireCRMistral(dispo=False)
    v = vue(mistral=m)
    monkeypatch.setattr(v, "_ouvrir_assistant_mistral", lambda: setattr(m, "_dispo", True))
    _importer(qtbot, v, lambda f: f.lien_mistral.click())
    assert m.transcriptions == [v.reunion_affichee()]


def test_import_possible_pendant_un_enregistrement(qtbot, vue, mode_local):
    machine = MachineEtats()
    g = FauxGestionnaire()
    v = vue(machine=machine, local=g)
    machine.toggle_reunion()
    v.definir_etat_enregistrement(Mode.REUNION, 5)
    _importer(qtbot, v)
    assert g.lances_transcription == [v.reunion_affichee()]
    assert machine.mode is Mode.REUNION


# ── Feuille : date ──────────────────────────────────────────────────────────────

def test_date_future_refusee(qtbot, vue, dossier, mode_local):  # noqa: F811
    v = vue(local=FauxGestionnaire())

    def _action(f):
        assert f.bouton_importer.isEnabled() and not f.erreur_date.isVisible()
        f.champ_date.setDate(QDate.currentDate().addDays(3))
        assert f.erreur_date.isVisible() and not f.bouton_importer.isEnabled()
        f.reject()

    erreurs = _agir(qtbot, v, _action)
    v.importer_enregistrement(M4A)
    assert not erreurs, erreurs
    assert lister_reunions(dossier) == []


def test_analyse_n_ecrase_pas_une_date_deja_saisie(qtbot, vue, mode_local):
    f = ui.FeuilleImport(vue(), M4A, Path("/inutilise"), local=True,
                         mistral_pret=lambda: False, configurer_mistral=lambda: None)
    assert not f._analyse_faite            # son résultat attend la boucle d'événements
    f.champ_date.setDate(QDate(2026, 3, 2))
    qtbot.waitUntil(lambda: f._analyse_faite, timeout=5000)
    debut = f.debut()
    f.reject()
    lue = datetime.fromisoformat("2026-11-19T13:30:00+00:00").astimezone()
    assert debut == datetime(2026, 3, 2, lue.hour, lue.minute)      # l'heure vient du fichier


def test_molette_ne_change_pas_la_date(qtbot, vue, mode_local):
    from PySide6.QtGui import QWheelEvent
    v = vue(local=FauxGestionnaire())

    def _action(f):
        avant = f.debut()
        f.champ_date.setFocus()
        QApplication.sendEvent(f.champ_date, QWheelEvent(
            QPointF(5, 5), f.champ_date.mapToGlobal(QPointF(5, 5)), QPoint(), QPoint(0, 120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))
        assert f.debut() == avant
        f.reject()

    erreurs = _agir(qtbot, v, _action)
    v.importer_enregistrement(M4A)
    assert not erreurs, erreurs


# ── Annulation et sortie pendant la conversion ──────────────────────────────────

@pytest.fixture
def conversion_lente(monkeypatch):
    """Conversion qui ne finit pas d'elle-même : un vrai processus, donc à tuer."""
    import sys
    processus = []
    vrai = ffmpeg._lancer

    def _lent(_exe, *_args, annulation, sur_ligne=None, secrets=()):
        suivre = annulation._suivre
        annulation._suivre = lambda p: (processus.append(p) if p else None, suivre(p))
        vrai([sys.executable, "-u", "-c",
              "import time; print('out_time_us=1000000'); time.sleep(60)"],
             annulation, sur_ligne)

    monkeypatch.setattr(coeur, "executer_suivi", _lent)
    return processus


@pytest.mark.parametrize("sortie", ["annuler", "echap", "quitter"])
def test_sortir_pendant_la_conversion_tue_ffmpeg_et_ne_laisse_rien(
        qtbot, vue, dossier, mode_local, conversion_lente, sortie):  # noqa: F811
    g = FauxGestionnaire()
    v = vue(local=g)
    vus = []

    def _quand_ca_avance(f):
        if f.pourcentage.text() != "50 %":            # 1 s sur 2 : la barre suit ffmpeg
            QTimer.singleShot(10, lambda: _quand_ca_avance(f))
            return
        vus.append((f.zone_formulaire.isVisible(), f.bouton_importer.isVisible(),
                    f.bouton_annuler.isVisible()))
        if sortie == "annuler":
            f.bouton_annuler.click()
        elif sortie == "echap":
            qtbot.keyClick(f, Qt.Key.Key_Escape)
        else:
            f._boucle.quit()                          # ce que fait QApplication.quit()

    _importer(qtbot, v, lambda f: QTimer.singleShot(0, lambda: _quand_ca_avance(f)))

    assert vus == [(False, False, True)]
    assert conversion_lente and all(p.poll() is not None for p in conversion_lente)
    assert list(dossier.iterdir()) == []
    assert g.lances_transcription == []


# ── Fichiers refusés ────────────────────────────────────────────────────────────

def test_fichier_illisible_propose_d_en_choisir_un_autre(
        qtbot, vue, tmp_path, dialogues, monkeypatch, mode_local):
    abime = tmp_path / "abime.m4a"
    abime.write_bytes(b"rien d'audio" * 100)
    monkeypatch.setattr(ui, "choisir_fichier", lambda _p: M4A)
    v = vue(local=FauxGestionnaire())
    _importer(qtbot, v, source=abime)
    assert dialogues[0][0] == "Ce fichier n’est pas lisible"
    assert "abime.m4a" in dialogues[0][1] and "FLAC" in dialogues[0][1]
    assert v.reunion_affichee() is not None            # le second fichier, lui, est importé


def test_video_sans_son(qtbot, vue, dossier, dialogues, mode_local):  # noqa: F811
    dialogues.reponse = False
    v = vue(local=FauxGestionnaire())
    v.importer_enregistrement(ECHANTILLONS / "sans_son.mp4")
    assert [t for t, _d in dialogues] == ["Ce fichier ne contient pas de son"]
    assert lister_reunions(dossier) == []


def test_dossier_inaccessible_message_de_l_os(qtbot, vue, dialogues, monkeypatch, mode_local):
    def _refuser(*_a, **_k):
        raise PermissionError(13, "Permission denied", "/secret/chemin")

    monkeypatch.setattr(ui, "importer", _refuser)
    v = vue(local=FauxGestionnaire())
    _importer(qtbot, v)
    assert dialogues == [("L’import a échoué",
                          "Permission denied\nAucune réunion n’a été créée.")]


def test_filtre_du_selecteur_couvre_la_liste_unique():
    for ext in coeur.EXTENSIONS:
        assert f"*.{ext}" in ui.filtre_fichiers()


# ── Glisser-déposer ─────────────────────────────────────────────────────────────

def _mime(*chemins: Path) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(c)) for c in chemins])
    return mime


def _survoler(cible, mime) -> QDragEnterEvent:
    ev = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime,
                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(cible, ev)
    return ev


def _deposer(cible, mime) -> None:
    _survoler(cible, mime)                              # Qt n'a pas de dépôt sans survol
    QApplication.sendEvent(cible, QDropEvent(
        QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))


def test_depot_d_un_fichier(qtbot, vue, monkeypatch):
    v = vue()
    recus = []
    monkeypatch.setattr(rv_module, "demander_import",
                        lambda _p, _d, *, source, **_k: recus.append(source))
    assert _survoler(v, _mime(M4A)).isAccepted()
    assert v._voile_depot.isVisible() and v._voile_depot.geometry() == v.rect()
    _deposer(v, _mime(M4A))
    assert not v._voile_depot.isVisible()
    assert recus == []                                  # jamais depuis le dépôt lui-même
    qtbot.waitUntil(lambda: recus == [M4A])


def test_aucun_enfant_de_la_page_ne_capte_le_depot(qtbot, vue):
    """Un enfant qui accepte les dépôts les prend à la page : le voile disparaît quand le
    fichier passe dessus."""
    from PySide6.QtWidgets import QLineEdit, QWidget
    v = vue()
    captent = [w for w in v.findChildren(QWidget)
               if w.acceptDrops() and not isinstance(w, QLineEdit)]
    assert captent == []
    assert v._voile_depot.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_depot_de_plusieurs_fichiers_refuse(qtbot, vue, dossier, dialogues,  # noqa: F811
                                            monkeypatch):
    v = vue()
    imports = []
    monkeypatch.setattr(rv_module, "demander_import", lambda *_a, **k: imports.append(k))
    _deposer(v, _mime(M4A, ECHANTILLONS / "sinus.mp3", ECHANTILLONS / "sinus.wav"))
    qtbot.waitUntil(lambda: bool(dialogues or imports))
    assert imports == []
    assert dialogues[0] == ("Importez un fichier à la fois",
                            "Vous avez déposé 3 fichiers. Aucun n’a été importé.")
    assert lister_reunions(dossier) == []


def test_survol_sans_fichier_ignore(vue):
    v = vue()
    texte = QMimeData()
    texte.setText("bonjour")
    _survoler(v, texte)
    assert not v._voile_depot.isVisible()


# ── Entrées ─────────────────────────────────────────────────────────────────────

def test_bouton_de_la_barre_ouvre_le_selecteur(qtbot, config_tmp, dossier, monkeypatch):  # noqa: F811
    f = FenetrePrincipale(MachineEtats(), config_tmp)
    qtbot.addWidget(f)
    demandes = []
    monkeypatch.setattr(ui, "choisir_fichier", lambda p: demandes.append(p))
    f._barre.findChild(QPushButton, "boutonImporter").click()
    assert len(demandes) == 1


def test_lien_de_l_etat_vide_ouvre_le_selecteur(vue, monkeypatch):
    v = vue()
    demandes = []
    monkeypatch.setattr(ui, "choisir_fichier", lambda p: demandes.append(p))
    v._panneau_premiere.lien_import.linkActivated.emit("#importer")
    assert len(demandes) == 1
