"""Tests de ReunionView (refonte design v2) — porte la couverture
comportementale réunion de l'ancienne `HistoryView` (v1, disparue,
cf. tests/test_history_view.py) + les nouveaux comportements v2 : barre
d'action (bouton bascule) et ligne « en cours » (CHANGELOG_v2 §2/§3).
"""
from __future__ import annotations


import numpy as np
import pytest
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QObject, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QLabel, QWidget
from scipy.io import wavfile

from debrief_meet.core.config import Config
from debrief_meet.core.fichiers import MARQUEUR_EN_ATTENTE, chemin_cr_mistral, chemin_locuteurs
from debrief_meet.core.modes import MachineEtats, Mode
from debrief_meet.ui import actions_reunion as A
from debrief_meet.ui import reunion_view as rv_module
from debrief_meet.ui.menu_panneau import action_par_libelle
from debrief_meet.ui.panneau_reunion import ONGLET_CR, ONGLET_TRANSCRIPTION
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.generateur_cr_mistral import TACHE_CR, TACHE_TRANSCRIPTION
from debrief_meet.ui.capture_model import JOB_CR_MISTRAL
from debrief_meet.ui.reunion_view import ReunionView
from debrief_meet.ui.status_pill import HistoryState
from debrief_meet.ui.theme import C


@pytest.fixture
def machine(qapp):
    return MachineEtats()


class FauxGestionnaire(QObject):
    demarre = Signal(object)
    termine = Signal(object, object)
    echoue = Signal(object, str)

    def __init__(self, dispo=True, job=None, type_job="diarization", diar_prete=True):
        super().__init__()
        self._dispo = dispo
        self._job = job
        self._type_job = type_job
        self._diar_prete = diar_prete
        self.lances: list = []
        self.lances_transcription: list = []
        self.erreur = None                        # `derniere_erreur()` (docs/54 §4.8)

    def disponible(self):
        return self._dispo

    def derniere_erreur(self):
        return self.erreur

    def diarization_prete(self):
        return self._dispo and self._diar_prete

    def job_en_cours(self):
        return self._job

    def type_job_en_cours(self):
        return self._type_job if self._job is not None else None

    def dernier_termine(self):
        return None

    def lancer(self, chemin_md):
        self.lances.append(chemin_md)
        if self._job is not None:
            return False
        self._job = chemin_md
        return True

    def lancer_transcription(self, chemin_md):
        self.lances_transcription.append(chemin_md)
        if self._job is not None:
            return False
        self._job = chemin_md
        return True


class FauxGestionnaireCRMistral(QObject):
    """Miroir de FauxGestionnaire pour l'interco Mistral (docs/42).

    Porte les DEUX paires de signaux de fin du vrai gestionnaire : CR et
    transcription distante. Un double qui n'expose qu'une paire fait échouer le
    câblage de la vue, pas le test qui l'aurait mérité."""

    demarre = Signal(object)
    termine = Signal(object, object)
    echoue = Signal(object, str)
    transcription_terminee = Signal(object, object)
    transcription_echouee = Signal(object, str)

    def __init__(self, dispo=True, job=None, tache=TACHE_CR):
        super().__init__()
        self._dispo = dispo
        self._job = job
        self._tache = tache if job is not None else None
        self.lances: list = []
        self.prompts: list = []
        self.transcriptions: list = []
        self.erreur = None                        # `derniere_erreur()` (docs/54 §4.8)

    def disponible(self):
        return self._dispo

    def derniere_erreur(self):
        return self.erreur

    def job_en_cours(self):
        return self._job

    def tache_en_cours(self):
        return self._tache

    def lancer(self, chemin_md, prompt=None, tache=TACHE_CR):
        self.lances.append(chemin_md)
        self.prompts.append(prompt)
        if self._job is not None:
            return False
        self._job = chemin_md
        self._tache = tache
        return True

    def lancer_transcription(self, chemin_md):
        self.transcriptions.append(chemin_md)
        return self.lancer(chemin_md, tache=TACHE_TRANSCRIPTION)


def _config(tmp_path):
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path))
    return cfg


def _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00", avec_systeme=True):
    dossier = tmp_path / nom
    dossier.mkdir(exist_ok=True)
    md = dossier / "transcription.md"
    md.write_text("# brouillon", encoding="utf-8")
    n = 16000
    wavfile.write(dossier / "moi.wav", 16000, np.zeros(n, dtype=np.int16))
    if avec_systeme:
        wavfile.write(dossier / "systeme.wav", 16000, np.zeros(n, dtype=np.int16))
    return md


def _reunion_en_attente(tmp_path, nom="2026-03-03_09-00-00", avec_audio=True):
    dossier = tmp_path / nom
    dossier.mkdir(exist_ok=True)
    md = dossier / "transcription.md"
    md.write_text(f"# Réunion — {nom}\n\n> {MARQUEUR_EN_ATTENTE}\n\n", encoding="utf-8")
    if avec_audio:
        n = 16000
        wavfile.write(dossier / "moi.wav", 16000, np.zeros(n, dtype=np.int16))
        wavfile.write(dossier / "systeme.wav", 16000, np.zeros(n, dtype=np.int16))
    return md


def _selectionner_md(vue: ReunionView, md) -> None:
    """Sélectionne UNE réunion par son chemin (via la liste, comme un clic)."""
    vue._liste.clearSelection()
    row = vue._modele.ligne_pour_chemin(md)
    vue._liste.selectionModel().select(
        vue._proxy.mapFromSource(vue._modele.index(row, 0)),
        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)


def _barre(vue: ReunionView, md=None) -> A.BarreActions:
    """Barre d'actions affichée par le panneau pour `md` (ou la sélection courante)."""
    if md is not None:
        _selectionner_md(vue, md)
    detail = vue._panneau.detail()
    assert detail is not None, "aucune réunion dans le panneau"
    return detail.barre


def _menu_plus(vue: ReunionView, md=None):
    if md is not None:
        _selectionner_md(vue, md)
    return vue._panneau.menu_plus()


def _entree(barre: A.BarreActions, libelle: str) -> A.EntreeMenu | None:
    return next((e for e in barre.menu if e.libelle == libelle), None)


def test_listing_exclut_locuteurs(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    chemin_locuteurs(md).write_text("loc", encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    assert vue._modele.rowCount() == 1


# ── Diarization / transcription déléguées ───────────────────────────────────────

def test_generer_delegue_au_gestionnaire(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaire()
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=g)
    vue._generer(md)
    assert g.lances == [md]


def test_generer_refuse_si_non_configuree(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaire(diar_prete=False)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=g)
    vue._generer(md)
    assert g.lances == []


def test_generer_sans_audio_affiche_message(qapp, machine, tmp_path, monkeypatch):
    dossier = tmp_path / "2026-01-01_10-00-00"
    dossier.mkdir()
    md = dossier / "transcription.md"
    md.write_text("#", encoding="utf-8")
    g = FauxGestionnaire()
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=g)
    appels = []
    monkeypatch.setattr(rv_module.dialogues, "avertir", lambda *a, **k: appels.append(a))
    vue._generer(md)
    assert appels
    assert g.lances == []


def test_transcrire_delegue_au_gestionnaire(qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path)
    g = FauxGestionnaire()
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=g)
    vue._transcrire(md)
    assert g.lances_transcription == [md]


# ── Suppressions ─────────────────────────────────────────────────────────────

def test_supprimer_audio_retire_les_pistes(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    vue._supprimer_audio_un(md)
    assert not md.with_name("moi.wav").exists()
    assert not md.with_name("systeme.wav").exists()
    assert md.exists()


def test_tout_supprimer_retire_md_locuteurs_audio(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    loc = chemin_locuteurs(md)
    loc.write_text("loc", encoding="utf-8")
    moi = md.with_name("moi.wav")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    vue._tout_supprimer_un(md)
    assert not md.exists()
    assert not loc.exists()
    assert not moi.exists()
    assert not md.parent.exists()   # le dossier entier de la réunion a disparu (docs/43 §8)


def test_tout_supprimer_retire_aussi_le_cr_mistral(qapp, machine, tmp_path, monkeypatch):
    """Le CR Mistral (`*_CR.md`, docs/42) est un dérivé de la réunion — il doit
    disparaître avec elle, comme le débrief locuteurs."""
    md = _reunion_avec_audio(tmp_path)
    cr = chemin_cr_mistral(md)
    cr.write_text("# CR — Sujet — 2026-01-01", encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    vue._tout_supprimer_un(md)
    assert not md.exists()
    assert not cr.exists()


def test_tout_supprimer_retire_aussi_le_sidecar_bluemind(qapp, machine, tmp_path, monkeypatch):
    """Le sidecar d'association BlueMind (`*.bluemind.json`, docs/40) est un dérivé
    de la réunion — il doit disparaître avec elle."""
    from debrief_meet.core.bluemind import association as bluemind_association
    md = _reunion_avec_audio(tmp_path)
    sidecar = bluemind_association.chemin_sidecar(md)
    sidecar.write_text('{"event_uid": "x", "cal_uid": "y"}', encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    vue._tout_supprimer_un(md)
    assert not md.exists()
    assert not sidecar.exists()


def test_suppression_de_masse_sur_selection(qapp, machine, tmp_path, monkeypatch):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue._liste.selectAll()
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    vue._tout_supprimer(a)
    assert not a.exists() and not b.exists()


# ── Sélection programmatique + rafraîchissement live ────────────────────────────

def test_selectionner_reunion_cible_la_bonne_ligne(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    cible = _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue.selectionner_reunion(cible)
    assert vue._chemins_selectionnes() == [cible]


def test_refresh_voit_nouvelle_reunion(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    assert vue._modele.rowCount() == 1
    _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    vue.recharger()
    assert vue._modele.rowCount() == 2


# ── Copie brute (plus jamais de préfixe prompt/lexique, 2026-08-21) ──────────

def _md_simple(tmp_path, nom="2026-01-01_10-00-00", corps="ligne de transcription"):
    md = tmp_path / f"{nom}.md"
    md.write_text(f"# Réunion\n\n{corps}", encoding="utf-8")
    return md


def test_copier_reste_brut_meme_avec_prompt_actif(qapp, machine, tmp_path):
    """Prompt actif ET lexique actif (défauts) : la copie reste le contenu tel quel."""
    from tests.fakes.adapters import PressePapiersFake
    md = _md_simple(tmp_path)
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "P", "contenu": "Fais un CR."}])
    cfg.set("prompt_actif", 0)
    pp = PressePapiersFake()
    vue = ReunionView(cfg, machine, presse_papiers=pp, gestionnaire=FauxGestionnaire())
    vue._copier(md)
    assert pp.dernier == md.read_text(encoding="utf-8")
    assert "Fais un CR." not in pp.dernier
    assert "Corrections de transcription" not in pp.dernier


def test_copier_prefere_la_version_diarizee_brute(qapp, machine, tmp_path):
    from tests.fakes.adapters import PressePapiersFake
    md = _md_simple(tmp_path)
    chemin_locuteurs(md).write_text("# Locuteurs\n\nMoi : salut", encoding="utf-8")
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "P", "contenu": "Résume."}])
    cfg.set("prompt_actif", 0)
    pp = PressePapiersFake()
    vue = ReunionView(cfg, machine, presse_papiers=pp, gestionnaire=FauxGestionnaire())
    vue._copier(md)
    assert pp.dernier == "# Locuteurs\n\nMoi : salut"


