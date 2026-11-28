"""Chantier 8 de docs/54 (§4.5) — panneau d'enregistrement : bandeau chrono, vu-mètres.

Tests d'EFFET : on démarre/arrête vraiment la machine à états, on clique vraiment
« Arrêter », on injecte un niveau et on regarde les barres. Côté capture, on vérifie
que la lecture des niveaux ne vide pas le tampon et **ne prend pas le verrou** du
producteur (le callback audio n'attend jamais l'interface, docs/48 §8.4).
"""
from __future__ import annotations

import threading
from datetime import datetime

import numpy as np
import pytest

from debrief_meet.core import niveaux as N
from debrief_meet.core.bluemind.association import Association, InviteAssocie, ecrire
from debrief_meet.core.config import Config
from debrief_meet.core.fichiers import chemin_reunion, definir_titre
from debrief_meet.core.modes import MachineEtats, Mode
from debrief_meet.core.niveaux import NiveauxPistes
from debrief_meet.core.reunion import OrchestrateurReunion
from debrief_meet.ui import vu_metre as V
from debrief_meet.ui.panneau_enregistrement import (
    ASSOCIE_AUTO,
    LIBELLE_MICRO_SEUL,
    SOUS_TITRE_INDISPONIBLE,
    DetailEnregistrement,
    PanneauEnregistrement,
)
from debrief_meet.ui.reunion_view import (
    _PAGE_DETAIL,
    _PAGE_ENREGISTREMENT,
    ReunionView,
)
from tests.fakes.adapters import MicroFake, MoteurFake, SystemeFake


def _sinus(amplitude: float, n: int = 4800) -> np.ndarray:
    t = np.arange(n, dtype=np.float32)
    return (amplitude * np.sin(2 * np.pi * 440 * t / 48_000)).astype(np.float32)


# ── core/niveaux ─────────────────────────────────────────────────────────────────

def test_niveau_nul_pour_silence_et_tampon_vide():
    assert N.niveau_normalise(np.zeros(0, dtype=np.float32)) == 0.0
    assert N.niveau_normalise(np.zeros(4800, dtype=np.float32)) == 0.0
    assert N.niveau_normalise(None) == 0.0


def test_niveau_croit_avec_l_amplitude_et_reste_borne():
    faible, parole, fort = (N.niveau_normalise(_sinus(a)) for a in (0.003, 0.05, 1.0))
    assert 0.0 < faible < parole < fort
    assert fort == 1.0                       # au-delà du plafond : barre pleine
    assert 0.5 < parole < 0.9                # parole proche ≈ -29 dBFS


def test_fin_de_tampon_rend_les_derniers_echantillons_sans_rien_modifier():
    blocs = [np.full(10, i, dtype=np.float32) for i in range(5)]
    fin = N.fin_de_tampon(blocs, 15)
    assert len(fin) == 15
    assert list(fin[:5]) == [3.0] * 5 and list(fin[5:]) == [4.0] * 10
    assert len(blocs) == 5 and all(len(b) == 10 for b in blocs)
    assert len(N.fin_de_tampon(blocs, 1000)) == 50
    assert len(N.fin_de_tampon([], 10)) == 0


# ── Adaptateurs : lecture sans vidage, sans verrou ──────────────────────────────

def _lecture_sous_verrou_tenu(capture, duree_s=0.1):
    """Appelle `echantillons_recents` pendant qu'on TIENT le verrou du producteur.
    S'il le prenait, il bloquerait : on le lance dans un thread avec délai."""
    resultat = {}
    with capture._verrou:
        t = threading.Thread(target=lambda: resultat.setdefault("audio",
                             capture.echantillons_recents(duree_s)), daemon=True)
        t.start()
        t.join(timeout=2.0)
    assert not t.is_alive(), "echantillons_recents a attendu le verrou du callback"
    return resultat["audio"]


def test_micro_lit_la_fin_du_tampon_sans_verrou_ni_vidage(qapp):
    from debrief_meet.platform.commun.micro_sounddevice import CaptureMicroSounddevice

    micro = CaptureMicroSounddevice(host_api_prefere="")
    micro._sr_flux = 48_000
    # Le vrai chemin producteur : le callback PortAudio, inchangé.
    for _ in range(20):
        micro._callback(np.full((480, 1), 0.25, dtype=np.float32), 480, None, None)
    audio = _lecture_sous_verrou_tenu(micro)
    assert len(audio) == 4800                         # 100 ms au taux natif
    assert np.allclose(audio, 0.25)
    assert len(micro._buffer) == 20                   # rien n'a été vidé
    assert len(micro.recuperer_echantillons()) == 3200  # 200 ms rendues à 16 kHz


