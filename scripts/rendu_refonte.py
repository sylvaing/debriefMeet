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


def _rendre_chantier_3(sortie: Path, racine: Path) -> list[Path]:
    """Erreurs dans le panneau + état Échec + dialogues revus (docs/54 §4.8-4.9) :
    les 4 bandeaux et le générique, la ligne « Échec » de la liste, la variante
    « CR déjà là », puis chaque dialogue en overlay de la fenêtre."""
    from datetime import date

    from debrief_meet.core import mode_transcription
    from debrief_meet.core.erreurs_traitement import classer
    from debrief_meet.core.mistral.client import (
        ErreurAuthMistral,
        ErreurPaiementMistral,
        ErreurQuotaMistral,
        ErreurServeurMistral,
    )
    from debrief_meet.core.mistral.pipeline import ErreurAucunAudioMistral
    from debrief_meet.core.modes import MachineEtats
    from debrief_meet.ui import actions_reunion as A
    from debrief_meet.ui import dialogues
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale

    rendus: list[Path] = []
    app = QApplication.instance()
    dossier = racine / "c3" / "reunions"
    ch = _peupler_c2(dossier)
    cfg = _config_demo(racine / "c3", mode_transcription.DISTANT)
    cfg.set("dossier_reunions", str(dossier))
    mode_transcription.initialiser(cfg)
    fen = FenetrePrincipale(MachineEtats(), cfg, gestionnaire=_faux_diar(),
                            bluemind_store=_store_c2(racine / "c3"),
                            gestionnaire_cr_mistral=_faux_mistral())
    vue = fen._reunion_view
    vue._modele.definir_aujourdhui(date(2026, 11, 28))
    fen.resize(1280, 800)

    def capture(nom):
        app.processEvents()
        chemin = sortie / f"{nom}.png"
        fen.grab().save(str(chemin))
        rendus.append(chemin)

    def echec(md, tache, exc):
        vue._modele.definir_echec(md, A.EchecReunion(tache, classer(exc)))
        vue.recharger()
        vue._selectionner_lignes([vue._modele.ligne_pour_chemin(md)])

    cas = (
        ("40_quota", A.TACHE_TRANSCRIPTION_MISTRAL, ErreurQuotaMistral(
            "Quota dépassé (429) sur v1/audio/transcriptions : backend_out_of_capacity (code 3505)")),
        ("41_paiement", A.TACHE_CR, ErreurPaiementMistral("Paiement requis (402) sur v1/chat/completions")),
        ("42_cle", A.TACHE_CR, ErreurAuthMistral("Authentification refusée (401) sur v1/chat/completions")),
        ("43_aucun_audio", A.TACHE_TRANSCRIPTION_MISTRAL, ErreurAucunAudioMistral("silence")),
        ("44_generique", A.TACHE_CR, ErreurServeurMistral(
            "Erreur serveur (500) sur v1/chat/completions : {\"object\":\"error\",\"message\":\"internal\"}")),
    )
    for nom, tache, exc in cas:
        echec(ch[1], tache, exc)
        capture(nom)
    # Ligne « Échec » dans la liste pendant qu'on regarde une autre réunion, puis la
    # variante d'une réunion qui a déjà son CR (Copier le CR reste principal).
    echec(ch[2], A.TACHE_TRANSCRIPTION_MISTRAL, ErreurAucunAudioMistral("silence"))
    vue._selectionner_lignes([vue._modele.ligne_pour_chemin(ch[3])])
    capture("45_liste_ligne_echec")
    echec(ch[0], A.TACHE_CR, ErreurQuotaMistral("Quota dépassé (429) sur v1/chat/completions"))
    capture("46_echec_avec_cr")

    # Dialogues (§4.9), en overlay de la fenêtre
    vue._selectionner_lignes([vue._modele.ligne_pour_chemin(ch[3])])
    dlgs = (
        ("50_dlg_supprimer", dict(titre="Supprimer « Point hebdo commerce » ?",
            description="La transcription, le compte-rendu et l’audio seront supprimés définitivement.",
            label_action="Supprimer", icone="trash")),
        ("51_dlg_supprimer_n", dict(titre="Supprimer 3 réunions ?",
            description="Point hebdo commerce, Réunion du 25 nov., Atelier partenaires — "
            "transcriptions, comptes-rendus et audio compris. C’est définitif.",
            label_action="Supprimer les 3", icone="trash")),
        ("52_dlg_supprimer_audio", dict(titre="Supprimer l’audio de cette réunion ?",
            description="La transcription et le compte-rendu sont conservés. Sans audio, la réunion "
            "ne pourra plus être retranscrite ni ses locuteurs identifiés.",
            label_action="Supprimer l’audio", icone="microphone-slash", note="Libère environ 40 Mo.")),
        ("53_dlg_remplacer_cr", dict(titre="Remplacer le compte-rendu ?",
            description="Le CR actuel sera remplacé par une nouvelle version rédigée avec le modèle "
            "« CR simple ».", label_action="Remplacer", icone="notebook",
            intention=dialogues.Intention.ACCENT)),
        ("54_dlg_remplacer_transcription", dict(titre="Remplacer la transcription ?",
            description="La transcription actuelle sera remplacée, et les noms des locuteurs devront "
            "être refaits. Le compte-rendu existant n’est pas modifié.", label_action="Retranscrire",
            icone="file-text", intention=dialogues.Intention.ACCENT)),
        ("55_dlg_envoyer_mistral", dict(titre="Envoyer cette réunion à Mistral ?",
            description="L’audio (2 pistes, 48 min) part vers l’API Mistral, hébergée en Europe, pour "
            "la transcription puis le compte-rendu. Rien n’est envoyé sans votre accord.",
            label_action="Envoyer", icone="file-arrow-up", intention=dialogues.Intention.ACCENT,
            note="Cette question n’est posée qu’une fois.")),
        ("56_dlg_quitter", dict(titre="Une réunion est en cours d’enregistrement",
            description="Quitter debriefMeet arrête l’enregistrement. L’audio déjà capté est conservé.",
            label_action="Arrêter et quitter", label_annuler="Continuer", icone="record-fill")),
    )
    for nom, kw in dlgs:
        dlg = dialogues.construire_confirmation(fen, **kw)
        dlg.show()
        capture(nom)
        dlg.done(0)
    fen._recording_controller._timer.stop()
    return rendus