# ── CR Mistral (docs/42) ─────────────────────────────────────────────────────

def test_generer_cr_mistral_delegue_au_gestionnaire(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)   # évite la boîte de confirmation
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    vue._generer_cr_mistral(md)
    assert g.lances == [md]


def test_generer_cr_mistral_demande_confirmation_au_premier_envoi(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    assert cfg.get("mistral_confidentialite_acceptee") is False
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: False)
    vue._generer_cr_mistral(md)
    assert g.lances == []                                # refusé → pas lancé
    assert cfg.get("mistral_confidentialite_acceptee") is False


def test_generer_cr_mistral_confirmation_acceptee_memorisee(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    vue._generer_cr_mistral(md)
    assert g.lances == [md]
    assert cfg.get("mistral_confidentialite_acceptee") is True


def test_generer_cr_mistral_refuse_si_indisponible(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral(dispo=False)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    vue._generer_cr_mistral(md)
    assert g.lances == []


# ── Copier le fichier de la transcription ────────────────────────────────────

def test_copier_fichier_pose_transcription_md(qapp, machine, tmp_path):
    """Toujours `transcription.md` lui-même — jamais la version diarizée."""
    from tests.fakes.adapters import PressePapiersFake
    md = _md_simple(tmp_path)
    chemin_locuteurs(md).write_text("# Locuteurs\n\nMoi : salut", encoding="utf-8")
    pp = PressePapiersFake()
    vue = ReunionView(_config(tmp_path), machine, presse_papiers=pp,
                      gestionnaire=FauxGestionnaire())
    vue._copier_fichier(md)
    assert pp.fichiers_copies == [md]
    assert pp.historique == []      # référence de fichier, pas de texte


def test_copier_fichier_ignore_un_chemin_absent(qapp, machine, tmp_path):
    from tests.fakes.adapters import PressePapiersFake
    pp = PressePapiersFake()
    vue = ReunionView(_config(tmp_path), machine, presse_papiers=pp,
                      gestionnaire=FauxGestionnaire())
    vue._copier_fichier(tmp_path / "absent.md")
    assert pp.fichiers_copies == []


def test_copier_cr_copie_le_contenu_brut_sans_prefixe(qapp, machine, tmp_path):
    from tests.fakes.adapters import PressePapiersFake
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text("# CR — Point\n\ncontenu", encoding="utf-8")
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "P", "contenu": "Fais un CR."}])
    cfg.set("prompt_actif", 0)                       # le prompt actif ne doit PAS préfixer
    pp = PressePapiersFake()
    vue = ReunionView(cfg, machine, presse_papiers=pp, gestionnaire=FauxGestionnaire())
    vue._copier_cr(md)
    assert pp.dernier == "# CR — Point\n\ncontenu"


# ── Copie du CR mise en forme (docs/51) ──────────────────────────────────────────

def _vue_avec_cr(machine, tmp_path, contenu: str):
    """Vue + presse-papiers espionné, sur une réunion dont le CR contient `contenu`."""
    from tests.fakes.adapters import PressePapiersFake
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text(contenu, encoding="utf-8")
    pp = PressePapiersFake()
    vue = ReunionView(_config(tmp_path), machine, presse_papiers=pp,
                      gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    return vue, pp, md


def test_copier_cr_mis_en_forme_pose_html_et_repli_texte(qapp, machine, tmp_path):
    """Les deux flavors partent ensemble : le HTML pour un éditeur riche, le markdown
    source en repli — c'est lui que reçoit un éditeur markdown ou un champ simple."""
    vue, pp, md = _vue_avec_cr(machine, tmp_path, "**PARTICIPANTS **\n- Untel")
    vue._copier_cr_mis_en_forme(md)
    assert "<strong>PARTICIPANTS</strong>" in pp.dernier_html
    assert "<li>Untel</li>" in pp.dernier_html
    assert pp.dernier == "**PARTICIPANTS **\n- Untel"    # repli = le markdown, intact


def test_copier_cr_brut_ne_pose_aucun_html(qapp, machine, tmp_path):
    """La copie brute reste strictement ce qu'elle était : aucune flavor HTML, sinon
    coller dans un éditeur markdown donnerait des balises."""
    vue, pp, md = _vue_avec_cr(machine, tmp_path, "**TITRE **")
    vue._copier_cr(md)
    assert pp.historique_html == []
    assert pp.dernier == "**TITRE **"


def test_copie_riche_ignore_une_reunion_sans_cr(qapp, machine, tmp_path):
    from tests.fakes.adapters import PressePapiersFake
    md = _reunion_avec_audio(tmp_path)
    pp = PressePapiersFake()
    vue = ReunionView(_config(tmp_path), machine, presse_papiers=pp,
                      gestionnaire=FauxGestionnaire())
    vue._copier_cr_mis_en_forme(md)
    assert pp.historique_html == [] and pp.historique == []


# ── Colonne 0 : icône du traitement a posteriori en cours ────────────────────────

def _image_col0(vue, row=0):
    icone = vue._modele.data(vue._modele.index(row, 0), Qt.ItemDataRole.DecorationRole)
    return icone.pixmap(16, 16).toImage()


def _image_attendue(nom, couleur=C.JOB):
    return icone_svg_teintee(icone_phosphor(nom), couleur, 16).pixmap(16, 16).toImage()


def test_icone_ligne_suit_le_job_de_transcription(qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path)
    vue = ReunionView(_config(tmp_path), machine,
                      gestionnaire=FauxGestionnaire(job=md, type_job="transcription"))
    assert _image_col0(vue) == _image_attendue("file-text")


def test_icone_ligne_suit_le_job_de_diarization(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine,
                      gestionnaire=FauxGestionnaire(job=md, type_job="diarization"))
    assert _image_col0(vue) == _image_attendue("users")


def test_icone_ligne_suit_le_job_cr_mistral(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral(job=md))
    assert _image_col0(vue) == _image_attendue("notebook")


def test_icone_ligne_revient_a_reunion_a_la_fin_du_job(qapp, machine, tmp_path):
    """Les gestionnaires remettent `_job_en_cours` à None AVANT d'émettre `termine` :
    le handler de la vue doit donc voir « plus de job » et repeindre l'icône neutre."""
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral(job=md)
    # La vue n'est pas affichée → `_sur_cr_mistral_termine` ne montre aucun dialogue.
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=g)
    assert _image_col0(vue) == _image_attendue("notebook")

    g._job = None
    g.termine.emit(md, chemin_cr_mistral(md))
    assert _image_col0(vue) == _image_attendue("users-three", C.INK400)


def test_icone_ligne_neutre_sans_aucun_job(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    assert _image_col0(vue) == _image_attendue("users-three", C.INK400)


def test_job_mistral_prime_sur_le_gestionnaire_local(qapp, machine, tmp_path):
    """Ordre documenté par `_job_en_cours` : Mistral d'abord. Les deux gestionnaires
    sont exclusifs en pratique, mais si les deux se déclaraient occupés il faut un
    gagnant stable, pas une icône qui dépend de l'ordre des attributs."""
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine,
                      gestionnaire=FauxGestionnaire(job=md, type_job="diarization"),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral(job=md))
    assert _image_col0(vue) == _image_attendue("notebook")


# ── Régénération : confirmation de remplacement quand un CR existe ────────────────