@pytest.mark.parametrize("fabrique", ["sck", "wasapi", "monitor"])
def test_captures_systeme_lisent_sans_verrou_ni_vidage(fabrique):
    if fabrique == "sck":
        from debrief_meet.platform.macos.capture_systeme import CaptureAudioSCK as Cls
    elif fabrique == "wasapi":
        from debrief_meet.platform.windows.capture_systeme_wasapi import (
            CaptureAudioSystemeWasapi as Cls,
        )
    else:
        from debrief_meet.platform.linux.capture_systeme_monitor import (
            CaptureAudioSystemeMonitor as Cls,
        )
    capture = Cls()
    for _ in range(30):
        capture._buffer.append(np.full(960, 0.5, dtype=np.float32))
    audio = _lecture_sous_verrou_tenu(capture)
    assert len(audio) > 0 and np.allclose(audio, 0.5)
    assert len(capture._buffer) == 30
    assert len(np.asarray(capture.recuperer_echantillons()).reshape(-1)) == 30 * 960


def test_interface_par_defaut_rend_un_tampon_vide():
    micro, systeme = MicroFake(), SystemeFake()
    assert len(micro.echantillons_recents(0.1)) == 0
    assert len(systeme.echantillons_recents(0.1)) == 0
    assert micro.nom_peripherique is None


# ── Orchestrateur ────────────────────────────────────────────────────────────────

class _MicroNiveau(MicroFake):
    def __init__(self, audio):
        super().__init__(echantillons=np.zeros(0, dtype=np.float32))
        self.audio = audio
        self.recuperations = 0

    def echantillons_recents(self, duree_s):
        return self.audio

    def recuperer_echantillons(self):
        self.recuperations += 1
        return super().recuperer_echantillons()

    @property
    def nom_peripherique(self):
        return "Micro MacBook Air"


class _SystemeNiveau(SystemeFake):
    def __init__(self, audio):
        super().__init__()
        self.audio = audio

    def disponible(self):
        return True

    def echantillons_recents(self, duree_s):
        return self.audio


def _orch(tmp_path, machine, micro, systeme):
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path))
    cfg.set("transcription_live", False)
    return OrchestrateurReunion(machine=machine, micro=micro, systeme=systeme,
                                moteur=MoteurFake(), config=cfg)


def test_orchestrateur_niveaux_par_piste_et_none_au_repos(qapp, tmp_path):
    machine = MachineEtats()
    micro = _MicroNiveau(_sinus(0.05))
    systeme = _SystemeNiveau(np.zeros(4800, dtype=np.float32))
    orch = _orch(tmp_path, machine, micro, systeme)
    assert orch.niveaux() is None
    machine.toggle_reunion()
    try:
        n = orch.niveaux()
        assert n.micro > 0.5 and n.systeme == 0.0
        assert n.nom_micro == "Micro MacBook Air"
        # La lecture ne consomme pas la tranche : aucune récupération déclenchée.
        assert micro.recuperations == 0
    finally:
        machine.toggle_reunion()
    assert orch.niveaux() is None


def test_orchestrateur_piste_absente_rend_none(qapp, tmp_path):
    machine = MachineEtats()
    orch = _orch(tmp_path, machine, _MicroNiveau(_sinus(0.05)), SystemeFake(disponible=False))
    machine.toggle_reunion()
    try:
        n = orch.niveaux()
        assert n.systeme is None and n.micro > 0
    finally:
        machine.toggle_reunion()


# ── Vu-mètre ─────────────────────────────────────────────────────────────────────

def test_vu_metre_reflete_un_niveau_injecte_puis_revient_a_zero(qapp):
    vu = V.VuMetre()
    vu.pousser(0.8)
    assert vu.niveau() == pytest.approx(0.8)
    assert vu.barres()[-1] == pytest.approx(0.8) and vu.barres_allumees() == 1
    vu.pousser(0.0)                               # décroissance douce, pas de chute
    assert 0.6 < vu.niveau() < 0.8
    for _ in range(40):
        vu.pousser(0.0)
    assert vu.niveau() == 0.0
    assert vu.barres_allumees() == 0


def test_vu_metre_piste_absente_eteint_tout(qapp):
    vu = V.VuMetre()
    for _ in range(5):
        vu.pousser(0.9)
    vu.pousser(None)
    assert not vu.disponible() and vu.barres_allumees() == 0


# ── Panneau ──────────────────────────────────────────────────────────────────────

