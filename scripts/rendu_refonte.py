"""Rendu offscreen des écrans de la refonte d'interface (docs/54), pour comparaison
visuelle avec la maquette.

Usage :
    QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/rendu_refonte.py \
        --chantier 1 --sortie .maquette-refonte/rendus/chantier-1

Les données sont **factices** (titres de la maquette, aucune donnée réelle) et vivent
dans un dossier temporaire : la config et les réunions de l'utilisateur ne sont
jamais lues ni écrites. Chaque chantier ajoute sa fonction `_rendre_chantier_N` et
l'enregistre dans `CHANTIERS`, pour que les vérifications suivantes puissent rejouer
les rendus des chantiers précédents.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

# Titres repris de la maquette (`Main.dc.html`) — aucune réunion réelle.
_REUNIONS_DEMO = (
    (datetime(2026, 11, 27, 9, 30), "Point hebdo commerce", True),
    (datetime(2026, 11, 26, 14, 0), None, False),
    (datetime(2026, 11, 24, 16, 0), "Comité produit", True),
    (datetime(2026, 11, 20, 11, 0), "Revue pipe T4", False),
)


def _peupler_reunions(dossier: Path) -> None:
    from debrief_meet.core.fichiers import chemin_reunion, definir_titre

    for debut, titre, avec_cr in _REUNIONS_DEMO:
        md = chemin_reunion(dossier, debut)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(f"# Réunion — {debut:%Y-%m-%d %H:%M}\n\ntranscription\n",
                      encoding="utf-8")
        if titre:
            definir_titre(md, titre)
        if avec_cr:
            md.with_name("CR.md").write_text("**Compte-rendu**\n", encoding="utf-8")


def _config_demo(racine: Path, mode: str):
    from debrief_meet.core.config import Config

    cfg = Config(chemin=racine / "config.json")
    cfg.set("dossier_reunions", str(racine / "reunions"))
    cfg.set("mode_transcription", mode)
    cfg.set("accueil_fait", True)
    return cfg


def _rendre_menu(menu, chemin: Path) -> None:
    """Un `QMenu` n'a pas de taille tant qu'il n'est pas montré : on l'ajuste à son
    `sizeHint` avant le `grab()` (pas de `show()`, cf. tests de la fenêtre)."""
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    menu.grab().save(str(chemin))


def _rendre_chantier_1(sortie: Path, racine: Path) -> list[Path]:
    """Retrait Dictée/Journal : fenêtre principale et menu du tray, dans les DEUX
    modes — le mode local est celui où les onglets et entrées existaient."""
    from debrief_meet.core import mode_transcription
    from debrief_meet.core.modes import MachineEtats
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    from debrief_meet.ui.tray import IconeTray

    rendus: list[Path] = []
    _peupler_reunions(racine / "reunions")
    for mode in (mode_transcription.LOCAL, mode_transcription.DISTANT):
        cfg = _config_demo(racine, mode)
        mode_transcription.initialiser(cfg)
        machine = MachineEtats()
        fenetre = FenetrePrincipale(machine, cfg)
        fenetre.resize(1000, 660)
        chemin = sortie / f"fenetre_principale_{mode}.png"
        fenetre.grab().save(str(chemin))
        rendus.append(chemin)

        tray = IconeTray(machine, cfg, fenetre_principale=fenetre)
        chemin = sortie / f"tray_menu_{mode}.png"
        _rendre_menu(tray._menu, chemin)
        rendus.append(chemin)

        # Préférences : les sections qui portaient la Dictée/le Journal (note du mode
        # local, dossier Journal, raccourcis Dictée/Journal) — « Dossiers » et
        # « Raccourcis » vivent dans « Général » depuis le chantier 4.
        fenetre.afficher_preferences()
        for titre in ("Transcription", "Général"):
            fenetre._preferences_view.afficher_section(titre)
            chemin = sortie / f"preferences_{titre.lower()}_{mode}.png"
            fenetre.grab().save(str(chemin))
            rendus.append(chemin)
        fenetre._recording_controller._timer.stop()
    return rendus


# ── Chantier 2 : liste + panneau de détail ──────────────────────────────────────

_CR_DEMO = (
    "**Contexte**\nPoint hebdomadaire de l'équipe commerce, revue du pipe et des priorités "
    "de la semaine.\n\n**Points discutés**\n1. Pipe du trimestre\n   - 3 affaires à confirmer "
    "avant la fin du mois\n   - Relance prévue sur [AFFAIRE] après la démo\n2. Salon partenaires"
    "\n   - Stand validé, supports à finaliser\n\n**Actions**\n- Alix : envoyer la proposition "
    "révisée (vendredi)\n- Bastien : caler la démo technique\n- Cyril : préparer les supports "
    "du salon\n")
_TR_DEMO = (
    "Moi — 14:00:12\nBonjour à tous, merci d'être là. On commence par un tour de table ?\n\n"
    "Les autres — 14:00:31\nOui, je m'occupe des outils collaboratifs côté client, Jordan est "
    "avec moi pour la partie technique…\n\nLes autres — 14:02:05\nParfait. Je vous propose de "
    "partir de vos usages actuels, puis je vous montre le portail.\n\nMoi — 14:02:40\nOK, je "
    "partage mon écran…\n")
_LOC_DEMO = (
    "**Présent 1** [00:12] Bonjour à tous, merci d'être là. On commence par un tour de table ?\n"
    "**Distant 1** [00:31] Oui, je m'occupe des outils collaboratifs côté client…\n"
    "**Distant 2** [02:05] Je vous propose de partir de vos usages actuels…\n")

# (début, titre, minutes, état, participants associés) — titres et états de la maquette.
_REUNIONS_C2 = (
    (datetime(2026, 11, 27, 9, 30), "Point hebdo commerce", 48, "cr", ("Moi", "Alix", "Bastien", "Cyril")),
    (datetime(2026, 11, 26, 14, 0), None, 72, "transcrit", None),
    (datetime(2026, 11, 25, 10, 15), None, 22, "audio", None),
    (datetime(2026, 11, 24, 11, 0), "Comité produit", 95, "transcrit", ("Moi", "Alix", "Dario")),
    (datetime(2026, 11, 23, 16, 0), "Revue pipe T4", 55, "cr", ("Moi", "Bastien")),
    (datetime(2026, 11, 20, 9, 0), "Atelier partenaires", 124, "cr", None),
)


def _peupler_c2(dossier: Path, locuteurs: bool = False) -> list[Path]:
    import numpy as np
    from scipy.io import wavfile

    from debrief_meet.core.bluemind.association import Association, InviteAssocie, ecrire
    from debrief_meet.core.fichiers import MARQUEUR_EN_ATTENTE, chemin_reunion, definir_duree, definir_titre

    chemins = []
    for debut, titre, minutes, etat, participants in _REUNIONS_C2:
        md = chemin_reunion(dossier, debut, titre)
        md.parent.mkdir(parents=True, exist_ok=True)
        corps = f"> {MARQUEUR_EN_ATTENTE}\n" if etat == "audio" else _TR_DEMO
        md.write_text(f"# Réunion — {debut:%Y-%m-%d %H:%M}\n\n{corps}", encoding="utf-8")
        if titre:
            definir_titre(md, titre)
        definir_duree(md, minutes * 60)
        wavfile.write(md.with_name("moi.wav"), 16000, np.zeros(1600, dtype=np.int16))
        if etat == "cr":
            md.with_name("CR.md").write_text(_CR_DEMO, encoding="utf-8")
        if participants:
            ecrire(md, Association(
                event_uid=f"evt-{debut:%d}", cal_uid="cal", titre=titre or "", debut=debut.isoformat(),
                invites=[InviteAssocie(nom=n, email="", part_status="Accepted", organisateur=(i == 0),
                                       coche=True) for i, n in enumerate(participants)]))
        chemins.append(md)
    if locuteurs:
        # Mode local : « Revue pipe T4 » a des locuteurs détectés (à nommer).
        chemins[4].with_name("locuteurs.md").write_text(_LOC_DEMO, encoding="utf-8")
    return chemins


def _faux_diar(job=None, type_job=None):
    """Gestionnaire local factice (transcription + locuteurs prêts)."""
    from PySide6.QtCore import QObject, Signal

    class _G(QObject):
        demarre = Signal(object)
        termine = Signal(object, object)
        echoue = Signal(object, str)

        def disponible(self): return True
        def diarization_prete(self): return True
        def job_en_cours(self): return job
        def type_job_en_cours(self): return type_job if job else None
        def lancer(self, md): return False
        def lancer_transcription(self, md): return False
    return _G()


def _faux_mistral(job=None, tache="cr"):
    from PySide6.QtCore import QObject, Signal

    class _M(QObject):
        demarre = Signal(object)
        termine = Signal(object, object)
        echoue = Signal(object, str)
        transcription_terminee = Signal(object, object)
        transcription_echouee = Signal(object, str)

        def disponible(self): return True
        def job_en_cours(self): return job
        def tache_en_cours(self): return tache if job else None
        def lancer(self, *a, **k): return False
        def lancer_transcription(self, *a, **k): return False
    return _M()


def _store_c2(racine: Path):
    from debrief_meet.core.bluemind.store import Evenement, StoreCalendrier

    store = StoreCalendrier(racine / "bm.sqlite3")
    debut = datetime(2026, 11, 26, 14, 0)
    ms = int(debut.timestamp() * 1000)
    store.upsert_evenements([Evenement(
        uid="evt-demo", cal_uid="cal", debut_ms=ms, fin_ms=ms + 3600_000, journee_entiere=False,
        titre="Démo portail — prospect", lieu="", organisateur={"nom": "Moi", "email": ""},
        invites=[{"nom": "Dario", "email": "", "part_status": "Accepted"}])])
    return store


def _rendre_chantier_2(sortie: Path, racine: Path) -> list[Path]:
    """Liste + panneau de détail (docs/54 §4.2-4.4, §4.7), fenêtre 1280×800, avec les
    données de la maquette : chaque état sélectionné, mode local, sélection multiple,
    renommage, filtre « Sans CR », menus ⋯ et flèche."""
    from datetime import date

    from debrief_meet.core import mode_transcription
    from debrief_meet.core.modes import MachineEtats, Mode
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale

    rendus: list[Path] = []
    app = QApplication.instance()

    def fenetre_pour(mode: str, sous: str, job=None, tache="cr", diar_job=None, diar_type=None):
        dossier = racine / sous / "reunions"
        chemins = _peupler_c2(dossier, locuteurs=(mode == mode_transcription.LOCAL))
        cfg = _config_demo(racine / sous, mode)
        cfg.set("dossier_reunions", str(dossier))
        mode_transcription.initialiser(cfg)
        job_chemin = chemins[job] if job is not None else None
        diar_chemin = chemins[diar_job] if diar_job is not None else None
        fen = FenetrePrincipale(
            MachineEtats(), cfg, gestionnaire=_faux_diar(diar_chemin, diar_type),
            bluemind_store=_store_c2(racine / sous),
            gestionnaire_cr_mistral=_faux_mistral(job_chemin, tache))
        fen._reunion_view._modele.definir_aujourdhui(date(2026, 11, 28))
        fen._reunion_view.recharger()
        fen.resize(1280, 800)
        return fen, chemins

    def capture(fen, nom):
        app.processEvents()
        chemin = sortie / f"{nom}.png"
        fen.grab().save(str(chemin))
        rendus.append(chemin)

    def selectionner(fen, *chemins):
        vue = fen._reunion_view
        rows = [vue._modele.ligne_pour_chemin(c) for c in chemins]
        vue._selectionner_lignes(rows)

    # Distant : chaque état sélectionné
    fen, ch = fenetre_pour(mode_transcription.DISTANT, "distant", job=3, tache="cr")
    for i, nom in ((0, "01_cr_disponible"), (1, "02_transcrit"), (2, "03_audio_seul"),
                   (3, "04_cr_en_cours")):
        selectionner(fen, ch[i])
        capture(fen, nom)
    selectionner(fen, ch[0])
    panneau = fen._reunion_view._panneau
    _rendre_menu(panneau.menu_plus(), sortie / "10_menu_plus_cr.png")
    rendus.append(sortie / "10_menu_plus_cr.png")
    _rendre_menu(panneau.menu_principale(), sortie / "11_menu_fleche_copier_cr.png")
    rendus.append(sortie / "11_menu_fleche_copier_cr.png")
    _rendre_menu(panneau.menu_copie(), sortie / "12_menu_copier_transcription.png")
    rendus.append(sortie / "12_menu_copier_transcription.png")
    selectionner(fen, ch[2])
    _rendre_menu(panneau.menu_plus(), sortie / "14_menu_plus_audio.png")
    rendus.append(sortie / "14_menu_plus_audio.png")
    # Sélection multiple
    selectionner(fen, ch[0], ch[2], ch[5])
    capture(fen, "05_selection_multiple")
    # Renommage en cours
    selectionner(fen, ch[0])
    panneau.commencer_renommage()
    panneau.champ_titre.setText("Point hebdo commerce — semaine 48")
    capture(fen, "06_renommage")
    panneau.annuler_renommage()
    # Filtre « Sans CR »
    fen._reunion_view._volet.filtres.choisir("sans_cr")
    selectionner(fen, ch[1])
    capture(fen, "07_filtre_sans_cr")
    fen._reunion_view._volet.filtres.choisir("toutes")
    # Enregistrement : bouton « Arrêter · chrono » + ligne « En cours »
    fen.definir_etat_enregistrement(Mode.REUNION, 23 * 60 + 41)
    selectionner(fen, ch[0])
    capture(fen, "09_enregistrement_bouton")
    fen.definir_etat_enregistrement(Mode.IDLE, 0)
    # Préférences : barre « ← Réunions » (le contenu des Préférences est le chantier 4)
    fen.afficher_preferences()
    capture(fen, "30_preferences_retour")
    fen.afficher_reunion()
    fen._recording_controller._timer.stop()

    # Transcription en cours (Mistral) sur l'audio seul
    fen, ch = fenetre_pour(mode_transcription.DISTANT, "jobtr", job=2, tache="transcription")
    selectionner(fen, ch[2])
    capture(fen, "08_transcription_en_cours")
    fen._recording_controller._timer.stop()

    # Flèche « Générer le CR » : aucun job en cours (sinon le bouton est inactif)
    fen, ch = fenetre_pour(mode_transcription.DISTANT, "libre")
    selectionner(fen, ch[1])
    _rendre_menu(fen._reunion_view._panneau.menu_principale(), sortie / "13_menu_fleche_generer.png")
    rendus.append(sortie / "13_menu_fleche_generer.png")
    capture(fen, "02b_transcrit_sans_job")
    fen._recording_controller._timer.stop()

    # Local : locuteurs détectés → « Nommer les locuteurs (3) » ; aucun → « Identifier »
    fen, ch = fenetre_pour(mode_transcription.LOCAL, "local")
    selectionner(fen, ch[4])
    capture(fen, "20_local_nommer")
    selectionner(fen, ch[1])
    capture(fen, "21_local_identifier")
    _rendre_menu(fen._reunion_view._panneau.menu_plus(), sortie / "22_local_menu_plus.png")
    rendus.append(sortie / "22_local_menu_plus.png")
    fen._recording_controller._timer.stop()
    fen, ch = fenetre_pour(mode_transcription.LOCAL, "local_diar", diar_job=1, diar_type="diarization")
    selectionner(fen, ch[1])
    capture(fen, "23_local_identification_en_cours")
    fen._recording_controller._timer.stop()
    return rendus


# ── Chantier 4 : Préférences en 5 sections ──────────────────────────────────────

def _rendre_chantier_4(sortie: Path, racine: Path) -> list[Path]:
    """Les 5 sections (docs/54 §4.11) dans la fenêtre principale à 1280×800, en mode
    distant puis local (mode figé = mode de la config), + le bandeau « redémarrage »
    (radio basculée sans redémarrer) et les blocs repliés dépliés. Chaque écran est
    aussi rendu en 1280×1500 (`_long`) pour voir le bas des sections qui défilent."""
    from debrief_meet.core import mode_transcription
    from debrief_meet.core.modes import MachineEtats
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale

    rendus: list[Path] = []
    app = QApplication.instance()

    def capture(fen, nom, long=False):
        app.processEvents()
        chemin = sortie / f"{nom}.png"
        fen.grab().save(str(chemin))
        rendus.append(chemin)
        if long:
            fen.resize(1280, 1500)
            app.processEvents()
            chemin = sortie / f"{nom}_long.png"
            fen.grab().save(str(chemin))
            rendus.append(chemin)
            fen.resize(1280, 800)

    for mode in (mode_transcription.DISTANT, mode_transcription.LOCAL):
        cfg = _config_demo(racine / mode, mode)
        (racine / mode / "reunions").mkdir(parents=True, exist_ok=True)
        cfg.set("dossier_reunions", "~/Documents/debriefMeet")
        cfg.set("mistral_cle_api", "cle-de-demonstration")
        # Lexique et modèles de la maquette (aucune donnée réelle).
        cfg.set("lexique_corrections", [{"entendu": "blue mind, bloomind", "ecrire": "BlueMind"}])
        mode_transcription.initialiser(cfg)
        fen = FenetrePrincipale(MachineEtats(), cfg)
        fen.resize(1280, 800)
        # Montrée (offscreen) : sans show(), les labels à retour à la ligne du bandeau
        # et le bloc local fraîchement révélé gardent une hauteur périmée au grab().
        fen.show()
        fen.afficher_preferences()
        vue = fen._preferences_view
        vue._compte_mistral._afficher_statut("Connexion réussie", "#157A52", succes=True)
        for i, (titre, _sous, _f) in enumerate(vue._sections(), start=1):
            vue.afficher_section(titre)
            capture(fen, f"{mode}_{i}_{titre.lower()}", long=True)

        vue.afficher_section("Transcription")
        vue._compte_mistral._avance.deplier()
        capture(fen, f"{mode}_2b_transcription_avance", long=True)
        vue._compte_mistral._avance.deplier(False)
        vue.afficher_section("BlueMind")
        vue._avance_bm.deplier()
        vue._quelles_reunions.deplier()
        capture(fen, f"{mode}_4b_bluemind_avance")

        # Bandeau : l'utilisateur choisit l'autre mode, sans redémarrer.
        vue.afficher_section("Transcription")
        autre = vue._radio_distant if mode == mode_transcription.LOCAL else vue._radio_local
        autre.setChecked(True)
        capture(fen, f"{mode}_2c_bandeau_redemarrage", long=True)
        fen._recording_controller._timer.stop()
    return rendus


CHANTIERS = {
    "1": _rendre_chantier_1,
    "2": _rendre_chantier_2,
    "4": _rendre_chantier_4,
}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--chantier", required=True, choices=sorted(CHANTIERS))
    p.add_argument("--sortie", required=True, type=Path)
    args = p.parse_args()

    app = QApplication.instance() or QApplication(sys.argv)
    from debrief_meet.ui.polices import charger_polices
    from debrief_meet.ui.theme import charger_theme
    charger_polices(app)
    charger_theme(app)

    args.sortie.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rendu-refonte-") as tmp:
        for chemin in CHANTIERS[args.chantier](args.sortie, Path(tmp)):
            print(chemin)


if __name__ == "__main__":
    main()