def test_regenerer_cr_existant_demande_confirmation(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    titres = []

    def _confirmer(*_a, **k):
        titres.append(k.get("titre", ""))
        return True

    monkeypatch.setattr(rv_module.dialogues, "confirmer", _confirmer)
    vue._generer_cr_mistral(md)
    assert any("remplacer" in t.lower() for t in titres)
    assert g.lances == [md]


def test_regenerer_cr_refuse_ne_lance_rien(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: False)
    vue._generer_cr_mistral(md)
    assert g.lances == []


def test_pas_de_confirmation_de_remplacement_sans_cr(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    appels = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *a, **k: appels.append(k) or True)
    vue._generer_cr_mistral(md)
    assert appels == []                              # ni remplacement ni confidentialité (acceptée)
    assert g.lances == [md]


def test_cr_mistral_termine_sans_dialogue_le_panneau_montre_le_cr(
        qapp, machine, tmp_path, monkeypatch):
    """docs/54 §4.9 : plus de « CR généré — Ouvrir » — le panneau montre le CR."""
    md = _reunion_avec_audio(tmp_path)
    sortie = md.with_name("CR.md")
    sortie.write_text("# CR\n\nDécisions prises.", encoding="utf-8")
    g = FauxGestionnaireCRMistral()
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    vue.show()
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *a, **k: pytest.fail("aucun dialogue à la fin d'un CR"))
    monkeypatch.setattr(vue, "_ouvrir", lambda c: pytest.fail("rien ne s'ouvre tout seul"))
    _selectionner_md(vue, md)
    vue._sur_cr_mistral_termine(md, sortie)
    assert vue._panneau.detail().etat is HistoryState.CR_DISPONIBLE
    assert "Décisions prises" in vue._panneau.apercu.toPlainText()
    # Le CR généré ne doit PAS apparaître comme une ligne fantôme dans l'Historique
    # (sans date/durée, impossible à associer ou diariser) — cf. core/fichiers.py
    # lister_enregistrements, qui l'exclut comme les fichiers _locuteurs.md.
    assert vue._modele.rowCount() == 1


def test_cr_mistral_echoue_affiche_le_bandeau_sans_dialogue(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral()
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    vue.show()
    monkeypatch.setattr(rv_module.dialogues, "avertir",
                        lambda *a, **k: pytest.fail("plus d'avertir() bloquant (§4.8)"))
    _selectionner_md(vue, md)
    vue._sur_cr_mistral_echoue(md, "clé invalide")
    assert not vue._panneau.bandeau.isHidden()
    assert "clé invalide" in vue._panneau.bandeau.texte.text()


# ── Proposition d'association BlueMind avant le CR (docs/42 + docs/40 §6) ───────

class FauxDialogAssociation:
    """Substitut de `DialogAssociationBluemind` : `issue` décide de la sortie simulée
    (« associer » / « ignorer » / « annuler ») sans ouvrir de fenêtre."""

    from PySide6.QtWidgets import QDialog as _QDialog
    DialogCode = _QDialog.DialogCode
    instances: list = []

    issue = "associer"
    nouveau_chemin = None            # chemin renvoyé après « associer » (renommage simulé)

    def __init__(self, chemin_md, store, parent=None, *, synchro=None, contexte_cr=False):
        self.chemin_md_initial = chemin_md
        self.store = store
        self.synchro = synchro
        self.contexte_cr = contexte_cr
        FauxDialogAssociation.instances.append(self)

    @property
    def chemin_md(self):
        return FauxDialogAssociation.nouveau_chemin or self.chemin_md_initial

    @property
    def association_ignoree(self):
        return FauxDialogAssociation.issue == "ignorer"

    def exec(self):
        if FauxDialogAssociation.issue == "annuler":
            return self.DialogCode.Rejected
        return self.DialogCode.Accepted


@pytest.fixture
def faux_dialog_association(monkeypatch):
    """Remplace le dialogue F1 (import tardif → résolu à l'appel) et remet à zéro l'état
    de classe entre les tests."""
    FauxDialogAssociation.instances = []
    FauxDialogAssociation.issue = "associer"
    FauxDialogAssociation.nouveau_chemin = None
    monkeypatch.setattr("debrief_meet.ui.bluemind_association.DialogAssociationBluemind",
                        FauxDialogAssociation)
    return FauxDialogAssociation


def _vue_cr_avec_bluemind(tmp_path, machine, store=None, synchro=None):
    """Vue prête pour le flux CR : confidentialité déjà acceptée (isole la proposition)."""
    cfg = _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    g = FauxGestionnaireCRMistral()
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), store_bluemind=store,
                      gestionnaire_cr_mistral=g, synchro_bluemind=synchro)
    return vue, g


def _store_correspondant(tmp_path, nom="2026-01-01_10-00-00"):
    from datetime import datetime
    debut = datetime(2026, 1, 1, 10, 0)
    return _store_avec_evenement(
        tmp_path, int(debut.timestamp() * 1000), int(debut.timestamp() * 1000) + 1800_000)


def test_cr_sans_store_bluemind_ne_propose_rien(qapp, machine, tmp_path, faux_dialog_association):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine)          # store_bluemind=None
    vue._generer_cr_mistral(md)
    assert faux_dialog_association.instances == []
    assert g.lances == [md]


def test_cr_sans_correspondance_propose_quand_meme_la_feuille(qapp, machine, tmp_path,
                                                             faux_dialog_association):
    """docs/54 §4.6 : sans événement correspondant, la feuille s'ouvre quand même — elle
    affiche « Aucun événement à cette heure-là » avec « Voir toute la journée » et
    « Générer sans associer » (c'est elle qui sait, après la resynchro)."""
    from datetime import datetime
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    loin = datetime(2026, 6, 1, 10, 0)
    store = _store_avec_evenement(
        tmp_path, int(loin.timestamp() * 1000), int(loin.timestamp() * 1000) + 1800_000)
    faux_dialog_association.issue = "ignorer"            # « Générer sans associer »
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=store)
    vue._generer_cr_mistral(md)
    assert len(faux_dialog_association.instances) == 1
    assert faux_dialog_association.instances[0].contexte_cr is True
    assert g.lances == [md]


def test_cr_bluemind_non_configure_ne_propose_rien(qapp, machine, tmp_path,
                                                   faux_dialog_association):
    """En vrai, `__main__` construit la réplique même sans compte BlueMind : c'est la
    configuration de la synchro qui décide, sinon chaque CR passerait par la feuille."""
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path),
                                   synchro=_FausseSynchroNonConfiguree())
    vue._generer_cr_mistral(md)
    assert faux_dialog_association.instances == []
    assert g.lances == [md]


class _FausseSynchroNonConfiguree:
    def configuree(self):
        return False


def test_cr_deja_associee_ne_propose_rien(qapp, machine, tmp_path, faux_dialog_association):
    from debrief_meet.core.bluemind.association import Association, ecrire
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    ecrire(md, Association(event_uid="e1", cal_uid="cal", titre="Point projet X",
                           debut="2026-01-01T10:00:00", invites=[]))
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    vue._generer_cr_mistral(md)
    assert faux_dialog_association.instances == []
    assert g.lances == [md]


def test_cr_propose_lassociation_si_correspondance(qapp, machine, tmp_path, faux_dialog_association):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    vue._generer_cr_mistral(md)
    assert len(faux_dialog_association.instances) == 1
    dlg = faux_dialog_association.instances[0]
    assert dlg.contexte_cr is True                 # variante à 3 boutons
    assert dlg.store is vue._store_bluemind
    assert g.lances == [md]


def test_cr_lance_sur_le_nouveau_chemin_apres_renommage(qapp, machine, tmp_path,
                                                        faux_dialog_association):
    """« Associer » applique le titre → le dossier est renommé : le job doit porter sur le
    nouveau chemin, sinon il travaillerait sur un dossier disparu (docs/43 §6.1)."""
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    nouveau_dossier = tmp_path / "2026-01-01_10-00-00_Point-projet-X"
    md.parent.rename(nouveau_dossier)
    faux_dialog_association.nouveau_chemin = nouveau_dossier / "transcription.md"
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    vue._generer_cr_mistral(md)
    assert g.lances == [nouveau_dossier / "transcription.md"]


def test_cr_repli_sur_le_chemin_dorigine_si_nouveau_absent(qapp, machine, tmp_path,
                                                           faux_dialog_association):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    faux_dialog_association.nouveau_chemin = tmp_path / "jamais-cree" / "transcription.md"
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    vue._generer_cr_mistral(md)
    assert g.lances == [md]


def test_cr_sans_association_lance_quand_meme(qapp, machine, tmp_path, faux_dialog_association):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    faux_dialog_association.issue = "ignorer"
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    vue._generer_cr_mistral(md)
    assert g.lances == [md]


def test_cr_annule_ne_lance_rien(qapp, machine, tmp_path, faux_dialog_association):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    faux_dialog_association.issue = "annuler"
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    vue._generer_cr_mistral(md)
    assert g.lances == []


def test_association_proposee_avant_la_confidentialite(qapp, machine, tmp_path, monkeypatch,
                                                       faux_dialog_association):
    """Ordre voulu : l'association change ce qui part chez Mistral, donc elle passe avant
    la confirmation d'envoi du premier usage."""
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    cfg = _config(tmp_path)                       # confidentialité PAS encore acceptée
    g = FauxGestionnaireCRMistral()
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_correspondant(tmp_path), gestionnaire_cr_mistral=g)
    ordre = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *a, **k: (ordre.append("confidentialite"), True)[1])
    exec_initial = FauxDialogAssociation.exec
    monkeypatch.setattr(FauxDialogAssociation, "exec",
                        lambda self: (ordre.append("association"), exec_initial(self))[1])
    vue._generer_cr_mistral(md)
    assert ordre == ["association", "confidentialite"]
    assert g.lances == [md]


def test_confidentialite_refusee_apres_association_ne_lance_rien(qapp, machine, tmp_path,
                                                                 monkeypatch,
                                                                 faux_dialog_association):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    cfg = _config(tmp_path)
    g = FauxGestionnaireCRMistral()
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_correspondant(tmp_path), gestionnaire_cr_mistral=g)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: False)
    vue._generer_cr_mistral(md)
    assert len(faux_dialog_association.instances) == 1   # l'association a bien été proposée
    assert g.lances == []