def test_panneau_lit_la_source_et_affiche_les_deux_pistes(qapp):
    panneau = PanneauEnregistrement()
    niveaux = {"v": NiveauxPistes(micro=0.7, systeme=0.3, nom_micro="Micro MacBook Air")}
    panneau.definir_source_niveaux(lambda: niveaux["v"])
    panneau.lire_niveaux()
    assert panneau.carte_micro.vu_metre.niveau() == pytest.approx(0.7)
    assert panneau.carte_visio.vu_metre.niveau() == pytest.approx(0.3)
    assert panneau.carte_micro.sous_titre.text() == "Micro MacBook Air"
    niveaux["v"] = NiveauxPistes(micro=0.0, systeme=None)
    for _ in range(30):
        panneau.lire_niveaux()
    assert panneau.carte_micro.vu_metre.niveau() == 0.0
    assert panneau.carte_visio.sous_titre.text() == SOUS_TITRE_INDISPONIBLE
    assert panneau.libelle_pistes.text() == LIBELLE_MICRO_SEUL


def test_panneau_timer_ne_tourne_que_visible_avec_source(qapp):
    panneau = PanneauEnregistrement()
    panneau.definir_source_niveaux(lambda: None)
    assert not panneau.suivi_actif()             # pas encore visible
    panneau.show()
    assert panneau.suivi_actif()
    panneau.hide()
    assert not panneau.suivi_actif()
    panneau.show()
    panneau.definir_source_niveaux(None)
    assert not panneau.suivi_actif()
    panneau.close()


def test_panneau_participants_et_edition_inactifs(qapp):
    panneau = PanneauEnregistrement()
    panneau.afficher(DetailEnregistrement(
        titre="Comité de direction", debut=datetime(2026, 11, 28, 10, 0),
        participants=("Moi", "Alix", "Bastien"), associe=True))
    panneau.definir_secondes(23 * 60 + 41)
    assert panneau.titre.text() == "Comité de direction"
    assert panneau.chrono.text() == "00:23:41"
    assert panneau.date.text() == "samedi 28 novembre 2026, 10:00 · 00:23:41"
    assert not panneau.zone_participants.isHidden()
    textes = [w.text() for w in panneau.zone_participants.findChildren(type(panneau.titre))]
    assert {"Moi", "Alix", "Bastien", ASSOCIE_AUTO, "Modifier"} <= set(textes)
    assert not panneau.crayon.isEnabled() and not panneau.modifier.isEnabled()
    panneau.afficher(DetailEnregistrement(titre="Réunion du 28 nov. 10:00", debut=None))
    assert panneau.zone_participants.isHidden()


# ── ReunionView : démarrage, chrono, arrêt ─────────────────────────────────────

def _vue(tmp_path, machine):
    cfg = Config(chemin=tmp_path / "config.json")
    cfg.set("dossier_reunions", str(tmp_path))
    return ReunionView(cfg, machine)


def _reunion(tmp_path, debut, titre=None, participants=()):
    md = chemin_reunion(tmp_path, debut, titre)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(f"# Réunion — {debut:%Y-%m-%d %H:%M}\n\n> brouillon\n", encoding="utf-8")
    if titre:
        definir_titre(md, titre)
    if participants:
        ecrire(md, Association(event_uid="e", cal_uid="c", titre=titre or "", debut=debut.isoformat(),
                               invites=[InviteAssocie(nom=n, email="", part_status="Accepted",
                                                      organisateur=False, coche=True)
                                        for n in participants]))
    return md


def _demarrer(vue, machine, md):
    """Ordre réel de `__main__` : l'orchestrateur (connecté en premier) crée le dossier
    et émet `reunion_demarree` AVANT que le RecordingController n'insère la ligne."""
    machine.toggle_reunion()
    vue.definir_reunion_active(md)
    vue.definir_etat_enregistrement(Mode.REUNION, 0)


def test_demarrage_selectionne_la_ligne_en_cours_et_affiche_le_panneau(qapp, tmp_path):
    machine = MachineEtats()
    autre = _reunion(tmp_path, datetime(2026, 11, 27, 9, 30), "Point hebdo commerce")
    vue = _vue(tmp_path, machine)
    assert vue._pile_detail.currentIndex() == _PAGE_DETAIL      # la plus récente
    active = _reunion(tmp_path, datetime(2026, 11, 28, 10, 0), "Comité de direction",
                      participants=("Alix", "Bastien"))
    _demarrer(vue, machine, active)

    assert vue._en_cours_selectionnee()
    assert vue._pile_detail.currentIndex() == _PAGE_ENREGISTREMENT
    detail = vue._panneau_enr.detail()
    assert detail.titre == "Comité de direction" and detail.associe
    assert detail.participants == ("Alix", "Bastien")
    assert vue._modele.data(vue._modele.index(0, 1)) == "Comité de direction"
    # Le chrono avance avec le RecordingController.
    vue.definir_etat_enregistrement(Mode.REUNION, 61)
    assert vue._panneau_enr.chrono.text() == "00:01:01"
    vue.definir_etat_enregistrement(Mode.REUNION, 62)
    assert vue._panneau_enr.chrono.text() == "00:01:02"
    # Un rechargement (watcher) ne perd pas la sélection de la ligne « En cours ».
    vue.recharger()
    assert vue._pile_detail.currentIndex() == _PAGE_ENREGISTREMENT
    assert autre.exists()