# ── Chantier 5 : feuille d'association BlueMind ─────────────────────────────────

def _store_c5(racine: Path):
    """Les 3 événements de la maquette le 26 nov. (« Démo portail » chevauche la réunion
    de 14:00) + un seul événement le 25 nov., à 17:00, loin de la réunion de 10:15."""
    from debrief_meet.core.bluemind.store import Evenement, StoreCalendrier

    def evt(uid, titre, debut, minutes, organisateur, invites):
        ms = int(debut.timestamp() * 1000)
        return Evenement(uid=uid, cal_uid="cal", debut_ms=ms, fin_ms=ms + minutes * 60_000,
                         journee_entiere=False, titre=titre, lieu="",
                         organisateur={"nom": organisateur, "email": ""},
                         invites=[{"nom": n, "email": "", "part_status": st} for n, st in invites])

    store = StoreCalendrier(racine / "bm-c5.sqlite3")
    store.upsert_evenements([
        evt("evt-demo", "Démo portail — prospect", datetime(2026, 11, 26, 14, 0), 60, "Moi",
            [("Dario", "Accepted"), ("Camille", "Accepted"), ("Jordan", "Tentative"),
             ("Sasha", "Declined"), ("Lou", "NeedsAction")]),
        evt("evt-av", "Point avant-vente", datetime(2026, 11, 26, 12, 30), 30, "Moi",
            [("Bastien", "Accepted")]),
        evt("evt-dej", "Déjeuner partenaires", datetime(2026, 11, 26, 12, 0), 90, "Cyril",
            [("Moi", "Accepted"), ("Alix", "Accepted")]),
        evt("evt-25", "Point marketing", datetime(2026, 11, 25, 17, 0), 45, "Alix",
            [("Moi", "Accepted"), ("Bastien", "NeedsAction")]),
    ])
    return store