def test_cr_reentrance_bloquee_pendant_la_proposition(qapp, machine, tmp_path, monkeypatch,
                                                      faux_dialog_association):
    """Le dialogue (et l'attente de sync) laissent tourner l'event loop : un 2ᵉ clic ne
    doit pas rentrer une deuxième fois dans le flux."""
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    imbrique = []

    def exec_qui_reclique(self):
        vue._generer_cr_mistral(md)               # simule le second clic
        imbrique.append(len(faux_dialog_association.instances))
        return self.DialogCode.Accepted

    monkeypatch.setattr(FauxDialogAssociation, "exec", exec_qui_reclique)
    vue._generer_cr_mistral(md)
    assert imbrique == [1]                        # aucun dialogue supplémentaire
    assert g.lances == [md]                       # un seul lancement


def test_cr_la_feuille_recoit_la_synchro(qapp, machine, tmp_path, faux_dialog_association):
    """La resynchro forcée (attente intégrée) est faite par la feuille : elle doit
    recevoir la synchro de la vue."""
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    synchro = _FausseSynchroConfiguree()
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path),
                                   synchro=synchro)
    vue._generer_cr_mistral(md)
    assert faux_dialog_association.instances[0].synchro is synchro
    assert g.lances == [md]


class _FausseSynchroConfiguree:
    def configuree(self):
        return True


def test_pas_de_sync_si_reunion_deja_associee(qapp, machine, tmp_path, monkeypatch,
                                              faux_dialog_association):
    """Rien à proposer → aucune attente réseau imposée à l'utilisateur."""
    from debrief_meet.core.bluemind.association import Association, ecrire
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    ecrire(md, Association(event_uid="e1", cal_uid="cal", titre="T",
                           debut="2026-01-01T10:00:00", invites=[]))
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path),
                                   synchro=_FausseSynchroConfiguree())
    vue._generer_cr_mistral(md)
    assert faux_dialog_association.instances == []      # ni feuille, ni attente
    assert g.lances == [md]


# ── Ligne « en cours » (CHANGELOG_v2 §3) ─────────────────────────────────────

def test_ligne_en_cours_inseree_en_tete(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    assert vue._modele.rowCount() == 1
    vue.definir_etat_enregistrement(Mode.REUNION, 5)
    assert vue._modele.rowCount() == 2
    idx_etat = vue._modele.index(0, 4)
    assert vue._modele.data(idx_etat, Qt.ItemDataRole.UserRole) == HistoryState.EN_COURS
    idx_titre = vue._modele.index(0, 1)
    assert vue._modele.data(idx_titre) == "Réunion en cours"


def test_ligne_en_cours_disparait_a_l_arret(qapp, machine, tmp_path):
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue.definir_etat_enregistrement(Mode.REUNION, 5)
    assert vue._modele.rowCount() == 1
    vue.definir_etat_enregistrement(Mode.IDLE, 0)
    assert vue._modele.rowCount() == 0


def test_reunion_active_pas_de_ligne_en_double(qapp, machine, tmp_path):
    """Régression : pendant l'enregistrement, le `transcription.md` de la réunion
    active existe déjà sur disque — il ne doit PAS s'afficher en plus de la ligne
    « en cours » (doublon constaté en test manuel le 2026-07-27)."""
    active = _reunion_avec_audio(tmp_path, nom="2026-07-27_19-02-11")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    assert vue._modele.rowCount() == 1              # avant démarrage : ligne normale

    vue.definir_reunion_active(active)              # signal reunion_demarree
    vue.definir_etat_enregistrement(Mode.REUNION, 9)

    assert vue._modele.rowCount() == 1              # « en cours » seule, pas de doublon
    assert vue._modele.info_ligne(0).en_cours
    # La ligne « En cours » porte le titre explicite de la réunion active (ici le H1
    # « brouillon » de la fixture), docs/54 §4.5.
    assert vue._modele.data(vue._modele.index(0, 1)) == "brouillon"


def test_reunion_active_reapparait_a_l_arret(qapp, machine, tmp_path):
    active = _reunion_avec_audio(tmp_path, nom="2026-07-27_19-02-11")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue.definir_reunion_active(active)
    vue.definir_etat_enregistrement(Mode.REUNION, 9)
    assert vue._modele.rowCount() == 1

    # Fin d'enregistrement : `machine.mode_change` → IDLE remet l'état au repos.
    vue._sur_mode_change_surveillance(Mode.IDLE)
    vue.definir_etat_enregistrement(Mode.IDLE, 0)

    assert vue._modele.rowCount() == 1
    assert vue._modele.chemin_a_la_ligne(0) == active   # redevenue une ligne normale


def test_reunion_active_n_exclut_pas_les_autres(qapp, machine, tmp_path):
    autre = _reunion_avec_audio(tmp_path, nom="2026-07-26_10-00-00")
    active = _reunion_avec_audio(tmp_path, nom="2026-07-27_19-02-11")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())

    vue.definir_reunion_active(active)
    vue.definir_etat_enregistrement(Mode.REUNION, 9)

    # « en cours » + l'autre réunion (l'active est exclue, pas les voisines)
    assert vue._modele.rowCount() == 2
    assert vue._modele.chemin_a_la_ligne(1) == autre


# ── Interco BlueMind — F1 (docs/40 §6) ──────────────────────────────────────

def _store_avec_evenement(tmp_path, debut_ms, fin_ms, titre="Point projet X"):
    from debrief_meet.core.bluemind.store import Evenement, StoreCalendrier
    store = StoreCalendrier(tmp_path / "bm.sqlite3")
    store.upsert_evenements([Evenement(
        uid="evt-1", cal_uid="cal:Default:u1", debut_ms=debut_ms, fin_ms=fin_ms,
        journee_entiere=False, titre=titre, lieu="",
        organisateur={"nom": "Sylvain Garcia", "email": "sylvain@ex.com"},
        invites=[{"nom": "Jean Dupont", "email": "jean@ex.com", "part_status": "Accepted"}],
    )])
    return store


# ── Transcription distante seule (Mistral) — raccourci ⌘T / Ctrl+T ─────────────

def _raccourci_transcrire(vue: ReunionView):
    """Le QShortcut Ctrl+T porté par la table, ou None."""
    cible = QKeySequence(rv_module._RACCOURCI_TRANSCRIRE)
    for sc in vue._liste.findChildren(QShortcut):
        if sc.key() == cible:
            return sc
    return None


def _vue_transcription(tmp_path, machine, cfg=None, gestionnaire_cr=None):
    cfg = cfg or _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    g = gestionnaire_cr if gestionnaire_cr is not None else FauxGestionnaireCRMistral()
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    return vue, g, cfg


def _selectionner(vue: ReunionView, *rows: int) -> None:
    """Sélectionne des lignes en CUMULANT — `selectRow` remplacerait la sélection à
    chaque appel et le test « plusieurs réunions » n'en verrait jamais qu'une."""
    vue._liste.clearSelection()
    modele = vue._liste.selectionModel()
    for row in rows:
        modele.select(
            vue._proxy.index(row, 0),
            QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)


def test_raccourci_transcription_existe_sur_la_table_et_reste_local(qapp, machine, tmp_path):
    """`WidgetShortcut` : sinon le raccourci capterait aussi les Préférences, qui
    sont une PAGE de la même et unique fenêtre."""
    _reunion_en_attente(tmp_path)
    vue, _, _ = _vue_transcription(tmp_path, machine)
    sc = _raccourci_transcrire(vue)
    assert sc is not None, "aucun QShortcut Ctrl+T sur la table"
    assert sc.context() == Qt.ShortcutContext.WidgetShortcut


def test_raccourci_transcription_lance_reellement_le_job(qapp, machine, tmp_path):
    """Teste l'EFFET de l'activation, pas la présence du raccourci : un QShortcut
    dont le `activated` n'est branché à rien resterait vert au test ci-dessus."""
    md = _reunion_en_attente(tmp_path)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    _selectionner(vue, 0)

    _raccourci_transcrire(vue).activated.emit()

    assert g.transcriptions == [md]


def test_raccourci_sans_selection_avertit_et_ne_lance_rien(qapp, machine, tmp_path, monkeypatch):
    _reunion_en_attente(tmp_path)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    vue._liste.clearSelection()
    avertis = []
    monkeypatch.setattr(rv_module.dialogues, "avertir",
                        lambda *_a, **k: avertis.append(k.get("description", "")))

    _raccourci_transcrire(vue).activated.emit()

    assert g.transcriptions == []
    assert any("sélectionnez" in d.lower() for d in avertis)


def test_raccourci_refuse_explicitement_plusieurs_reunions(qapp, machine, tmp_path, monkeypatch):
    """Refus explicite (choix produit) : un seul job Mistral tourne à la fois et il
    n'y a pas de file — deviner laquelle des lignes part serait pire que ne rien faire."""
    _reunion_en_attente(tmp_path, nom="2026-03-03_09-00-00")
    _reunion_en_attente(tmp_path, nom="2026-03-04_09-00-00")
    vue, g, _ = _vue_transcription(tmp_path, machine)
    assert vue._modele.rowCount() >= 2
    _selectionner(vue, 0, 1)
    assert len(vue._chemins_selectionnes()) == 2
    avertis = []
    monkeypatch.setattr(rv_module.dialogues, "avertir",
                        lambda *_a, **k: avertis.append(k.get("description", "")))

    _raccourci_transcrire(vue).activated.emit()

    assert g.transcriptions == []
    assert any("une réunion à la fois" in d.lower() for d in avertis)


def test_transcription_distante_sans_audio_avertit(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_en_attente(tmp_path, avec_audio=False)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    avertis = []
    monkeypatch.setattr(rv_module.dialogues, "avertir",
                        lambda *_a, **k: avertis.append(k.get("description", "")))

    vue._transcrire_mistral(md)

    assert g.transcriptions == []
    assert any("aucun audio" in d.lower() for d in avertis)


def test_transcription_distante_en_attente_ne_demande_aucune_confirmation(
        qapp, machine, tmp_path, monkeypatch):
    """Rien à écraser : le placeholder « audio seul » n'est pas une transcription."""
    md = _reunion_en_attente(tmp_path)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: pytest.fail("confirmation inattendue"))

    vue._transcrire_mistral(md)

    assert g.transcriptions == [md]