def test_reunion_non_associee_sans_participants_et_titre_par_defaut(qapp, tmp_path):
    machine = MachineEtats()
    vue = _vue(tmp_path, machine)
    active = _reunion(tmp_path, datetime(2026, 11, 28, 10, 0))
    _demarrer(vue, machine, active)
    detail = vue._panneau_enr.detail()
    assert detail.titre == "Réunion du 28 nov. 10:00" and not detail.associe
    assert vue._panneau_enr.zone_participants.isHidden()
    # Un seul libellé, liste et panneau (corrections après revue, point 7).
    assert vue._modele.data(vue._modele.index(0, 1)) == "Réunion du 28 nov. 10:00"


def test_arreter_du_bandeau_arrete_reellement_et_montre_la_reunion(qapp, tmp_path):
    machine = MachineEtats()
    vue = _vue(tmp_path, machine)
    # Câblage réel de la vue sur la machine (comme FenetrePrincipale/RecordingController).
    machine.mode_change.connect(
        lambda mode: vue.definir_etat_enregistrement(mode, machine.elapsed_seconds()))
    active = _reunion(tmp_path, datetime(2026, 11, 28, 10, 0), "Comité de direction")
    machine.toggle_reunion()
    vue.definir_reunion_active(active)
    assert vue._pile_detail.currentIndex() == _PAGE_ENREGISTREMENT

    vue._panneau_enr.bouton_arreter.click()

    assert machine.mode is Mode.IDLE
    assert not vue._modele.info_ligne(0).en_cours           # ligne « En cours » retirée
    assert vue._pile_detail.currentIndex() == _PAGE_DETAIL   # panneau retiré…
    assert vue.reunion_affichee() == active                  # …au profit de la réunion


def test_arreter_tardif_ne_relance_pas_un_enregistrement(qapp, tmp_path):
    machine = MachineEtats()
    vue = _vue(tmp_path, machine)
    vue._panneau_enr.bouton_arreter.click()
    assert machine.mode is Mode.IDLE


def test_arret_ne_vole_pas_la_selection_faite_pendant_l_enregistrement(qapp, tmp_path):
    machine = MachineEtats()
    autre = _reunion(tmp_path, datetime(2026, 11, 27, 9, 30), "Point hebdo commerce")
    vue = _vue(tmp_path, machine)
    active = _reunion(tmp_path, datetime(2026, 11, 28, 10, 0), "Comité de direction")
    _demarrer(vue, machine, active)
    vue._selectionner_lignes([vue._modele.ligne_pour_chemin(autre)])
    assert vue._pile_detail.currentIndex() == _PAGE_DETAIL
    machine.toggle_reunion()
    vue._sur_mode_change_surveillance(Mode.IDLE)
    vue.definir_etat_enregistrement(Mode.IDLE, 0)
    assert vue.reunion_affichee() == autre


def test_vu_metres_de_la_vue_suivent_la_source_branchee(qapp, tmp_path):
    machine = MachineEtats()
    vue = _vue(tmp_path, machine)
    source = {"v": NiveauxPistes(micro=0.6, systeme=0.9)}
    vue.definir_source_niveaux(lambda: source["v"])
    _demarrer(vue, machine, _reunion(tmp_path, datetime(2026, 11, 28, 10, 0)))
    vue._panneau_enr.lire_niveaux()
    assert vue._panneau_enr.carte_micro.vu_metre.niveau() == pytest.approx(0.6)
    assert vue._panneau_enr.carte_visio.vu_metre.niveau() == pytest.approx(0.9)
    # À l'arrêt, les vu-mètres repartent de zéro pour la réunion suivante.
    machine.toggle_reunion()
    vue.definir_etat_enregistrement(Mode.IDLE, 0)
    assert vue._panneau_enr.carte_micro.vu_metre.niveau() == 0.0