def _rendre_chantier_5(sortie: Path, racine: Path) -> list[Path]:
    """Feuille d'association (docs/54 §4.6) dans la fenêtre 1280×800 : attente de la
    resynchro, liste à 3 événements (un qui chevauche) hors CR puis avant CR, « aucun
    événement » avant CR, après « Voir toute la journée », et le bouton « Associer… »
    du panneau à 0 correspondance."""
    from datetime import date

    from PySide6.QtCore import QObject, Signal

    from debrief_meet.core import mode_transcription
    from debrief_meet.core.modes import MachineEtats
    from debrief_meet.ui.bluemind_association import DialogAssociationBluemind
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale

    class _SynchroSansFin(QObject):
        terminee = Signal(int)
        echouee = Signal(str)

        def configuree(self): return True
        def en_cours(self): return True
        def synchroniser_si_necessaire(self): return False

    rendus: list[Path] = []
    app = QApplication.instance()
    dossier = racine / "c5" / "reunions"
    chemins = _peupler_c2(dossier)
    cfg = _config_demo(racine / "c5", mode_transcription.DISTANT)
    cfg.set("dossier_reunions", str(dossier))
    mode_transcription.initialiser(cfg)
    store = _store_c5(racine / "c5")
    fen = FenetrePrincipale(MachineEtats(), cfg, gestionnaire=_faux_diar(),
                            bluemind_store=store, gestionnaire_cr_mistral=_faux_mistral())
    vue = fen._reunion_view
    vue._modele.definir_aujourdhui(date(2026, 11, 28))
    vue.recharger()
    fen.resize(1280, 800)

    def capture(nom):
        app.processEvents()
        chemin = sortie / f"{nom}.png"
        fen.grab().save(str(chemin))
        rendus.append(chemin)

    def selectionner(chemin):
        vue._selectionner_lignes([vue._modele.ligne_pour_chemin(chemin)])

    def feuille(md, nom, contexte_cr=False, synchro=None, avant=None):
        selectionner(md)
        dlg = DialogAssociationBluemind(md, store, fen, synchro=synchro, contexte_cr=contexte_cr)
        dlg.show()
        # La fenêtre de rendu n'est jamais montrée : `showEvent` ne part pas, on démarre
        # la feuille à la main (même chemin que l'affichage réel).
        dlg.setGeometry(fen.rect())
        dlg._ajuster_hauteur_carte(fen.height())
        dlg.demarrer()
        if avant is not None:
            avant(dlg)
        capture(nom)
        dlg.done(0)
        app.processEvents()

    reunion_26, reunion_25 = chemins[1], chemins[2]
    selectionner(reunion_25)
    capture("60_panneau_associer_sans_correspondance")
    selectionner(reunion_26)
    capture("61_panneau_associer_1_correspond")
    feuille(reunion_26, "62_feuille_attente", synchro=_SynchroSansFin())
    feuille(reunion_26, "63_feuille_3_evenements")
    feuille(reunion_26, "64_feuille_avant_cr", contexte_cr=True)
    feuille(reunion_25, "65_feuille_aucun_evenement_avant_cr", contexte_cr=True)
    feuille(reunion_25, "66_feuille_aucun_evenement", contexte_cr=False)
    feuille(reunion_25, "67_feuille_toute_la_journee", contexte_cr=True,
            avant=lambda d: d.voir_toute_la_journee())
    fen._recording_controller._timer.stop()
    return rendus


# ── Chantier 6 : tray — menu à 3 états, icône à pastilles ───────────────────────