def test_transcription_distante_remplacement_demande_confirmation(
        qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)          # a déjà un transcript
    vue, g, _ = _vue_transcription(tmp_path, machine)
    titres = []

    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: titres.append(k.get("titre", "")) or True)

    vue._transcrire_mistral(md)

    assert any("remplacer" in t.lower() for t in titres)
    assert g.transcriptions == [md]


def test_transcription_distante_remplacement_refuse_ne_lance_rien(
        qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *_a, **k: False)

    vue._transcrire_mistral(md)

    assert g.transcriptions == []


def test_confirmation_annonce_la_suppression_du_debrief_locuteurs(
        qapp, machine, tmp_path, monkeypatch):
    """Le pipeline supprime vraiment `locuteurs.md` (il décrit le texte remplacé) —
    la confirmation doit le dire, sinon la suppression est une surprise."""
    md = _reunion_avec_audio(tmp_path)
    chemin_locuteurs(md).write_text("**Alice :** ancien", encoding="utf-8")
    vue, _, _ = _vue_transcription(tmp_path, machine)
    descriptions = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: descriptions.append(k.get("description", "")) or True)

    vue._transcrire_mistral(md)

    assert any("locuteurs" in d.lower() for d in descriptions)


def test_confirmation_ne_parle_pas_des_locuteurs_sans_debrief(
        qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue, _, _ = _vue_transcription(tmp_path, machine)
    descriptions = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: descriptions.append(k.get("description", "")) or True)

    vue._transcrire_mistral(md)

    assert not any("locuteurs" in d.lower() for d in descriptions)


def test_consentement_confidentialite_demande_puis_memorise(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_en_attente(tmp_path)
    cfg = _config(tmp_path)                     # consentement NON accordé
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=(g := FauxGestionnaireCRMistral()))
    titres = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: titres.append(k.get("titre", "")) or True)

    vue._transcrire_mistral(md)

    assert any("mistral" in t.lower() for t in titres)
    assert cfg.get("mistral_confidentialite_acceptee") is True
    assert g.transcriptions == [md]


def test_consentement_refuse_ne_lance_rien(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_en_attente(tmp_path)
    cfg = _config(tmp_path)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=(g := FauxGestionnaireCRMistral()))
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *_a, **k: False)

    vue._transcrire_mistral(md)

    assert g.transcriptions == []
    assert cfg.get("mistral_confidentialite_acceptee") in (None, False)


def test_icone_de_ligne_pendant_une_transcription_distante(qapp, machine, tmp_path):
    """La ligne doit montrer l'opération QUI tourne : une transcription distante
    emprunte `file-text`, pas le `notebook` du CR."""
    md = _reunion_en_attente(tmp_path)
    g = FauxGestionnaireCRMistral(job=md, tache=TACHE_TRANSCRIPTION)
    vue, _, _ = _vue_transcription(tmp_path, machine, gestionnaire_cr=g)
    vue.recharger()
    assert vue._job_en_cours() == (md, "transcription")


def test_icone_de_ligne_pendant_un_cr_reste_celle_du_cr(qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path)
    g = FauxGestionnaireCRMistral(job=md, tache=TACHE_CR)
    vue, _, _ = _vue_transcription(tmp_path, machine, gestionnaire_cr=g)
    vue.recharger()
    assert vue._job_en_cours() == (md, JOB_CR_MISTRAL)


def test_transcription_terminee_sans_dialogue(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_en_attente(tmp_path)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    vue.show()
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: pytest.fail("plus de « Transcription terminée — Ouvrir »"))
    _selectionner_md(vue, md)
    md.write_text("# Réunion\n\n**Moi :** bonjour", encoding="utf-8")

    g.transcription_terminee.emit(md, md)

    assert vue._panneau.detail().etat is HistoryState.TRANSCRIT


def test_transcription_echouee_affiche_le_message_dans_le_bandeau(
        qapp, machine, tmp_path, monkeypatch):
    md = _reunion_en_attente(tmp_path)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    vue.show()
    monkeypatch.setattr(rv_module.dialogues, "avertir",
                        lambda *_a, **k: pytest.fail("plus d'avertir() bloquant (§4.8)"))
    _selectionner_md(vue, md)

    g.transcription_echouee.emit(md, "503 persistant")

    assert vue._panneau.bandeau.titre.text() == "La transcription a échoué"
    assert "503 persistant" in vue._panneau.bandeau.texte.text().replace("\u200b", "")


def test_raccourci_ignore_la_ligne_en_cours_denregistrement(qapp, machine, tmp_path, monkeypatch):
    """La ligne « en cours » a `Path()` pour chemin sentinelle (docs/43) : la
    sélectionner puis taper le raccourci ne doit pas lancer de job sur un chemin vide."""
    _reunion_en_attente(tmp_path)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    vue.definir_etat_enregistrement(Mode.REUNION, 5)
    _selectionner(vue, 0)                       # ligne 0 = l'enregistrement live
    avertis = []
    monkeypatch.setattr(rv_module.dialogues, "avertir",
                        lambda *_a, **k: avertis.append(k.get("description", "")))

    _raccourci_transcrire(vue).activated.emit()

    assert g.transcriptions == []
    assert any("sélectionnez" in d.lower() for d in avertis)


# ══ Panneau de détail (docs/54 §4.3) — tests d'EFFET portés de l'ancienne colonne ══

def test_panneau_affiche_la_reunion_selectionnee(qapp, machine, tmp_path):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    # Premier chargement : la plus récente est sélectionnée d'office.
    assert vue._panneau.detail().chemin == b
    _selectionner_md(vue, a)
    assert vue._panneau.detail().chemin == a
    assert vue._pile_detail.currentWidget() is vue._panneau


def test_panneau_vide_sans_selection(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue._liste.clearSelection()
    assert vue._pile_detail.currentWidget() is vue._vide


def test_rechargement_du_watcher_met_a_jour_le_panneau(qapp, machine, tmp_path):
    """Invariant 2026-08-24 : `recharger()` est le point unique ET rafraîchit le
    panneau. Un CR écrit par un job puis vu par le watcher doit changer l'action
    principale sans que l'utilisateur re-clique."""
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    assert _barre(vue, md).principale.libelle == "Générer le CR"
    chemin_cr_mistral(md).write_text("**CR **", encoding="utf-8")
    vue._sur_dossier_change(str(tmp_path))
    vue._timer_refresh.timeout.emit()          # fin du délai anti-rafale du watcher
    assert vue._panneau.detail().barre.principale.libelle == "Copier le CR"
    assert vue._panneau.detail().texte_cr == "**CR **"
    assert vue._chemins_selectionnes() == [md]  # la sélection survit au modelReset


def test_selection_suit_une_reunion_renommee_pendant_un_rechargement(qapp, machine, tmp_path):
    """Un renommage venu d'ailleurs (association, job) change le dossier : la
    sélection est retrouvée par le préfixe horodaté (docs/43 §16)."""
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    nouveau = md.parent.rename(tmp_path / "2026-01-01_10-00-00_point-projet") / "transcription.md"
    vue.recharger()
    assert vue._chemins_selectionnes() == [nouveau]


# ── Action principale selon l'état (clic réel sur le bouton du panneau) ─────────

def test_transcrit_clic_principal_genere_le_cr_avec_le_prompt_actif(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    _selectionner_md(vue, md)
    vue._panneau.principale.bouton.click()
    assert g.lances == [md]
    assert g.prompts == [None]                       # None → prompt actif (pipeline)


def test_fleche_generer_lance_avec_le_prompt_choisi_sans_changer_le_prompt_actif(
        qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "CR simple", "contenu": "Simple."},
                        {"titre": "CR détaillé", "contenu": "Détaillé."}])
    cfg.set("prompt_actif", 0)
    cfg.set("mistral_confidentialite_acceptee", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    _selectionner_md(vue, md)
    assert not vue._panneau.principale.fleche.isHidden()
    menu = vue._panneau.menu_principale()
    assert [a.text() for a in menu.actions()] == ["CR simple", "CR détaillé"]
    action_par_libelle(menu, "CR détaillé").trigger()
    assert g.lances == [md]
    assert g.prompts == ["Détaillé."]                # contenu du prompt choisi, ponctuel
    assert cfg.get("prompt_actif") == 0


def test_pas_de_fleche_avec_un_seul_prompt_exploitable(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "P1", "contenu": "Un."}, {"titre": "Vide", "contenu": "   "}])
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    _selectionner_md(vue, md)
    assert vue._panneau.principale.fleche.isHidden()
    assert vue._panneau.menu_principale() is None


def test_generer_le_cr_sans_cle_ouvre_l_assistant_mistral(qapp, machine, tmp_path, monkeypatch):
    """Jamais un bouton grisé : sans clé, le geste mène à l'assistant (§4.3)."""
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaireCRMistral(dispo=False)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=g)
    ouverts = []

    class FauxAssistant:
        def __init__(self, config, parent=None, etape=0):
            ouverts.append(config)

        def exec(self):
            g._dispo = True                          # la clé vient d'être posée
            return 1

    monkeypatch.setattr("debrief_meet.ui.assistant_mistral.AssistantMistral", FauxAssistant)
    _selectionner_md(vue, md)
    assert vue._panneau.principale.bouton.isEnabled()
    vue._panneau.principale.bouton.click()
    assert len(ouverts) == 1
    assert g.lances == []                            # l'assistant, pas un envoi
    # Au retour de l'assistant, le panneau propose le vrai « Générer le CR ».
    assert vue._panneau.detail().barre.principale.cle == A.GENERER_CR


