"""Coquille de la fenêtre principale (docs/54 §4.1) — barre du haut (`BarreHaut`)
+ zone de contenu empilée : la page Réunions (liste + panneau de détail) et les
Préférences, ouvertes par l'engrenage avec un retour « ← Réunions ». Plus d'onglets
depuis la refonte (Dictée et Journal retirés, docs/54 §5).
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core import mode_transcription
from debrief_meet.core.bluemind.store import StoreCalendrier
from debrief_meet.core.bluemind.sync import SynchroCalendrier
from debrief_meet.core.config import Config
from debrief_meet.core.modes import EtatVisuel, MachineEtats, Mode
from debrief_meet.core.verificateur_maj import VerificateurMaj
from debrief_meet.platform.interfaces import DemarrageAuto, MoteurTranscription, PressePapiers
from debrief_meet.ui.barre_haut import BarreHaut
from debrief_meet.ui.gestionnaire_diarization import GestionnaireDiarization
from debrief_meet.ui.gestionnaire_file import GestionnaireFile
from debrief_meet.ui.generateur_cr_mistral import GestionnaireCRMistral
from debrief_meet.ui.preferences_view import PreferencesView
from debrief_meet.ui.recording_controller import RecordingController
from debrief_meet.ui.reunion_view import ReunionView
from debrief_meet.ui.sortie import confirmer_sortie
from debrief_meet.ui.theme import C

# Couleur du logo par état d'activité (None = couleur de marque). Les états à
# pastille (ERREUR, RESULTAT_A_VOIR — docs/54 §4.12) gardent la couleur de marque :
# ils signalent depuis le tray ce que la liste, dans la fenêtre, montre déjà.
_COULEURS_LOGO = {
    EtatVisuel.ENREGISTREMENT: C.TRAY_RECORDING,
    EtatVisuel.TRANSCRIPTION: C.TRAY_TRANSCRIBE,
    EtatVisuel.TERMINE: C.TRAY_DONE,
}

# Identifiants **stables** des pages (ids du QButtonGroup) — et non des positions dans
# la pile : `_index_pages` traduit l'identifiant en index réel rendu par `addWidget()`
# (la pile a déjà compté des pages optionnelles — Dictée/Journal, retirées par docs/54
# §5 — et la refonte en prévoit d'autres).
PAGE_REUNION, PAGE_PREFERENCES = range(2)

# Liseré autour de la fenêtre : nécessaire seulement là où le gestionnaire de
# fenêtres n'apporte pas d'ombre portée (Wayland/GNOME, cf. `_construire`). macOS et
# Windows dessinent la leur, un liseré y ferait doublon.
_BORDURE_FENETRE = sys.platform.startswith("linux")


class FenetrePrincipale(QMainWindow):
    # Clic sur le badge de mise à jour de la barre (docs/54 §4.13) — câblé
    # par `ui/maj_actions.brancher`.
    maj_cliquee = Signal()
    # Relais de `ReunionView.reunion_ouverte` (pastilles du tray, docs/54 §4.12).
    reunion_ouverte = Signal(object)
    # Relais de `ReunionView.reunions_listees` (réconciliation des pastilles).
    reunions_listees = Signal(object)

    def __init__(
        self,
        machine: MachineEtats,
        config: Config,
        demarrage_auto: DemarrageAuto | None = None,
        presse_papiers: PressePapiers | None = None,
        gestionnaire: GestionnaireDiarization | None = None,
        moteur: MoteurTranscription | None = None,
        reappliquer_raccourcis: Callable[[], list[str]] | None = None,
        bluemind_reinitialiser_sync: Callable[[], None] | None = None,
        bluemind_declencher_sync: Callable[[], None] | None = None,
        bluemind_sur_ouverture: Callable[[], None] | None = None,
        bluemind_store: StoreCalendrier | None = None,
        bluemind_synchro: SynchroCalendrier | None = None,
        gestionnaire_cr_mistral: GestionnaireCRMistral | None = None,
        parent: QWidget | None = None,
        verificateur_maj: VerificateurMaj | None = None,
        file: GestionnaireFile | None = None,
    ) -> None:
        super().__init__(parent)
        self._machine = machine
        self._bluemind_sur_ouverture = bluemind_sur_ouverture
        self.setWindowTitle("debriefMeet")
        self.resize(1280, 800)

        self._reunion_view = ReunionView(
            config, machine, presse_papiers, gestionnaire, bluemind_store, gestionnaire_cr_mistral,
            bluemind_synchro, self, file=file)
        self.file = self._reunion_view.file
        self._preferences_view = PreferencesView(
            config, demarrage_auto, moteur, reappliquer_raccourcis,
            bluemind_reinitialiser_sync, bluemind_declencher_sync, self,
            verificateur_maj=verificateur_maj,
            garde_sortie=self.confirmer_sortie)

        self._pages = QStackedWidget(self)
        self._index_pages: dict[int, int] = {}
        self._ajouter_page(PAGE_REUNION, self._reunion_view)
        self._ajouter_page(PAGE_PREFERENCES, self._preferences_view)
        # « Vérifier le micro » d'un échec « aucun son » (docs/54 §4.8).
        self._reunion_view.preferences_demandees.connect(self._afficher_reglages_audio)
        self._reunion_view.section_demandee.connect(self._afficher_section)
        self._reunion_view.reunion_ouverte.connect(self.reunion_ouverte)
        self._reunion_view.reunions_listees.connect(self.reunions_listees)

        toolbar = self._construire_toolbar()

        centre = QWidget(self)
        centre.setObjectName("fenetreCentre")
        layout = QVBoxLayout(centre)
        layout.setSpacing(0)
        layout.addWidget(toolbar)
        layout.addWidget(self._pages, 1)
        self.setCentralWidget(centre)
        if _BORDURE_FENETRE:
            # Sous Wayland, GNOME impose les décorations côté client et le plugin Qt
            # `adwaita` ne dessine AUCUNE ombre portée, contrairement aux applications
            # GTK natives : notre fenêtre blanche devient alors indiscernable d'un
            # fond blanc (constaté chez le premier utilisateur Linux). On trace donc
            # notre propre liseré — indépendant du plugin de décoration, donc valable
            # sous Wayland comme sous X11.
            #
            # ⚠️ Les marges de 1 px ne sont PAS cosmétiques : à marges nulles, les
            # widgets enfants peignent par-dessus le liseré et seul le bord haut
            # survit (livré ainsi le 2026-08-18, invisible sur les côtés).
            #
            # ⚠️ Le liseré borde la zone CLIENT, pas la fenêtre : le bandeau système
            # (titre + boutons) est peint par le plugin de décoration `libadwaita.so`,
            # hors de portée de tout style ou `paintEvent` de l'app — il reste donc
            # sans contour. Limite acceptée, avec les 2 sorties écartées : docs/49
            # §6.5.1. Ne pas la traiter comme un bug de feuille de style.
            layout.setContentsMargins(1, 1, 1, 1)
            centre.setStyleSheet(
                f"#fenetreCentre {{ border: 1px solid {C.CONTOUR_FENETRE}; }}")
        else:
            layout.setContentsMargins(0, 0, 0, 0)

        # Référence conservée : un RecordingController sans propriétaire est
        # éligible au GC (cf. sa docstring), ce qui couperait ses connexions.
        self._recording_controller = RecordingController(machine, self, self)

        self.definir_etat_visuel(EtatVisuel.REPOS)

    def _ajouter_page(self, id_page: int, vue: QWidget) -> None:
        """`addWidget()` rend l'index réel : les constantes PAGE_* restent des
        identifiants stables, jamais des positions dans la pile."""
        self._index_pages[id_page] = self._pages.addWidget(vue)

    # ── Barre du haut ───────────────────────────────────────────────────────────

    def _construire_toolbar(self) -> QWidget:
        barre = BarreHaut(local=mode_transcription.avec_transcription_locale(), parent=self)
        self._barre = barre
        self._label_version = barre.version
        self._bouton_prefs = barre.bouton_prefs
        self._bouton_retour = barre.bouton_retour
        self._bouton_enregistrement = barre.bouton_enregistrement
        barre.preferences_demandees.connect(self.afficher_preferences)
        barre.retour_demande.connect(self.afficher_reunion)
        barre.recherche_change.connect(self._reunion_view.definir_recherche)
        barre.import_demande.connect(self._reunion_view.importer_enregistrement)
        # États vides (docs/54 §4.10) : « Effacer la recherche » vide le champ ; sans
        # aucune réunion, la recherche est grisée.
        self._reunion_view.recherche_effacee.connect(barre.recherche.clear)
        self._reunion_view.aucune_reunion_change.connect(self._griser_recherche)
        self._griser_recherche(self._reunion_view._volet.aucune_reunion())
        barre.bouton_enregistrement.demande_bascule.connect(self._machine.toggle_reunion)

        # Badge de mise à jour (docs/54 §4.13) — porté par la barre, piloté par
        # `ui/maj_actions.ControleurMaj` (états, popover).
        self.badge_maj = barre.badge_maj
        self.badge_maj.clicked.connect(self.maj_cliquee)
        return barre

    def _griser_recherche(self, aucune_reunion: bool) -> None:
        """Sans aucune réunion, la recherche est inactive et estompée (opacité 0,6 de
        la maquette `EtatsVides` : la feuille de style locale du champ masquerait un
        `:disabled` du thème)."""
        champ = self._barre.recherche
        champ.setEnabled(not aucune_reunion)
        if aucune_reunion:
            effet = QGraphicsOpacityEffect(champ)
            effet.setOpacity(0.6)
            champ.setGraphicsEffect(effet)
        else:
            champ.setGraphicsEffect(None)

    # ── Enregistrement (relayé par le RecordingController) ─────────────────────

    def definir_etat_enregistrement(self, mode_actif: Mode, secondes: int) -> None:
        self._bouton_enregistrement.definir_etat(mode_actif, secondes)
        self._reunion_view.definir_etat_enregistrement(mode_actif, secondes)

    def definir_source_niveaux(self, source) -> None:
        """Vu-mètres du panneau d'enregistrement (docs/54 §4.5) : `source()` rend les
        niveaux des deux pistes (`OrchestrateurReunion.niveaux`), ou None au repos."""
        self._reunion_view.definir_source_niveaux(source)

    # ── Navigation ─────────────────────────────────────────────────────────────

    def afficher_reunion(self) -> None:
        self._barre.afficher_preferences(False)
        self._pages.setCurrentIndex(self._index_pages[PAGE_REUNION])
        self._signaler_reunion_regardee()

    def _signaler_reunion_regardee(self) -> None:
        """La réunion du panneau redevient sous les yeux (retour sur la page Réunions,
        fenêtre réactivée) sans changement de sélection : sa pastille « à voir » /
        « en échec », posée pendant qu'on était ailleurs, doit tomber — sinon elle
        reste jusqu'à ce qu'on re-sélectionne une réunion déjà sélectionnée."""
        if not self.isActiveWindow():
            return
        if self._pages.currentIndex() != self._index_pages[PAGE_REUNION]:
            return
        affichee = self._reunion_view.reunion_affichee()
        if affichee is not None:
            self.reunion_ouverte.emit(affichee)

    def changeEvent(self, event) -> None:  # noqa: N802 — override Qt
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange:
            self._signaler_reunion_regardee()

    def _afficher_reglages_audio(self) -> None:
        """« Vérifier le micro » (docs/54 §4.8) : le micro vit dans Transcription."""
        self._afficher_section("Transcription")

    def _afficher_section(self, titre: str) -> None:
        self.afficher_preferences()
        self._preferences_view.afficher_section(titre)

    def agir_sur_la_file(self, cle: str) -> None:
        """Sortie de pause choisie depuis une notification (clé de `textes_file`)."""
        self._reunion_view.agir_sur_la_file(cle)

    def confirmer_sortie(self) -> bool:
        """Garde de toute sortie demandée depuis l'interface (`ui/sortie.py`)."""
        return confirmer_sortie(self._machine, self, self.file,
                                self._reunion_view.titre_dans_la_file)

    def afficher_preferences(self) -> None:
        self._barre.afficher_preferences(True)
        self._pages.setCurrentIndex(self._index_pages[PAGE_PREFERENCES])

    def selectionner_reunion(self, chemin_md) -> None:
        """Relais pour le clic sur une notification (cf. tray) — ouvre la page
        Réunion et sélectionne la ligne visée."""
        self.afficher_reunion()
        self._reunion_view.selectionner_reunion(chemin_md)

    def copier_cr(self, chemin_md) -> bool:
        """Bouton « Copier le CR » d'une notification (docs/55 §7.1) : même copie
        **mise en forme** que le clic sur le bouton de la fenêtre (docs/51), sans
        ouvrir la fenêtre. False si la réunion n'a pas (ou plus) de CR."""
        return self._reunion_view._copier_cr_mis_en_forme(Path(str(chemin_md)))

    def generer_cr(self, chemin_md) -> None:
        """Bouton « Générer le CR » d'une notification (docs/55 §7.1) : ouvre la
        réunion puis lance le MÊME flux que le bouton de la fenêtre — association
        BlueMind proposée avant, confirmation si un CR existe déjà."""
        chemin = Path(str(chemin_md))
        self.selectionner_reunion(chemin)
        self._reunion_view._generer_cr_mistral(chemin)

    def montre_reunion(self, chemin_md) -> bool:
        """La réunion est-elle sous les yeux de l'utilisateur : fenêtre visible et
        active, page Réunion, et c'est elle (seule) qui occupe le panneau ? Comparé par
        identité horodatée — le dossier a pu être renommé pendant le job."""
        if not (self.isVisible() and self.isActiveWindow()):
            return False
        if self._pages.currentIndex() != self._index_pages[PAGE_REUNION]:
            return False
        affichee = self._reunion_view.reunion_affichee()
        if affichee is None:
            return False
        from debrief_meet.core.fichiers import identite_reunion
        return identite_reunion(Path(affichee)) == identite_reunion(Path(str(chemin_md)))

    def definir_reunion_active(self, chemin_md) -> None:
        """Relais de `OrchestrateurReunion.reunion_demarree` (docs/43 §9) — la page
        Réunion doit surveiller le sous-dossier de la réunion en cours."""
        self._reunion_view.definir_reunion_active(chemin_md)

    def relier_enregistrement(self, orch) -> None:
        """Partage du moteur local entre l'enregistrement et la file (ticket #19) :
        le premier arrivé le garde, l'autre attend."""
        orch.definir_moteur_demande(self.file.travail_local)
        self.file.definir_moteur_reserve(orch.moteur_pris)
        orch.direct_cede.connect(self._reunion_view.sur_direct_cede)
        # Mis en queue : « Arrêter et quitter » ne doit pas lancer une transcription au
        # moment où l'app se ferme.
        orch.a_transcrire.connect(self._transcrire_a_l_arret, Qt.ConnectionType.QueuedConnection)
        orch.etat_visuel_change.connect(self._sur_etat_enregistrement)

    @Slot(object)
    def _transcrire_a_l_arret(self, md) -> None:
        self.file.transcrire([md])

    @Slot(object)
    def _sur_etat_enregistrement(self, etat: EtatVisuel) -> None:
        if etat in (EtatVisuel.TERMINE, EtatVisuel.REPOS):
            self.file.poursuivre()

    def showEvent(self, event) -> None:
        # Déclencheur de sync BlueMind « ouverture de la fenêtre » (docs/40 §5) —
        # no-op si l'interco n'est pas configurée ou si une sync tourne déjà.
        if self._bluemind_sur_ouverture is not None:
            self._bluemind_sur_ouverture()
        super().showEvent(event)

    # ── Mise à jour (badge de la barre, docs/54 §4.13) ──────────────────────────

    def maj_badge_visible(self) -> bool:
        return not self.badge_maj.isHidden()

    # ── État visuel (icône toolbar) ──────────────────────────────────────────────

    def definir_etat_visuel(self, etat: EtatVisuel) -> None:
        """Le logo de la barre porte l'état d'activité (rouge pendant l'enregistrement,
        orange pendant un traitement…), couleur de marque au repos."""
        self._barre.definir_couleur_logo(_COULEURS_LOGO.get(etat))