def _rendre_chantier_6(sortie: Path, racine: Path) -> list[Path]:
    """Menu du tray dans ses 3 états (maquette `Tray`) et les icônes par état (maquette
    `IconeTray`), chacune sur barre claire ET sur bandeau sombre GNOME, à 22 px (taille
    réelle) et agrandies ×4 pour l'inspection, plus une planche récapitulative."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPixmap

    from debrief_meet.core import mode_transcription
    from debrief_meet.core.fichiers import chemin_reunion, definir_titre
    from debrief_meet.core.modes import EtatVisuel, MachineEtats
    from debrief_meet.ui.etat_icone import icone_wavemark_pour_etat
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    from debrief_meet.ui.tray import IconeTray

    rendus: list[Path] = []
    cfg = _config_demo(racine, mode_transcription.DISTANT)
    mode_transcription.initialiser(cfg)
    machine = MachineEtats()
    fenetre = FenetrePrincipale(machine, cfg)
    tray = IconeTray(machine, cfg, fenetre_principale=fenetre)

    def menu(nom: str) -> None:
        chemin = sortie / f"tray_menu_{nom}.png"
        _rendre_menu(tray._menu, chemin)
        rendus.append(chemin)

    menu("repos")
    tray.definir_maj_disponible("0.5.1")
    menu("maj")
    md = chemin_reunion(racine / "reunions", datetime(2026, 11, 28, 9, 30))
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# Réunion — 2026-11-28 09:30\n", encoding="utf-8")
    definir_titre(md, "Comité de direction")
    machine.toggle_reunion()
    machine.elapsed_seconds = lambda: 23 * 60 + 41          # chrono de la maquette
    tray._sur_reunion_demarree(md)
    menu("reunion")
    tray._timer_chrono.stop()
    machine.toggle_reunion()
    fenetre._recording_controller._timer.stop()

    etats = (
        ("Repos", EtatVisuel.REPOS),
        ("Enregistrement", EtatVisuel.ENREGISTREMENT),
        ("Traitement", EtatVisuel.TRANSCRIPTION),
        ("Terminé", EtatVisuel.TERMINE),
        ("Résultat à voir", EtatVisuel.RESULTAT_A_VOIR),
        ("Erreur", EtatVisuel.ERREUR),
    )
    # Fonds de la maquette : #ECECEC (barre claire), #1E1E1E (bandeau GNOME).
    barres = (("claire", False, "#ECECEC"), ("sombre", True, "#1E1E1E"))
    for suffixe, sombre, fond in barres:
        for nom, etat in etats:
            for echelle in (1, 4):
                # Rendue À la taille voulue : un QIcon n'agrandit jamais son pixmap.
                icone = icone_wavemark_pour_etat(etat, 22 * echelle, barre_sombre=sombre)
                cote = 44 * echelle
                pm = QPixmap(cote, cote)
                pm.fill(QColor(fond))
                p = QPainter(pm)
                p.drawPixmap(11 * echelle, 11 * echelle,
                             icone.pixmap(22 * echelle, 22 * echelle))
                p.end()
                slug = nom.lower().replace(" ", "_").replace("é", "e").replace("à", "a")
                chemin = sortie / f"icone_{slug}_{suffixe}{'' if echelle == 1 else '_x4'}.png"
                pm.save(str(chemin))
                rendus.append(chemin)

    # Planche : une ligne par barre, les 6 états, agrandis ×3 sur leur fond.
    case, marge = 132, 16
    planche = QPixmap(marge + len(etats) * (case + marge), 2 * (case + 40 + marge) + marge)
    planche.fill(QColor("#F6F7F9"))
    p = QPainter(planche)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    police = QFont("IBM Plex Sans")
    police.setPixelSize(13)
    p.setFont(police)
    for ligne, (_suffixe, sombre, fond) in enumerate(barres):
        y = marge + ligne * (case + 40 + marge)
        for col, (nom, etat) in enumerate(etats):
            x = marge + col * (case + marge)
            p.fillRect(QRect(x, y, case, case), QColor(fond))
            icone = icone_wavemark_pour_etat(etat, 66, barre_sombre=sombre)
            p.drawPixmap(x + (case - 66) // 2, y + (case - 66) // 2, icone.pixmap(66, 66))
            p.setPen(QColor("#1A1D23"))
            libelle = nom + (" — Linux" if sombre and etat is EtatVisuel.REPOS else "")
            p.drawText(QRect(x, y + case + 4, case, 30), Qt.AlignmentFlag.AlignHCenter, libelle)
    p.end()
    chemin = sortie / "icones_planche.png"
    planche.save(str(chemin))
    rendus.append(chemin)
    return rendus


def _rendre_chantier_8(sortie: Path, racine: Path) -> list[Path]:
    """Enregistrement (docs/54 §4.5) : panneau avec bandeau chrono et vu-mètres, fenêtre
    1280×800, la ligne « En cours » sélectionnée. Trois cas : réunion associée
    automatiquement (participants), non associée, son de la visio indisponible ; des
    niveaux différents sur les deux pistes (historique de barres injecté)."""
    from datetime import date, timedelta

    from debrief_meet.core import mode_transcription
    from debrief_meet.core.bluemind.association import Association, InviteAssocie, ecrire
    from debrief_meet.core.fichiers import chemin_reunion, definir_titre
    from debrief_meet.core.modes import MachineEtats, Mode
    from debrief_meet.core.niveaux import NiveauxPistes
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale

    rendus: list[Path] = []
    app = QApplication.instance()
    secondes = 23 * 60 + 41
    # Profils de la maquette (`Enregistrement.dc.html`) : hauteurs de barres en px.
    profil_micro = [14, 26, 34, 20, 30, 12, 22, 4, 0, 0]
    profil_visio = [0, 18, 28, 36, 24, 32, 16, 26, 10, 0]

    def niveau_px(px):
        return 0.0 if px < 8 else (px - 6) / 34

    def cas(sous, titre, participants, profil_m, profil_v, nom, visio=True, micro_nom="Micro MacBook Air"):
        dossier = racine / sous / "reunions"
        _peupler_c2(dossier)
        cfg = _config_demo(racine / sous, mode_transcription.DISTANT)
        cfg.set("dossier_reunions", str(dossier))
        mode_transcription.initialiser(cfg)
        debut = (datetime.now() - timedelta(seconds=secondes)).replace(microsecond=0)
        md = chemin_reunion(dossier, debut, titre)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(f"# Réunion — {debut:%Y-%m-%d %H:%M}\n\n> brouillon\n", encoding="utf-8")
        if titre:
            definir_titre(md, titre)
        if participants:
            ecrire(md, Association(
                event_uid="evt-codir", cal_uid="cal", titre=titre, debut=debut.isoformat(),
                invites=[InviteAssocie(nom=n, email="", part_status="Accepted",
                                       organisateur=(i == 0), coche=True)
                         for i, n in enumerate(participants)]))
        machine = MachineEtats()
        fen = FenetrePrincipale(machine, cfg, gestionnaire=_faux_diar(),
                                bluemind_store=_store_c2(racine / sous),
                                gestionnaire_cr_mistral=_faux_mistral())
        fen._reunion_view._modele.definir_aujourdhui(date.today())
        fen.resize(1280, 800)
        machine.toggle_reunion()
        fen.definir_reunion_active(md)
        fen.definir_etat_enregistrement(Mode.REUNION, secondes)
        fen._recording_controller._timer.stop()
        panneau = fen._reunion_view._panneau_enr
        for pm, pv in zip(profil_m, profil_v):
            source = NiveauxPistes(micro=niveau_px(pm), systeme=niveau_px(pv) if visio else None,
                                   nom_micro=micro_nom)
            panneau.definir_source_niveaux(lambda s=source: s)
            panneau.lire_niveaux()
        panneau.definir_source_niveaux(None)
        app.processEvents()
        chemin = sortie / f"{nom}.png"
        fen.grab().save(str(chemin))
        rendus.append(chemin)

    cas("associee", "Comité de direction", ("Moi", "Alix", "Bastien", "Cyril", "Dario"),
        profil_micro, profil_visio, "80_enregistrement_associe")
    cas("libre", None, (), [0, 0, 6, 20, 34, 28, 30, 18, 26, 22], [0] * 10,
        "81_enregistrement_non_associe")
    cas("sans_visio", "Point hebdo commerce", (), profil_micro, [0] * 10,
        "82_enregistrement_sans_visio", visio=False, micro_nom="MacBook Air Microphone")
    return rendus


def _rendre_chantier_9(sortie: Path, racine: Path) -> list[Path]:
    """Premier lancement, états vides, assistants (docs/54 §4.10, §4.15) : fenêtre
    1280×800 vide / recherche vide / filtres vides, carte de bienvenue (760×720) et
    assistants ouverts dedans, puis les 3 assistants seuls à chaque étape (1280×780)."""
    from datetime import date

    from PySide6.QtWidgets import QWidget

    from debrief_meet.core import mode_transcription
    from debrief_meet.core.bluemind.association import Association, ecrire
    from debrief_meet.core.modes import MachineEtats
    from debrief_meet.ui.assistant_bluemind import AssistantBlueMind
    from debrief_meet.ui.assistant_diarization import AssistantDiarization
    from debrief_meet.ui.assistant_mistral import AssistantMistral
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    from debrief_meet.ui.premier_lancement import PremierLancement

    rendus: list[Path] = []
    app = QApplication.instance()

    def capture(widget, nom):
        app.processEvents()
        chemin = sortie / f"{nom}.png"
        widget.grab().save(str(chemin))
        rendus.append(chemin)

    def fenetre(sous: str, *, bluemind: bool = False, peupler=None):
        cfg = _config_demo(racine / sous, mode_transcription.DISTANT)
        dossier = Path(cfg.get("dossier_reunions"))
        dossier.mkdir(parents=True, exist_ok=True)
        if peupler is not None:
            peupler(dossier)
        if bluemind:
            cfg.set("bluemind_url", "https://bm.votre-entreprise.fr/api")
            cfg.set("bluemind_email", "alix@votre-entreprise.fr")
            cfg.set("bluemind_token", "cle-demo")
        mode_transcription.initialiser(cfg)
        fen = FenetrePrincipale(MachineEtats(), cfg,
                                bluemind_store=_store_c2(racine / sous) if bluemind else None)
        fen._reunion_view._modele.definir_aujourdhui(date(2026, 11, 28))
        fen._reunion_view.recharger()
        fen.resize(1280, 800)
        fen._recording_controller._timer.stop()
        return fen, cfg

    # États vides de la fenêtre
    fen, _ = fenetre("vide")
    capture(fen, "90_aucune_reunion")
    fen, _ = fenetre("vide_bm", bluemind=True)
    capture(fen, "91_aucune_reunion_bluemind_configure")

    fen, _ = fenetre("recherche", peupler=_peupler_reunions)
    fen._barre.recherche.setText("portail client")
    capture(fen, "92_recherche_sans_resultat")

    def tout_traite(dossier):
        _peupler_reunions(dossier)
        for md in dossier.glob("*/transcription.md"):
            md.with_name("CR.md").write_text("**Compte-rendu**\n", encoding="utf-8")
            ecrire(md, Association(event_uid="e", cal_uid="c", titre="", debut="", invites=[]))
    fen, _ = fenetre("filtre", bluemind=True, peupler=tout_traite)
    fen._reunion_view._volet.filtres.choisir("sans_cr")
    capture(fen, "93_filtre_sans_cr_vide")
    fen._reunion_view._volet.filtres.choisir("non_associees")
    capture(fen, "94_filtre_non_associees_vide")

    # Carte de bienvenue (premier lancement) et assistants DANS la carte
    def bienvenue(sous):
        cfg = _config_demo(racine / sous, mode_transcription.DISTANT)
        cfg.set("accueil_fait", False)
        hote = QWidget()
        hote.resize(760, 720)
        carte = PremierLancement(cfg, hote)
        carte.show()
        return hote, carte

    hote, carte = bienvenue("bienvenue")
    capture(hote, "95_bienvenue")
    carte.champ_cle.setText("cle-demo")
    carte._sur_cle_ok("cle-demo")
    carte._apres_assistant_bluemind()
    capture(hote, "96_bienvenue_cle_verifiee_agenda_connecte")
    hote, carte = bienvenue("bienvenue2")
    carte.lien_guide.click()
    capture(hote, "97_bienvenue_guide_mistral_dans_la_carte")
    carte.assistant._btn_annuler.click()
    carte.bouton_agenda.click()
    carte.assistant.aller(2)
    capture(hote, "98_bienvenue_agenda_bluemind_dans_la_carte")

    # Assistants seuls (overlay), chaque étape
    def assistant(fabrique, prefixe, n):
        hote = QWidget()
        hote.resize(1280, 780)
        dlg = fabrique(hote)
        dlg.show()
        for i in range(n):
            if i == n - 1:
                dlg.assistant._succes = True
            dlg.assistant.aller(i)
            capture(hote, f"{prefixe}_{i + 1}")
        dlg.close()
        return dlg

    cfg = _config_demo(racine / "assistants", mode_transcription.DISTANT)
    # L'assistant Locuteurs pré-remplit le token du cache Hugging Face du POSTE : les
    # rendus ne doivent rien lire de la machine.
    from debrief_meet.core import diarization
    diarization._token_hf = lambda: None
    assistant(lambda h: AssistantMistral(cfg, h), "60_mistral_etape", 4)
    assistant(lambda h: AssistantBlueMind(cfg, h), "70_bluemind_etape", 4)
    assistant(lambda h: AssistantDiarization(h), "80_locuteurs_etape", 5)
    # BlueMind, étape 3 : attente du test, puis échec
    hote = QWidget()
    hote.resize(1280, 780)
    dlg = AssistantBlueMind(cfg, hote, etape=2)
    dlg.show()
    dlg.champ("serveur").setText("bm.votre-entreprise.fr")
    dlg.champ("email").setText("alix@votre-entreprise.fr")
    dlg.champ("cle").setText("cle-demo")
    dlg.assistant._en_test = True
    dlg.assistant._afficher_statut(dlg.assistant.etape().attente)
    dlg.assistant._maj_navigation()
    capture(hote, "73_bluemind_etape_3_test_en_cours")
    dlg.assistant._test_echoue("La connexion a échoué : Authentification refusée (401) "
                               "sur users/votre-entreprise.fr/byEmail/…")
    capture(hote, "74_bluemind_etape_3_echec")
    return rendus


# ── Chantier 7 : mise à jour — badge et popover ─────────────────────────────────

def _rendre_chantier_7(sortie: Path, racine: Path) -> list[Path]:
    """Badge de la barre dans chaque état et popover ouvert (maquettes `Main` vue
    `maj` et `MajCas`), fenêtre 1280×800, versions de la maquette (0.5.0 → 0.5.1)."""
    from datetime import date

    from debrief_meet.core import mise_a_jour, mode_transcription
    from debrief_meet.core.mise_a_jour import Fichier, Manifeste
    from debrief_meet.core.modes import MachineEtats, Mode
    from debrief_meet.core.verificateur_maj import VerificateurMaj
    from debrief_meet.ui import maj_actions
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale

    rendus: list[Path] = []
    app = QApplication.instance()
    fichier = Fichier(nom="debriefmeet_0.5.1_amd64.deb", url="https://exemple.test/x.deb",
                      sha256="0" * 64, taille=1)
    manifeste = Manifeste(version="0.5.1", tag="v0.5.1", date="2026-11-28",
                          notes_url="https://exemple.test/notes",
                          fichiers={"windows": fichier, "macos": fichier, "linux": fichier})

    class _Verif(VerificateurMaj):
        def version_disponible(self): return "0.5.1"
        def manifeste(self): return manifeste
        def telecharger_et_installer(self): return "lance"
        def fichier_pret(self): return racine / "debriefMeet-0.5.1.zip"
        def est_occupe(self): return False

    class _App:
        def quit(self): pass

    mise_a_jour.__version__ = "0.5.0"
    installable = {"oui": True}
    mise_a_jour.installation_possible = lambda: installable["oui"]
    linux = {"oui": False}
    maj_actions.est_linux = lambda: linux["oui"]

    dossier = racine / "reunions"
    chemins = _peupler_c2(dossier)
    cfg = _config_demo(racine, mode_transcription.DISTANT)
    cfg.set("dossier_reunions", str(dossier))
    mode_transcription.initialiser(cfg)
    machine = MachineEtats()
    fen = FenetrePrincipale(machine, cfg, bluemind_store=_store_c2(racine),
                            gestionnaire_cr_mistral=_faux_mistral())
    fen._reunion_view._modele.definir_aujourdhui(date(2026, 11, 28))
    fen._reunion_view.recharger()
    fen._label_version.setText("0.5.0")
    fen.resize(1280, 800)
    fen._reunion_view._selectionner_lignes([fen._reunion_view._modele.ligne_pour_chemin(chemins[0])])
    verif = _Verif(cfg)
    ctrl = maj_actions.ControleurMaj(fen, verif, _App(), machine)
    ctrl.definir_version("0.5.1")

    def capture(nom: str, ouvrir: bool = True) -> None:
        if ouvrir:
            ctrl.ouvrir_popover()
        else:
            ctrl.popover.fermer()
        app.processEvents()
        chemin = sortie / f"{nom}.png"
        fen.grab().save(str(chemin))
        rendus.append(chemin)
        # Gros plan sur la barre et le popover, pour comparer au pixel près.
        zone = fen.grab(fen.rect().adjusted(380, 0, -260, -(800 - 330)))
        chemin = sortie / f"{nom}_zoom.png"
        zone.save(str(chemin))
        rendus.append(chemin)

    capture("01_disponible_badge", ouvrir=False)
    capture("02_disponible_popover")
    ctrl.installer()
    ctrl.sur_progression(44)
    capture("03_telechargement_popover")
    ctrl.sur_telechargement_termine(racine / "debriefMeet-0.5.1.zip")
    capture("04_pret_popover")
    ctrl.choisir_a_la_fermeture()
    capture("05_pret_a_la_fermeture_choisie")
    capture("05b_pret_badge", ouvrir=False)
    mise_a_jour.annuler_demande()
    ctrl.a_la_fermeture = False
    ctrl.sur_telechargement_echoue("sha256")
    capture("06_echec_popover")
    ctrl.definir_version(None)
    ctrl.definir_version("0.5.1")
    installable["oui"], linux["oui"] = False, True
    capture("07_linux_popover")
    installable["oui"], linux["oui"] = True, False
    machine.toggle_reunion()
    fen.definir_etat_enregistrement(Mode.REUNION, 23 * 60 + 41)
    capture("08_pendant_reunion", ouvrir=False)
    machine.toggle_reunion()
    fen.definir_etat_enregistrement(Mode.IDLE, 0)
    fen._recording_controller._timer.stop()
    return rendus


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


def _rendre_revue(sortie: Path, racine: Path) -> list[Path]:
    """Corrections après revue (docs/54 §10) : sélection multiple sans réunion éligible
    (bouton grisé), enregistrement non associé en mode distant (titre unique, rappel
    « Transcrire »), onglet CR vide sans flèche, illustration BlueMind 2, carte de
    bienvenue (« Configurer plus tard »)."""
    from datetime import date, timedelta

    from PySide6.QtWidgets import QWidget

    from debrief_meet.core import mode_transcription
    from debrief_meet.core.fichiers import chemin_reunion
    from debrief_meet.core.modes import MachineEtats, Mode
    from debrief_meet.ui.assistant_etape import pixmap_svg
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    from debrief_meet.ui.panneau_reunion import ONGLET_CR
    from debrief_meet.ui.premier_lancement import PremierLancement

    rendus: list[Path] = []
    app = QApplication.instance()

    def capture(widget, nom):
        app.processEvents()
        chemin = sortie / f"{nom}.png"
        widget.grab().save(str(chemin))
        rendus.append(chemin)

    def fenetre(sous, prompts=None, machine=None):
        dossier = racine / sous / "reunions"
        chemins = _peupler_c2(dossier)
        cfg = _config_demo(racine / sous, mode_transcription.DISTANT)
        cfg.set("dossier_reunions", str(dossier))
        if prompts is not None:
            cfg.set("prompts", prompts)
        mode_transcription.initialiser(cfg)
        fen = FenetrePrincipale(machine or MachineEtats(), cfg, gestionnaire=_faux_diar(),
                                bluemind_store=_store_c2(racine / sous),
                                gestionnaire_cr_mistral=_faux_mistral())
        fen._reunion_view._modele.definir_aujourdhui(date(2026, 11, 28))
        fen._reunion_view.recharger()
        fen.resize(1280, 800)
        fen._recording_controller._timer.stop()
        return fen, chemins

    # Sélection multiple : la réunion « Audio seul » seule + une autre « Audio seul »
    fen, ch = fenetre("selection")
    md2 = chemin_reunion(ch[2].parent.parent, datetime(2026, 11, 25, 15, 0))
    md2.parent.mkdir(parents=True, exist_ok=True)
    md2.write_text(ch[2].read_text(encoding="utf-8"), encoding="utf-8")
    fen._reunion_view.recharger()
    vue = fen._reunion_view
    vue._selectionner_lignes([vue._modele.ligne_pour_chemin(c) for c in (ch[2], md2)])
    capture(fen, "R1_selection_audio_seul_bouton_grise")
    vue._selectionner_lignes([vue._modele.ligne_pour_chemin(c) for c in (ch[0], ch[2])])
    capture(fen, "R2_selection_mixte_bouton_actif")

    # Enregistrement non associé, mode distant
    machine = MachineEtats()
    fen, ch = fenetre("enregistrement", machine=machine)
    secondes = 23 * 60 + 41
    debut = (datetime.now() - timedelta(seconds=secondes)).replace(microsecond=0)
    md = chemin_reunion(ch[0].parent.parent, debut)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(f"# Réunion — {debut:%Y-%m-%d %H:%M}\n\n> brouillon\n", encoding="utf-8")
    machine.toggle_reunion()
    fen.definir_reunion_active(md)
    fen.definir_etat_enregistrement(Mode.REUNION, secondes)
    fen._recording_controller._timer.stop()
    capture(fen, "R3_enregistrement_distant_non_associe")

    # Onglet CR vide, un seul modèle de CR (pas de flèche)
    fen, ch = fenetre("cr_vide", prompts=[{"titre": "CR simple", "contenu": "Résume."}])
    vue = fen._reunion_view
    vue._selectionner_lignes([vue._modele.ligne_pour_chemin(ch[1])])
    vue._panneau.choisir_onglet(ONGLET_CR)
    capture(fen, "R4_onglet_cr_vide_sans_fleche")

    # Illustration BlueMind 2
    import debrief_meet.ui as ui
    chemin = sortie / "R5_bluemind_etape_2.png"
    pixmap_svg(Path(ui.__file__).parent / "assets" / "bluemind_etape_2.svg", 520).save(str(chemin))
    rendus.append(chemin)

    # Carte de bienvenue
    cfg = _config_demo(racine / "bienvenue", mode_transcription.DISTANT)
    cfg.set("accueil_fait", False)
    hote = QWidget()
    hote.resize(760, 760)
    carte = PremierLancement(cfg, hote)
    carte.show()
    capture(hote, "R6_bienvenue_configurer_plus_tard")
    return rendus


CHANTIERS = {
    "1": _rendre_chantier_1,
    "2": _rendre_chantier_2,
    "3": _rendre_chantier_3,
    "4": _rendre_chantier_4,
    "5": _rendre_chantier_5,
    "6": _rendre_chantier_6,
    "7": _rendre_chantier_7,
    "8": _rendre_chantier_8,
    "9": _rendre_chantier_9,
    "revue": _rendre_revue,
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