def test_generer_le_cr_propose_l_association_avant_l_envoi(qapp, machine, tmp_path,
                                                          faux_dialog_association):
    """3ᵉ porte d'entrée de l'association (docs/42 §4.1), depuis le bouton du panneau."""
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    _selectionner_md(vue, md)
    vue._panneau.principale.bouton.click()
    assert len(faux_dialog_association.instances) == 1
    assert faux_dialog_association.instances[0].contexte_cr is True
    assert g.lances == [md]


def test_audio_seul_local_transcrit_sur_cet_ordinateur(qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path)
    g = FauxGestionnaire(diar_prete=False)           # diarization absente : sans effet
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=g,
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    assert _barre(vue, md).principale.libelle == "Transcrire"
    vue._panneau.principale.bouton.click()
    assert g.lances_transcription == [md]


def test_audio_seul_sans_audio_transcrire_inactif(qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path, avec_audio=False)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    principale = _barre(vue, md).principale
    assert principale.actif is False
    assert "aucun audio" in principale.tooltip.lower()
    assert not vue._panneau.principale.bouton.isEnabled()


def test_audio_seul_distant_transcrit_avec_mistral(qapp, machine, tmp_path, mode_distant):
    md = _reunion_en_attente(tmp_path)
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("mistral_confidentialite_acceptee", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    _selectionner_md(vue, md)
    vue._panneau.principale.bouton.click()
    assert g.transcriptions == [md]


def test_cr_en_cours_indicateur_a_la_place_du_bouton(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral(job=md))
    barre = _barre(vue, md)
    assert barre.principale is None
    assert barre.en_cours == "Génération du CR en cours…"
    assert vue._panneau.principale.isHidden()
    assert not vue._panneau.en_cours.isHidden()
    # Le panneau s'ouvre sur l'onglet du CR qui arrive.
    assert vue._panneau.onglet() == ONGLET_CR


def test_un_job_ailleurs_rend_l_action_principale_inactive(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    autre = tmp_path / "2026-01-01_10-00-00" / "transcription.md"
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(job=autre),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    principale = _barre(vue, md).principale
    assert principale.actif is False
    assert "cours" in principale.tooltip.lower()


# ── Copier le CR / la transcription (clics + toasts) ─────────────────────────────

def test_cr_disponible_clic_copie_mis_en_forme(qapp, machine, tmp_path):
    vue, pp, md = _vue_avec_cr(machine, tmp_path, "**TITRE **")
    _selectionner_md(vue, md)
    assert vue._panneau.principale.bouton.text() == "Copier le CR"
    vue._panneau.principale.bouton.click()
    assert "<strong>TITRE</strong>" in pp.dernier_html
    assert not vue._panneau.toast.isHidden()
    assert "mis en forme" in vue._panneau.toast.text()


def test_fleche_du_cr_propose_les_trois_formats(qapp, machine, tmp_path):
    vue, pp, md = _vue_avec_cr(machine, tmp_path, "**TITRE **\n- point")
    _selectionner_md(vue, md)
    menu = vue._panneau.menu_principale()
    assert [a.text() for a in menu.actions()] == ["Mis en forme", "Texte brut", "Markdown"]
    action_par_libelle(menu, "Markdown").trigger()
    assert pp.dernier == "**TITRE **\n- point" and pp.historique_html == []
    action_par_libelle(menu, "Texte brut").trigger()
    assert "**" not in pp.dernier and "TITRE" in pp.dernier and "point" in pp.dernier
    assert pp.historique_html == []
    action_par_libelle(menu, "Mis en forme").trigger()
    assert "<strong>TITRE</strong>" in pp.dernier_html


def test_copier_la_transcription_clic_copie_brut(qapp, machine, tmp_path):
    from tests.fakes.adapters import PressePapiersFake
    md = _reunion_avec_audio(tmp_path)
    pp = PressePapiersFake()
    vue = ReunionView(_config(tmp_path), machine, presse_papiers=pp, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    vue._panneau.copie.bouton.click()
    assert pp.dernier == md.read_text(encoding="utf-8")
    assert "Transcription copiée" in vue._panneau.toast.text()


def test_fleche_copier_la_transcription_fichier(qapp, machine, tmp_path):
    from tests.fakes.adapters import PressePapiersFake
    md = _reunion_avec_audio(tmp_path)
    pp = PressePapiersFake()
    vue = ReunionView(_config(tmp_path), machine, presse_papiers=pp, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    menu = vue._panneau.menu_copie()
    assert [a.text() for a in menu.actions()] == ["Texte", "Fichier transcription.md"]
    action_par_libelle(menu, "Fichier transcription.md").trigger()
    assert pp.fichiers_copies == [md]
    action_par_libelle(menu, "Texte").trigger()
    assert pp.dernier == md.read_text(encoding="utf-8")


def test_pas_de_copie_de_transcription_sur_un_audio_seul(qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    assert _barre(vue, md).copier_transcription is False
    assert vue._panneau.copie.isHidden()


def test_bouton_dossier_ouvre_le_dossier_de_la_reunion(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    ouverts = []
    monkeypatch.setattr(vue, "_ouvrir", ouverts.append)
    _selectionner_md(vue, md)
    vue._panneau.dossier.click()
    assert ouverts == [md.parent]


def test_ouvrir_dans_l_editeur_ouvre_le_fichier_de_l_onglet(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text("# CR\n\nrésumé", encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    ouverts = []
    monkeypatch.setattr(vue, "_ouvrir", ouverts.append)
    _selectionner_md(vue, md)
    assert vue._panneau.onglet() == ONGLET_CR        # CR disponible → onglet CR d'office
    vue._panneau.editeur.click()
    vue._panneau.onglet_tr.click()
    vue._panneau.editeur.click()
    assert ouverts == [chemin_cr_mistral(md), md]


def test_regenerer_passe_par_la_confirmation_de_remplacement(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    chemin_cr_mistral(md).write_text("# CR", encoding="utf-8")
    g = FauxGestionnaireCRMistral()
    cfg = _config(tmp_path)
    cfg.set("prompts", [{"titre": "CR simple", "contenu": "Simple."},
                        {"titre": "CR full .md", "contenu": "Full."}])
    cfg.set("mistral_confidentialite_acceptee", True)
    vue = ReunionView(cfg, machine, gestionnaire=FauxGestionnaire(), gestionnaire_cr_mistral=g)
    titres = []
    monkeypatch.setattr(rv_module.dialogues, "confirmer",
                        lambda *_a, **k: titres.append(k.get("titre", "")) or True)
    _selectionner_md(vue, md)
    assert not vue._panneau.regenerer.isHidden()
    action_par_libelle(vue._panneau.menu_regenerer(), "CR full .md").trigger()
    assert any("remplacer" in t.lower() for t in titres)
    assert g.prompts == ["Full."]


def test_onglets_textes_vides(qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    assert vue._panneau.onglet() == ONGLET_TRANSCRIPTION
    assert vue._panneau.vide_titre.text() == "Pas encore de transcription"
    vue._panneau.onglet_cr.click()
    assert vue._panneau.vide_titre.text() == "Pas encore de compte-rendu"
    assert vue._panneau.vide_texte.text() == "Transcrivez d'abord la réunion."


def test_apercu_de_la_transcription_sans_le_titre_ni_les_commentaires(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    md.write_text("# Point\n<!-- duree_s: 60 -->\n\nMoi — 10:00\nBonjour\n", encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    texte = vue._panneau.detail().texte_transcription
    assert texte.startswith("Moi — 10:00") and "duree_s" not in texte
    assert "Bonjour" in vue._panneau.apercu.toPlainText()


# ── Menu ⋯ réduit (tableau §4.3) ──────────────────────────────────────────────

def test_menu_plus_transcrit(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    libelles = [a.text() for a in _menu_plus(vue, md).actions() if not a.isSeparator()]
    # Mode local (défaut de la suite) : « Retranscrire avec Mistral ».
    assert libelles == ["Retranscrire avec Mistral", "Supprimer l'audio (garde le texte)",
                        "Supprimer la réunion"]


def test_menu_plus_audio_seul_supprimer_seulement(qapp, machine, tmp_path):
    md = _reunion_en_attente(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    assert [a.text() for a in _menu_plus(vue, md).actions()] == ["Supprimer la réunion"]


def test_menu_retranscrire_lance_la_transcription_mistral(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue, g, _ = _vue_transcription(tmp_path, machine)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *_a, **k: True)
    entree = _entree(_barre(vue, md), "Retranscrire avec Mistral")
    assert entree.raccourci == rv_module._raccourci_transcrire_lisible()
    action_par_libelle(vue._panneau.menu_plus(), "Retranscrire avec Mistral").trigger()
    assert g.transcriptions == [md]


def test_menu_retranscrire_sans_cle_ouvre_l_assistant(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue, _, _ = _vue_transcription(tmp_path, machine,
                                   gestionnaire_cr=FauxGestionnaireCRMistral(dispo=False))
    assert _entree(_barre(vue, md), "Retranscrire avec Mistral").cle == A.ASSISTANT_MISTRAL


def test_menu_supprimer_l_audio_inactif_sans_audio(qapp, machine, tmp_path):
    dossier = tmp_path / "2026-01-01_10-00-00"
    dossier.mkdir()
    md = dossier / "transcription.md"
    md.write_text("# x\n\ntexte", encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    assert _entree(_barre(vue, md), "Supprimer l'audio (garde le texte)").actif is False


def test_menu_supprimer_la_reunion_efface_le_dossier(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    action_par_libelle(_menu_plus(vue, md), "Supprimer la réunion").trigger()
    assert not md.parent.exists()
    # Plus aucune réunion : l'état vide « Votre première réunion » (docs/54 §4.10).
    assert vue._pile_detail.currentWidget() is vue._panneau_premiere


def test_menu_supprimer_l_audio_garde_le_texte(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    action_par_libelle(_menu_plus(vue, md), "Supprimer l'audio (garde le texte)").trigger()
    assert md.exists() and not md.with_name("moi.wav").exists()


def test_raccourci_supprimer_reste_local_a_la_liste(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    cible = QKeySequence(QKeySequence.StandardKey.Delete)
    raccourcis = [sc for sc in vue._liste.findChildren(QShortcut) if sc.key() == cible]
    assert raccourcis and all(sc.context() == Qt.ShortcutContext.WidgetShortcut for sc in raccourcis)


# ── Locuteurs (mode local) ───────────────────────────────────────────────────

def test_local_identifier_les_locuteurs_lance_la_diarization(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    g = FauxGestionnaire()
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=g)
    assert _barre(vue, md).locuteurs.libelle == "Identifier les locuteurs"
    vue._panneau.locuteurs.click()
    assert g.lances == [md]


def test_local_identifier_sans_modele_ouvre_l_assistant_locuteurs(qapp, machine, tmp_path,
                                                                  monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(diar_prete=False))
    ouverts = []

    class FauxAssistant:
        def __init__(self, parent=None):
            ouverts.append(parent)

        def exec(self):
            return 0

    monkeypatch.setattr("debrief_meet.ui.assistant_diarization.AssistantDiarization", FauxAssistant)
    assert _barre(vue, md).locuteurs.cle == A.ASSISTANT_LOCUTEURS
    vue._panneau.locuteurs.click()
    assert len(ouverts) == 1


def test_local_identification_en_cours(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine,
                      gestionnaire=FauxGestionnaire(job=md, type_job="diarization"))
    barre = _barre(vue, md)
    assert barre.locuteurs is None and barre.locuteurs_en_cours is True
    assert not vue._panneau.locuteurs_en_cours.isHidden()


def test_local_locuteurs_detectes_nommer_avec_le_compte(qapp, machine, tmp_path, monkeypatch):
    md = _reunion_avec_audio(tmp_path)
    chemin_locuteurs(md).write_text(
        "**Présent 1** [00:00] bonjour\n**Distant 1** [00:05] salut\n**Moi** [00:09] ok\n",
        encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    nommes = []
    monkeypatch.setattr(vue, "_nommer_locuteurs", nommes.append)
    assert _barre(vue, md).locuteurs.libelle == "Nommer les locuteurs (3)"
    vue._panneau.locuteurs.click()
    assert nommes == [md]


def test_local_locuteurs_nommes_bouton_disparait_menu_renommer(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path)
    chemin_locuteurs(md).write_text("**Alix** [00:00] bonjour\n**Moi** [00:05] salut\n",
                                    encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    barre = _barre(vue, md)
    assert barre.locuteurs is None
    assert _entree(barre, "Renommer les locuteurs") is not None
    # Aperçu : la version diarizée (les prénoms), pas la transcription brute.
    assert "Alix" in vue._panneau.detail().texte_transcription


def test_distant_aucun_bouton_locuteurs(qapp, machine, tmp_path, mode_distant):
    md = _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      gestionnaire_cr_mistral=FauxGestionnaireCRMistral())
    barre = _barre(vue, md)
    assert barre.locuteurs is None
    assert [e.libelle for e in barre.menu][0] == "Retranscrire"


# ── En-tête : participants / association BlueMind (docs/54 §4.3, §4.6) ──────────

def test_sans_bluemind_aucune_zone_d_association(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    assert vue._panneau.detail().correspondances is None
    assert vue._panneau._zone_bluemind.isHidden()
    # Sans BlueMind, le filtre « Non associées » ne trierait rien : masqué.
    assert vue._volet.filtres.puces["non_associees"].isHidden()


def test_bouton_associer_avec_le_nombre_de_correspondances(qapp, machine, tmp_path,
                                                          faux_dialog_association):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_correspondant(tmp_path))
    _selectionner_md(vue, md)
    assert vue._panneau.detail().correspondances == 1
    vue._panneau.association_demandee.emit()     # clic sur « Associer à un événement… »
    assert len(faux_dialog_association.instances) == 1
    assert faux_dialog_association.instances[0].contexte_cr is False


def test_clic_sur_le_bouton_associer_ouvre_la_feuille(qapp, machine, tmp_path,
                                                     faux_dialog_association):
    """Effet du vrai clic souris sur la zone, pas seulement du signal."""
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_correspondant(tmp_path))
    _selectionner_md(vue, md)
    zone = vue._panneau.findChild(QWidget, "boutonAssocier")
    assert zone is not None
    QTest.mouseClick(zone, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    assert len(faux_dialog_association.instances) == 1


def test_bouton_associer_visible_meme_sans_correspondance(qapp, machine, tmp_path,
                                                        faux_dialog_association):
    """docs/54 §4.6 porte 2 : « Associer… » apparaît dès que BlueMind est configuré, même
    à 0 correspondance (sans « · 0 correspond »), et ouvre la feuille qui gère
    « aucun événement »."""
    from datetime import datetime
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    loin = datetime(2026, 6, 1, 10, 0)
    store = _store_avec_evenement(
        tmp_path, int(loin.timestamp() * 1000), int(loin.timestamp() * 1000) + 1800_000)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=store, synchro_bluemind=_FausseSynchroConfiguree())
    _selectionner_md(vue, md)
    assert vue._panneau.detail().correspondances == 0
    zone = vue._panneau.findChild(QWidget, "boutonAssocier")
    assert zone is not None and not vue._panneau._zone_bluemind.isHidden()
    assert zone.findChild(QLabel, "compteCorrespondances") is None
    QTest.mouseClick(zone, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    assert len(faux_dialog_association.instances) == 1
    assert faux_dialog_association.instances[0].contexte_cr is False


def test_bouton_associer_masque_si_bluemind_non_configure(qapp, machine, tmp_path):
    """La réplique existe toujours en vrai (`__main__`) : sans compte, pas de bouton."""
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_correspondant(tmp_path),
                      synchro_bluemind=_FausseSynchroNonConfiguree())
    _selectionner_md(vue, md)
    assert vue._panneau.detail().correspondances is None
    assert vue._panneau._zone_bluemind.isHidden()


def test_associer_depuis_le_panneau_suit_le_dossier_renomme(qapp, machine, tmp_path, monkeypatch,
                                                           faux_dialog_association):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_correspondant(tmp_path))
    _selectionner_md(vue, md)
    nouveau_dossier = tmp_path / "2026-01-01_10-00-00_Point-projet-X"

    def exec_qui_renomme(dlg):
        md.parent.rename(nouveau_dossier)
        return dlg.DialogCode.Accepted

    faux_dialog_association.nouveau_chemin = nouveau_dossier / "transcription.md"
    monkeypatch.setattr(faux_dialog_association, "exec", exec_qui_renomme)
    vue._panneau.association_demandee.emit()
    assert vue._chemin_panneau() == nouveau_dossier / "transcription.md"


def test_associee_participants_coches_dans_l_en_tete(qapp, machine, tmp_path, monkeypatch,
                                                    faux_dialog_association):
    from debrief_meet.core.bluemind.association import Association, InviteAssocie, ecrire
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    ecrire(md, Association(
        event_uid="e1", cal_uid="cal", titre="Point projet X", debut="2026-01-01T10:00:00",
        invites=[InviteAssocie(nom="Jean Dupont", email="j@ex.com", part_status="Accepted",
                               organisateur=False, coche=True),
                 InviteAssocie(nom="Absent", email="a@ex.com", part_status="Declined",
                               organisateur=False, coche=False)]))
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_avec_evenement(tmp_path, 0, 1))
    _selectionner_md(vue, md)
    detail = vue._panneau.detail()
    assert detail.associe and detail.participants == ("Jean Dupont",)
    # Changer d'événement (clic sur les participants) : la feuille s'ouvre même sans
    # événement correspondant — c'est elle qui affiche « aucun événement » (§4.6).
    monkeypatch.setattr(rv_module.dialogues, "avertir",
                        lambda *_a, **_k: pytest.fail("plus d'avertir : la feuille s'en charge"))
    vue._panneau.association_demandee.emit()
    assert len(faux_dialog_association.instances) == 1
    assert faux_dialog_association.instances[0].contexte_cr is False


def test_sidecar_illisible_associee_sans_participants(qapp, machine, tmp_path):
    from debrief_meet.core.bluemind.association import chemin_sidecar
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    chemin_sidecar(md).write_text("{pas du json", encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_avec_evenement(tmp_path, 0, 1))
    _selectionner_md(vue, md)
    assert vue._panneau.detail().associe is True
    assert vue._panneau.detail().participants == ()


# ── Filtres (docs/54 §4.2) ───────────────────────────────────────────────────

def test_filtres_sans_cr_et_non_associees_avec_compteurs(qapp, machine, tmp_path):
    from debrief_meet.core.bluemind.association import Association, ecrire
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    c = _reunion_avec_audio(tmp_path, nom="2026-01-03_12-00-00")
    chemin_cr_mistral(a).write_text("# CR", encoding="utf-8")
    ecrire(b, Association(event_uid="e", cal_uid="c", titre="T", debut="2026-01-02T11:00:00",
                          invites=[]))
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire(),
                      store_bluemind=_store_avec_evenement(tmp_path, 0, 1))
    puces = vue._volet.filtres.puces
    assert puces["toutes"].text().endswith("3")
    assert puces["sans_cr"].text().endswith("2")
    assert puces["non_associees"].text().endswith("2")
    puces["sans_cr"].click()
    assert vue._proxy.rowCount() == 2
    puces["non_associees"].click()
    visibles = {vue._modele.chemin_a_la_ligne(vue._proxy.mapToSource(vue._proxy.index(r, 0)).row())
                for r in range(vue._proxy.rowCount())}
    assert visibles == {a, c}
    puces["toutes"].click()
    assert vue._proxy.rowCount() == 3


def test_selectionner_une_reunion_masquee_par_le_filtre_le_retire(qapp, machine, tmp_path):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    chemin_cr_mistral(a).write_text("# CR", encoding="utf-8")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue._volet.filtres.puces["sans_cr"].click()
    vue.selectionner_reunion(a)                  # ex. clic sur une notification
    assert vue._chemins_selectionnes() == [a]
    assert vue._volet.filtres.filtre() == "toutes"


# ── Sélection multiple (docs/54 §4.4) ────────────────────────────────────────

def test_selection_multiple_remplace_le_detail(qapp, machine, tmp_path):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    from debrief_meet.core.fichiers import definir_duree
    definir_duree(a, 22 * 60)
    definir_duree(b, 72 * 60)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner(vue, 0, 1)
    assert vue._pile_detail.currentWidget() is vue._panneau_selection
    ps = vue._panneau_selection
    assert ps.titre.text() == "2 réunions sélectionnées"
    assert ps.duree.text() == "1 h 34 d'enregistrement au total"
    assert ps.bouton_supprimer.text() == "Supprimer les 2 réunions"


def test_selection_multiple_supprimer_efface_la_selection(qapp, machine, tmp_path, monkeypatch):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner(vue, 0, 1)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    vue._panneau_selection.bouton_supprimer.click()
    assert not a.exists() and not b.exists()
    # Plus aucune réunion : l'état vide « Votre première réunion » (docs/54 §4.10).
    assert vue._pile_detail.currentWidget() is vue._panneau_premiere


def test_selection_multiple_supprimer_l_audio(qapp, machine, tmp_path, monkeypatch):
    a = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    b = _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner(vue, 0, 1)
    monkeypatch.setattr(rv_module.dialogues, "confirmer", lambda *a, **k: True)
    vue._panneau_selection.bouton_audio.click()
    assert a.exists() and b.exists()
    assert not a.with_name("moi.wav").exists() and not b.with_name("moi.wav").exists()


def test_selection_multiple_tout_deselectionner(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner(vue, 0, 1)
    vue._panneau_selection.bouton_deselection.click()
    assert vue._chemins_selectionnes() == []
    assert vue._pile_detail.currentWidget() is vue._vide


def test_ligne_en_cours_jamais_dans_la_selection(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue.definir_etat_enregistrement(Mode.REUNION, 5)
    vue._liste.selectAll()
    assert Path() not in vue._chemins_selectionnes()
    assert len(vue._chemins_selectionnes()) == 1


# ── Renommer en place (docs/54 §4.7) ─────────────────────────────────────────

def test_renommer_au_crayon_puis_entree_renomme_le_dossier(qapp, machine, tmp_path):
    from debrief_meet.core.fichiers import titre_reunion
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    vue._panneau._crayon.click()
    assert vue._panneau.renommage_en_cours()
    vue._panneau.champ_titre.setText("Point projet X")
    vue._panneau.champ_titre.returnPressed.emit()      # Entrée
    nouveau = tmp_path / "2026-01-01_10-00-00_Point-projet-X" / "transcription.md"
    assert not md.parent.exists() and nouveau.exists()
    assert titre_reunion(nouveau) == "Point projet X"
    assert vue._chemins_selectionnes() == [nouveau]    # la sélection suit le renommage
    assert vue._panneau.detail().titre == "Point projet X"
    assert not vue._panneau.renommage_en_cours()
    assert "renommée" in vue._panneau.toast.text()


def test_renommer_echap_annule(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    vue._panneau.commencer_renommage()
    vue._panneau.champ_titre.setText("Autre")
    echap = [sc for sc in vue._panneau.champ_titre.findChildren(QShortcut)
             if sc.key() == QKeySequence(Qt.Key.Key_Escape)]
    assert echap
    echap[0].activated.emit()
    assert not vue._panneau.renommage_en_cours()
    assert md.exists()


def test_f2_ouvre_le_renommage_et_reste_local_a_la_liste(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner_md(vue, md)
    f2 = [sc for sc in vue._liste.findChildren(QShortcut) if sc.key() == QKeySequence(Qt.Key.Key_F2)]
    assert f2 and f2[0].context() == Qt.ShortcutContext.WidgetShortcut
    f2[0].activated.emit()
    assert vue._panneau.renommage_en_cours()
    assert vue._panneau.champ_titre.text() == vue._panneau.detail().titre


def test_f2_sans_effet_sur_une_selection_multiple(qapp, machine, tmp_path):
    _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    _reunion_avec_audio(tmp_path, nom="2026-01-02_11-00-00")
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    _selectionner(vue, 0, 1)
    vue._renommer_selection()
    assert not vue._panneau.renommage_en_cours()


# ── Flux CR avec la VRAIE feuille d'association (docs/54 §4.6, porte 3) ─────────

def _piloter_feuille(vue, action):
    """Programme `action(feuille)` dès que la feuille est ouverte (sa boucle imbriquée
    bloque `_generer_cr_mistral`), avec un filet qui la ferme si l'action échoue —
    sinon le test resterait suspendu au lieu d'échouer."""
    from PySide6.QtCore import QTimer
    from debrief_meet.ui.bluemind_association import DialogAssociationBluemind
    vu = []

    def agir():
        feuille = vue.findChild(DialogAssociationBluemind)
        if feuille is not None and feuille.isVisible():
            vu.append(feuille.page)
            action(feuille)

    def filet():
        feuille = vue.findChild(DialogAssociationBluemind)
        if feuille is not None and feuille.isVisible():
            feuille.reject()

    QTimer.singleShot(0, agir)
    QTimer.singleShot(3000, filet)
    return vu


def test_flux_cr_reel_associer_et_generer(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    vue.show()

    def associer(feuille):
        assert feuille.titre.text() == "Associer avant de générer le CR ?"
        feuille.check_renommer.setChecked(True)
        feuille.bouton_associer.click()

    pages = _piloter_feuille(vue, associer)
    vue._generer_cr_mistral(md)
    nouveau = tmp_path / "2026-01-01_10-00-00_Point-projet-X" / "transcription.md"
    assert pages == ["liste"]
    assert g.lances == [nouveau]                  # le job porte sur le dossier renommé
    from debrief_meet.core.bluemind import association as bm_asso
    assert bm_asso.lire(nouveau).event_uid == "evt-1"
    assert vue._chemin_panneau() == nouveau


def test_flux_cr_reel_generer_sans_associer(qapp, machine, tmp_path):
    from datetime import datetime
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    loin = datetime(2026, 6, 1, 10, 0)
    store = _store_avec_evenement(
        tmp_path, int(loin.timestamp() * 1000), int(loin.timestamp() * 1000) + 1800_000)
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=store)
    vue.show()
    pages = _piloter_feuille(vue, lambda f: f.bouton_sans.click())
    vue._generer_cr_mistral(md)
    assert pages == ["vide"]                      # « Aucun événement… »
    assert g.lances == [md]
    from debrief_meet.core.bluemind import association as bm_asso
    assert bm_asso.lire(md) is None


def test_flux_cr_reel_annuler_ne_lance_rien(qapp, machine, tmp_path):
    md = _reunion_avec_audio(tmp_path, nom="2026-01-01_10-00-00")
    vue, g = _vue_cr_avec_bluemind(tmp_path, machine, store=_store_correspondant(tmp_path))
    vue.show()
    _piloter_feuille(vue, lambda f: f.bouton_annuler.click())
    vue._generer_cr_mistral(md)
    assert g.lances == []


# ── Sélection à la SOURIS (test réel du 2026-11-28) ───────────────────────────
# Les autres tests sélectionnent par programme avec le drapeau `Rows`, qui coche
# toutes les colonnes : ils ne pouvaient pas voir qu'un vrai clic, lui, ne cochait
# que la colonne 0 — et `selectedRows()` ignorait alors la ligne (panneau vide).

def _cliquer(vue: ReunionView, row: int, modif=Qt.KeyboardModifier.NoModifier) -> None:
    from PySide6.QtTest import QTest
    liste = vue._liste
    rect = liste.visualRect(vue._proxy.index(row, 0))
    # Bas de la ligne : la 1ʳᵉ d'un groupe porte l'en-tête en haut (clic ignoré).
    from PySide6.QtCore import QPoint
    QTest.mouseClick(liste.viewport(), Qt.MouseButton.LeftButton, modif,
                     QPoint(rect.center().x(), rect.bottom() - 10))


def test_clic_souris_affiche_la_reunion_dans_le_panneau(qapp, machine, tmp_path):
    for nom in ("2026-01-01_10-00-00", "2026-01-02_10-00-00", "2026-01-03_10-00-00"):
        _reunion_avec_audio(tmp_path, nom=nom)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue.resize(1200, 800)
    vue.show()
    qapp.processEvents()
    _cliquer(vue, 2)
    qapp.processEvents()
    assert [c.parent.name for c in vue._chemins_selectionnes()] == ["2026-01-01_10-00-00"]
    assert vue._pile_detail.currentWidget() is vue._panneau


def test_cmd_clic_souris_selectionne_plusieurs_reunions(qapp, machine, tmp_path):
    for nom in ("2026-01-01_10-00-00", "2026-01-02_10-00-00", "2026-01-03_10-00-00"):
        _reunion_avec_audio(tmp_path, nom=nom)
    vue = ReunionView(_config(tmp_path), machine, gestionnaire=FauxGestionnaire())
    vue.resize(1200, 800)
    vue.show()
    qapp.processEvents()
    _cliquer(vue, 0)
    _cliquer(vue, 2, Qt.KeyboardModifier.ControlModifier)
    qapp.processEvents()
    assert len(vue._chemins_selectionnes()) == 2
    assert vue._pile_detail.currentWidget() is vue._panneau_selection
