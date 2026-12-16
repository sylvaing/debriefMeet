"""Page Réunions (docs/54 §4.2-4.4) — liste à gauche, panneau de détail à droite.

`ReunionView` est le **coordinateur** : il possède le modèle, les gestionnaires de
jobs (transcription locale / locuteurs, Mistral), l'association BlueMind et les
dialogues. Les widgets ne décident de rien :

- `liste_reunions.ListeReunions` — filtres, groupes par période, lignes sans bouton ;
- `panneau_reunion.PanneauReunion` — en-tête, barre d'actions (calculée par la
  fonction pure `actions_reunion.barre_actions`), onglets, aperçu, renommage en place ;
- `panneau_selection.PanneauSelection` — la sélection multiple.

Invariant (2026-08-24) : `recharger()` est l'UNIQUE point de rechargement, et il
rafraîchit aussi le panneau — sinon celui-ci se périme au premier rechargement venu du
watcher de dossier, d'une association ou d'une fin de job.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import (
    QFileSystemWatcher,
    QItemSelection,
    QItemSelectionModel,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut, QTextDocument
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QStackedWidget, QWidget

from debrief_meet.core import mode_transcription
from debrief_meet.core.bluemind import association as bluemind_association
from debrief_meet.core.bluemind.mapping import extraire_locuteurs
from debrief_meet.core.bluemind.matching import evenements_correspondants
from debrief_meet.core.bluemind.store import Evenement, StoreCalendrier
from debrief_meet.core.bluemind.sync import SynchroCalendrier
from debrief_meet.core.config import Config
from debrief_meet.core.erreurs_traitement import Categorie, ErreurTraitement, depuis_message
from debrief_meet.core.fichiers import (
    chemin_cr_mistral,
    chemin_locuteurs,
    date_heure_reunion,
    duree_reunion,
    est_importee,
    formater_duree,
    identite_reunion,
    pistes_audio_existantes,
    resoudre_chemin_reunion,
    titre_reunion,
    transcription_en_attente,
)
from debrief_meet.core.file_traitements import Ajout, Element, Etape, Fin, objectif
from debrief_meet.core.markdown_html import convertir
from debrief_meet.core.modes import MachineEtats, Mode
from debrief_meet.platform.interfaces import PressePapiers
from debrief_meet.ui import actions_reunion as A
from debrief_meet.ui import dialogues, textes_file
from debrief_meet.ui.bandeau_file import TON_JOB, TON_PAUSE, EtatBandeau, LigneFile
from debrief_meet.ui.capture_model import JOB_CR_MISTRAL, CaptureModel
from debrief_meet.ui.dates_fr import date_longue, titre_par_defaut
from debrief_meet.ui.gestionnaire_diarization import GestionnaireDiarization
from debrief_meet.ui.gestionnaire_file import GestionnaireFile
from debrief_meet.ui.generateur_cr_mistral import (
    TACHE_TRANSCRIPTION,
    GestionnaireCRMistral,
)
from debrief_meet.ui.import_audio import (
    VoileDepot,
    demander_import,
    fichiers_deposes,
    refuser_plusieurs_fichiers,
)
from debrief_meet.ui.liste_reunions import ListeReunions
from debrief_meet.ui.panneau_reunion import (
    ONGLET_CR,
    ONGLET_TRANSCRIPTION,
    DetailReunion,
    PanneauReunion,
)
from debrief_meet.ui.panneau_enregistrement import DetailEnregistrement, PanneauEnregistrement
from debrief_meet.ui.lot_selection import Candidat, Lot, composer
from debrief_meet.ui.menu_panneau import LigneMenu, construire_menu
from debrief_meet.ui.panneau_selection import ElementSelection, PanneauSelection
from debrief_meet.ui.etats_vides import PanneauPremiereReunion
from debrief_meet.ui.raccourci_lisible import icone_systeme, raccourci_reunion
from debrief_meet.ui.status_pill import HistoryState, badge_pour_etat
from debrief_meet.ui.theme import C

logger = logging.getLogger(__name__)

# Raccourci de la transcription distante, portable : Qt traduit le `Ctrl` portable en ⌘
# sur macOS, donc une seule séquence donne ⌘T sur Mac et Ctrl+T sur Windows/Linux —
# aucun code par plateforme. `NativeText` sert l'affichage (menu ⋯, infobulles).
_RACCOURCI_TRANSCRIRE = "Ctrl+T"


def _raccourci_transcrire_lisible() -> str:
    return QKeySequence(_RACCOURCI_TRANSCRIRE).toString(QKeySequence.SequenceFormat.NativeText)


def _raccourci_supprimer_lisible() -> str:
    """Suppr se lit « ⌫ » sur macOS (touche Effacement arrière) — la maquette l'écrit
    ainsi. Calculé à l'appel, JAMAIS à l'import : `QKeySequence(StandardKey)` lit les
    raccourcis du thème de plateforme, absent tant que `QApplication` n'existe pas —
    sous Linux l'import du module segfaultait (gate pytest de la CI, 2026-11-28)."""
    if sys.platform == "darwin":
        return "⌫"
    return QKeySequence(QKeySequence.StandardKey.Delete).toString(
        QKeySequence.SequenceFormat.NativeText)

# Étiquettes que la diarization pose elle-même (core/diarization.py) : tant qu'il en
# reste une, les locuteurs sont « détectés », pas encore nommés. « Moi » est un vrai nom.
_MOTIF_LOCUTEUR_GENERIQUE = re.compile(r"^(Présent|Distant|Locuteur)\s+\d+$")

_PAGE_VIDE, _PAGE_DETAIL, _PAGE_SELECTION, _PAGE_ENREGISTREMENT, _PAGE_PREMIERE = range(5)

# « Ouvrir la console Mistral ↗ » d'un 402 : la même console que l'assistant.
URL_CONSOLE_MISTRAL = "https://console.mistral.ai"

_TACHES_ETAPE = {
    Etape.CR: A.TACHE_CR,
    Etape.TRANSCRIPTION_MISTRAL: A.TACHE_TRANSCRIPTION_MISTRAL,
    Etape.TRANSCRIPTION_LOCALE: A.TACHE_TRANSCRIPTION_LOCALE,
    Etape.LOCUTEURS: A.TACHE_LOCUTEURS,
}

_LIBELLES_TACHE = {
    A.TACHE_CR: "CR Mistral",
    A.TACHE_TRANSCRIPTION_MISTRAL: "Transcription Mistral",
    A.TACHE_TRANSCRIPTION_LOCALE: "Transcription locale",
    A.TACHE_LOCUTEURS: "Identification des locuteurs",
}


def _liste_titres(titres: list[str], maximum: int = 4) -> str:
    """« A, B, C » — au-delà de `maximum`, « A, B, C et 2 autres »."""
    if len(titres) <= maximum:
        return ", ".join(titres)
    reste = len(titres) - (maximum - 1)
    return ", ".join(titres[:maximum - 1]) + f" et {reste} autres"


def _sans_entete(texte: str) -> str:
    """Corps d'une transcription sans le titre H1 ni les commentaires techniques
    (`<!-- duree_s: … -->`) : le titre est déjà dans l'en-tête du panneau."""
    lignes = [ligne for ligne in texte.splitlines()
              if not ligne.lstrip().startswith("<!--")]
    for i, ligne in enumerate(lignes):
        if ligne.startswith("# "):
            del lignes[i]
            break
    return "\n".join(lignes).strip("\n")


def _lire(chemin: Path) -> str | None:
    try:
        return chemin.read_text(encoding="utf-8")
    except OSError:
        return None


class ReunionView(QWidget):
    # « Vérifier le micro » (échec « aucun son », docs/54 §4.8) : la fenêtre ouvre ses
    # Préférences — la vue ne connaît pas la page voisine.
    preferences_demandees = Signal()
    # « Choisir un autre modèle » d'une file en pause : titre de la section à ouvrir.
    section_demandee = Signal(str)
    # Une réunion vient d'être ouverte (sélection d'une seule ligne) — l'icône de tray
    # retire alors sa pastille « à voir » / « en échec » (docs/54 §4.12).
    reunion_ouverte = Signal(object)  # Path du transcription.md
    # « Effacer la recherche » de l'état vide (docs/54 §4.10) : le champ vit dans la
    # barre du haut, la fenêtre le vide.
    recherche_effacee = Signal()
    # Vrai tant qu'il n'existe aucune réunion (état « après installation ») : la
    # fenêtre grise alors la recherche, qui n'aurait rien à chercher.
    aucune_reunion_change = Signal(bool)
    # Identités (préfixe horodaté) des réunions présentes après chaque rechargement :
    # l'arbitre de l'icône y oublie les pastilles des réunions disparues.
    reunions_listees = Signal(object)   # frozenset[str]

    def __init__(
        self,
        config: Config,
        machine: MachineEtats,
        presse_papiers: PressePapiers | None = None,
        gestionnaire: GestionnaireDiarization | None = None,
        store_bluemind: StoreCalendrier | None = None,
        gestionnaire_cr_mistral: GestionnaireCRMistral | None = None,
        synchro_bluemind: SynchroCalendrier | None = None,
        parent: QWidget | None = None,
        file: GestionnaireFile | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._machine = machine
        self._presse_papiers = presse_papiers
        self._gestionnaire = gestionnaire
        self._store_bluemind = store_bluemind
        self._gestionnaire_cr_mistral = gestionnaire_cr_mistral
        # Tout traitement passe par la file, partagée avec l'icône et la sortie. Sans file
        # fournie (tests, rendus), la vue a la sienne ; dans les deux cas elle est branchée
        # sur les gestionnaires AVANT la vue, qui lit `derniere_fin` dans ses handlers.
        self.file = file if file is not None else GestionnaireFile(
            config, gestionnaire, gestionnaire_cr_mistral, self)
        # Sert **uniquement** à rafraîchir la réplique avant la proposition d'association
        # du flux CR (docs/42 §4.1) : la détection reste locale, sur `_store_bluemind`.
        self._synchro_bluemind = synchro_bluemind
        self._proposition_en_cours = False
        self._import_en_cours = False
        self._en_rechargement = False
        self._premier_chargement = True
        self._chemin_actif: Path | None = None
        # Enregistrement en cours (docs/54 §4.5) : titre explicite de la réunion active
        # (lu une fois à `definir_reunion_active`, pas à chaque seconde du chrono) et
        # dernier chrono reçu.
        self._titre_actif: str | None = None
        self._secondes_enr = 0
        self._enregistrement = False

        self._modele = CaptureModel(self._dossier(), parent=self)
        self._construire_ui()
        self._cabler_gestionnaire()
        self._direct_cede = False
        self._cabler_gestionnaire_cr_mistral()
        self.file.change.connect(self.recharger)
        self.file.refusee.connect(self._sur_traitement_refuse)
        self._installer_surveillance()
        self.recharger()

    # ── Construction UI ────────────────────────────────────────────────────────

    def _construire_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._volet = ListeReunions(self._modele, self)
        self._volet.effacement_recherche_demande.connect(self.recherche_effacee)
        self._proxy = self._volet.proxy
        self._liste = self._volet.vue
        self._bandeau_file = self._volet.bandeau_file
        self._bandeau_file.action.connect(self.agir_sur_la_file)
        self._bandeau_file.retrait_demande.connect(self.file.retirer)
        self._bandeau_file.vidage_demande.connect(self.file.vider)
        # Sans BlueMind, toutes les réunions sont « non associées » : la puce ne
        # trierait rien.
        self._volet.filtres.definir_non_associees_visible(self._store_bluemind is not None)
        layout.addWidget(self._volet)

        self._pile_detail = QStackedWidget(self)
        self._vide = QLabel("Sélectionnez une réunion pour voir son compte-rendu "
                            "et sa transcription.", self)
        self._vide.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._vide.setWordWrap(True)
        self._vide.setStyleSheet(f"color: {C.INK600}; font-size: 14px; padding: 40px;")
        self._pile_detail.addWidget(self._vide)
        self._panneau = PanneauReunion(self)
        self._panneau.action_demandee.connect(self._sur_action)
        self._panneau.renommage_demande.connect(self._sur_renommage)
        self._panneau.association_demandee.connect(self._sur_association_demandee)
        self._panneau.ouverture_demandee.connect(self._ouvrir)
        self._pile_detail.addWidget(self._panneau)
        self._panneau_selection = PanneauSelection(self)
        # Actions en masse : réutilisent les handlers unitaires avec chemin=None
        # (→ `_cibles(None)` = sélection), confirmation portant le décompte.
        self._panneau_selection.supprimer.connect(lambda: self._tout_supprimer(None))
        self._panneau_selection.deselectionner.connect(self._liste.clearSelection)
        self._panneau_selection.generer.connect(lambda: self._generer_lot())
        self._panneau_selection.choisir_modele.connect(self._choisir_modele_lot)
        self._panneau_selection.transcrire.connect(self._transcrire_lot)
        self._panneau_selection.refaire_change.connect(self._rafraichir_lot)
        self._pile_detail.addWidget(self._panneau_selection)
        self._panneau_enr = PanneauEnregistrement(self)
        self._panneau_enr.arret_demande.connect(self._arreter_enregistrement)
        self._pile_detail.addWidget(self._panneau_enr)
        self._panneau_premiere = PanneauPremiereReunion(self)
        self._panneau_premiere.connecter_agenda.connect(self.ouvrir_assistant_bluemind)
        self._panneau_premiere.importer_demande.connect(self.importer_enregistrement)
        self._pile_detail.addWidget(self._panneau_premiere)
        self._aucune_reunion: bool | None = None
        layout.addWidget(self._pile_detail, 1)

        # Dépôt d'un fichier n'importe où sur la page (#26). L'aperçu accepte les dépôts
        # par défaut : il les prendrait à la page, d'où un voile qui clignote.
        self.setAcceptDrops(True)
        self._panneau.apercu.setAcceptDrops(False)
        self._voile_depot = VoileDepot(self)

        self._liste.selectionModel().selectionChanged.connect(self._sur_selection_change)
        self._proxy.layoutChanged.connect(self._sur_selection_change)
        self._proxy.rowsRemoved.connect(self._sur_selection_change)

        # Raccourcis en `WidgetShortcut` : ils n'existent que quand la liste a le focus,
        # pas depuis les Préférences (l'app n'a qu'une fenêtre, ces vues en sont des
        # pages — un contexte applicatif les capterait toutes).
        supprimer = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self._liste)
        supprimer.setContext(Qt.ShortcutContext.WidgetShortcut)
        supprimer.activated.connect(lambda: self._tout_supprimer(None))
        if sys.platform == "darwin":
            # Sur Mac, la touche « Supprimer » du clavier est ⌫ (Backspace) : c'est
            # celle qu'annonce le menu ⋯.
            effacer = QShortcut(QKeySequence(Qt.Key.Key_Backspace), self._liste)
            effacer.setContext(Qt.ShortcutContext.WidgetShortcut)
            effacer.activated.connect(lambda: self._tout_supprimer(None))
        transcrire = QShortcut(QKeySequence(_RACCOURCI_TRANSCRIRE), self._liste)
        transcrire.setContext(Qt.ShortcutContext.WidgetShortcut)
        transcrire.activated.connect(self._transcrire_mistral_selection)
        renommer = QShortcut(QKeySequence(Qt.Key.Key_F2), self._liste)
        renommer.setContext(Qt.ShortcutContext.WidgetShortcut)
        renommer.activated.connect(self._renommer_selection)

    # ── Machine à états (RecordingController, via la fenêtre) ───────────────────

    def definir_etat_enregistrement(self, mode_actif: Mode, secondes: int) -> None:
        """Chaque seconde pendant l'enregistrement (`RecordingController`) : ligne
        « En cours » en tête, **sélectionnée au démarrage** (docs/54 §4.5), chrono du
        panneau d'enregistrement."""
        actif = mode_actif is Mode.REUNION
        demarrage = actif and not self._enregistrement
        self._enregistrement = actif
        self._secondes_enr = secondes if actif else 0
        self._modele.definir_ligne_en_cours(actif, secondes,
                                            self._titre_ligne_en_cours() if actif else None)
        if actif:
            self._panneau_enr.definir_secondes(secondes)
            if demarrage:
                self._panneau_enr.reinitialiser_niveaux()
                self._selectionner_lignes([0])
        else:
            self._panneau_enr.reinitialiser_niveaux()

    def definir_source_niveaux(self, source) -> None:
        """Source des vu-mètres (`OrchestrateurReunion.niveaux`, câblée par `__main__`
        via la fenêtre) : lue par le panneau d'enregistrement, ~12 Hz, thread UI."""
        self._panneau_enr.definir_source_niveaux(source)

    def _en_cours_selectionnee(self) -> bool:
        """La ligne « En cours » fait-elle partie de la sélection ?"""
        for proxy_idx in self._liste.selectionModel().selectedRows():
            ligne = self._modele.info_ligne(self._proxy.mapToSource(proxy_idx).row())
            if ligne is not None and ligne.en_cours:
                return True
        return False

    def _titre_ligne_en_cours(self) -> str | None:
        """Titre de la réunion qui s'enregistre, le MÊME pour la ligne « En cours » et
        le panneau : le titre explicite (démarrage pré-associé), sinon « Réunion du
        <date> » dès que son dossier est connu — plus informatif que « Réunion en
        cours », que la ligne ne garde que dans l'instant où le dossier n'existe pas
        encore (None → libellé par défaut du modèle)."""
        if self._titre_actif:
            return self._titre_actif
        chemin = self._chemin_actif
        debut = date_heure_reunion(chemin) if chemin is not None else None
        return titre_par_defaut(debut) if debut is not None else None

    def _arreter_enregistrement(self) -> None:
        """« Arrêter » du bandeau chrono. Garde : ne bascule que pendant une réunion —
        un clic tardif (après un arrêt par le tray ou le raccourci) démarrerait sinon
        un nouvel enregistrement."""
        if self._machine.mode is Mode.REUNION:
            self._machine.toggle_reunion()
        if self._machine.mode is Mode.REUNION:
            self._panneau_enr.restaurer_bouton()

    def _detail_enregistrement(self) -> DetailEnregistrement:
        chemin = self._chemin_actif
        debut = date_heure_reunion(chemin) if chemin is not None else None
        if debut is None:
            debut = datetime.now() - timedelta(seconds=self._secondes_enr)
        titre = self._titre_ligne_en_cours() or "Réunion en cours"
        participants: tuple[str, ...] = ()
        associe = False
        if chemin is not None and bluemind_association.existe(chemin):
            asso = bluemind_association.lire(chemin)
            if asso is not None:
                associe = True
                participants = tuple(i.nom for i in asso.invites if i.coche and i.nom)
        return DetailEnregistrement(titre=titre, debut=debut, participants=participants,
                                    associe=associe, direct_cede=self._direct_cede,
                                    action_apres="" if self._direct_cede
                                    else self._action_apres_arret())

    @Slot()
    def sur_direct_cede(self) -> None:
        """L'enregistrement qui démarre laisse le moteur à la file (ticket #19)."""
        self._direct_cede = True
        self._rafraichir_panneau()

    def _action_apres_arret(self) -> str:
        """Libellé de l'action principale que le panneau rendra à l'arrêt — dérivé de
        `barre_actions` elle-même, jamais d'une règle parallèle (qui annonçait
        « Générer le CR » en mode distant alors que la réunion sort « Audio seul »).
        Sans transcription en direct (mode distant, ou local sans « Transcrire pendant
        l'enregistrement »), la réunion sort en « Audio seul » ; avec, « Transcrit »."""
        local = mode_transcription.avec_transcription_locale()
        live = local and bool(self._config.get("transcription_live"))
        prompts = self._prompts_exploitables()
        ctx = A.ContexteActions(
            etat=HistoryState.TRANSCRIT if live else HistoryState.AUDIO_SEUL,
            local=local,
            mistral=(None if self._gestionnaire_cr_mistral is None
                     else self._gestionnaire_cr_mistral.disponible()),
            prompts=tuple(prompts),
            audio=True,
            moteur_local=(local and self._gestionnaire is not None
                          and self._gestionnaire.disponible()),
            a_transcription=live,
        )
        principale = A.barre_actions(ctx).principale
        return principale.libelle if principale is not None else ""

    def definir_recherche(self, texte: str) -> None:
        """Recherche sur le titre (champ de la barre du haut, docs/54 §4.1)."""
        self._volet.definir_recherche(texte)

    # ── Chargement ───────────────────────────────────────────────────────────

    def _dossier(self) -> Path:
        return Path(self._config.get("dossier_reunions"))

    def recharger(self) -> None:
        """Unique point de rechargement de la vue : pousse d'abord au modèle le
        traitement a posteriori en cours (transcription / locuteurs / CR), pour que la
        ligne concernée montre l'icône de l'opération, recharge, restaure la sélection
        (un `modelReset` la vide) et rafraîchit le panneau. Tout passe ici — un
        `self._modele.recharger()` direct laisserait l'icône et le panneau se périmer."""
        selection = self._chemins_selectionnes()
        en_cours = self._en_cours_selectionnee()
        self._en_rechargement = True
        try:
            self._modele.definir_job_en_cours(*self._job_en_cours())
            self._modele.definir_file(
                {e.identite: rang for rang, e in enumerate(self.file.en_attente(), 1)},
                self.file.pause() is not None)
            self._modele.recharger()
            self._volet.filtres.definir_compteurs(self._modele.lignes())
            self._restaurer_selection(selection, en_cours)
        finally:
            self._en_rechargement = False
        self._bandeau_file.afficher(self._etat_bandeau())
        self._rafraichir_panneau()
        self.reunions_listees.emit(frozenset(
            identite_reunion(l.chemin) for l in self._modele.lignes() if not l.en_cours))

    def _restaurer_selection(self, chemins: list[Path], en_cours: bool = False) -> None:
        """Re-sélectionne les réunions d'avant le rechargement. Une réunion renommée
        entre-temps (association, titre — docs/43 §16) est retrouvée par son préfixe
        horodaté. Au premier chargement, la plus récente est sélectionnée : le panneau
        n'est jamais vide quand il y a de quoi montrer."""
        rows = []
        if en_cours and self._modele.info_ligne(0) is not None and self._modele.info_ligne(0).en_cours:
            rows.append(0)      # la ligne « En cours » reste sélectionnée (docs/54 §4.5)
        for chemin in chemins:
            row = self._modele.ligne_pour_chemin(chemin)
            if row is None and not chemin.exists():
                row = self._modele.ligne_pour_chemin(resoudre_chemin_reunion(chemin))
            if row is not None:
                rows.append(row)
        # Au premier chargement, et quand la toute première réunion apparaît (on
        # sortait de l'état vide, docs/54 §4.10) : la plus récente est sélectionnée.
        if not rows and (self._premier_chargement or self._aucune_reunion):
            premiere = next((r for r in range(self._modele.rowCount())
                             if self._modele.chemin_a_la_ligne(r) is not None), None)
            if premiere is not None:
                rows.append(premiere)
        self._premier_chargement = False
        # Une réunion qu'on regardait sort du filtre (« Sans CR » et son CR vient
        # d'arriver) : on revient à « Toutes » plutôt que de vider le panneau sous
        # les yeux de l'utilisateur — même règle que `selectionner_reunion`.
        if any(not self._proxy.mapFromSource(self._modele.index(r, 0)).isValid() for r in rows):
            self._volet.filtres.choisir("toutes")
        self._selectionner_lignes(rows)

    def _selectionner_lignes(self, rows: list[int]) -> None:
        modele_sel = self._liste.selectionModel()
        selection = QItemSelection()
        for row in rows:
            index = self._proxy.mapFromSource(self._modele.index(row, 0))
            if index.isValid():
                selection.select(index, index)
        modele_sel.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect
                          | QItemSelectionModel.SelectionFlag.Rows)
        if not selection.isEmpty():
            premier = selection.indexes()[0]
            modele_sel.setCurrentIndex(premier, QItemSelectionModel.SelectionFlag.NoUpdate)
            self._liste.scrollTo(premier)

    def _job_en_cours(self) -> tuple[Path | None, str | None]:
        """(réunion, type) du job a posteriori en cours. La file n'en lance qu'un à la
        fois ; Mistral est interrogé d'abord pour avoir un ordre stable."""
        if self._gestionnaire_cr_mistral is not None:
            chemin = self._gestionnaire_cr_mistral.job_en_cours()
            if chemin is not None:
                # Une transcription distante emprunte l'icône et l'état « transcription »
                # du moteur local — c'est la même opération vue de l'utilisateur.
                if self._gestionnaire_cr_mistral.tache_en_cours() == TACHE_TRANSCRIPTION:
                    return Path(chemin), "transcription"
                return Path(chemin), JOB_CR_MISTRAL
        if self._gestionnaire is not None:
            chemin = self._gestionnaire.job_en_cours()
            if chemin is not None:
                return Path(chemin), self._gestionnaire.type_job_en_cours()
        return None, None

    # ── Panneau de détail ──────────────────────────────────────────────────────

    def _sur_selection_change(self, *_args) -> None:
        if not self._en_rechargement:
            self._rafraichir_panneau()
            chemins = self._chemins_selectionnes()
            if len(chemins) == 1:
                self.reunion_ouverte.emit(chemins[0])

    def reunion_affichee(self) -> Path | None:
        """Réunion seule affichée dans le panneau de détail (None : aucune ou
        sélection multiple)."""
        chemins = self._chemins_selectionnes()
        return chemins[0] if len(chemins) == 1 else None

    def _rafraichir_panneau(self) -> None:
        aucune = self._volet.aucune_reunion()
        if aucune != self._aucune_reunion:
            self._aucune_reunion = aucune
            self.aucune_reunion_change.emit(aucune)
        if aucune:
            # État « après installation » (docs/54 §4.10) : les trois gestes, avec le
            # raccourci RÉEL, et l'encart BlueMind tant que l'agenda n'est pas branché.
            self._panneau_premiere.afficher(
                raccourci=raccourci_reunion(self._config), icone=icone_systeme(article=False),
                agenda_connecte=self._agenda_connecte())
            self._pile_detail.setCurrentIndex(_PAGE_PREMIERE)
            return
        chemins = self._chemins_selectionnes()
        if len(chemins) < 2:
            # Jamais mémorisé : chaque sélection repart sans rien refaire.
            self._panneau_selection.refaire.setChecked(False)
        if not chemins and self._en_cours_selectionnee():
            self._panneau_enr.afficher(self._detail_enregistrement())
            self._panneau_enr.definir_secondes(self._secondes_enr)
            self._pile_detail.setCurrentIndex(_PAGE_ENREGISTREMENT)
            return
        if not chemins:
            self._pile_detail.setCurrentIndex(_PAGE_VIDE)
            return
        if len(chemins) > 1:
            self._panneau_selection.afficher(
                [self._element_selection(c) for c in chemins])
            self._rafraichir_lot()
            self._pile_detail.setCurrentIndex(_PAGE_SELECTION)
            return
        ligne = self._ligne(chemins[0])
        if ligne is None:
            self._pile_detail.setCurrentIndex(_PAGE_VIDE)
            return
        precedent = self._panneau.detail()
        meme = precedent is not None and precedent.chemin == ligne.chemin
        cote_cr = ligne.cr_disponible or self._modele.etat_affiche(ligne) is HistoryState.CR_EN_COURS
        onglet = None if meme else (ONGLET_CR if cote_cr else ONGLET_TRANSCRIPTION)
        self._panneau.afficher(self._detail_pour(ligne), onglet)
        self._pile_detail.setCurrentIndex(_PAGE_DETAIL)

    def _ligne(self, chemin: Path):
        row = self._modele.ligne_pour_chemin(chemin)
        return self._modele.info_ligne(row) if row is not None else None

    def _element_selection(self, chemin: Path) -> ElementSelection:
        ligne = self._ligne(chemin)
        if ligne is None:
            return ElementSelection(chemin.parent.name, "—", "")
        return ElementSelection(ligne.titre_affiche, ligne.date_texte,
                                badge_pour_etat(self._modele.etat_affiche(ligne),
                                                ligne.rang_file).label,
                                ligne.duree_s)

    def _prompts_exploitables(self) -> list[tuple[str, str]]:
        return [((p or {}).get("titre") or "Sans titre", p["contenu"])
                for p in (self._config.get("prompts") or [])
                if (p or {}).get("contenu", "").strip()]

    def _etat_locuteurs(self, ligne) -> tuple[A.EtatLocuteurs, int]:
        job_chemin, job_type = self._job_en_cours()
        if job_type == "diarization" and job_chemin == ligne.chemin:
            return A.EtatLocuteurs.EN_COURS, 0
        if not ligne.locuteurs:
            return A.EtatLocuteurs.AUCUN, 0
        labels = [loc.label for loc in extraire_locuteurs(chemin_locuteurs(ligne.chemin))]
        if any(_MOTIF_LOCUTEUR_GENERIQUE.match(label) for label in labels):
            return A.EtatLocuteurs.DETECTES, len(labels)
        return A.EtatLocuteurs.NOMMES, len(labels)

    def _contexte_actions(self, ligne) -> A.ContexteActions:
        local = mode_transcription.avec_transcription_locale()
        mistral = (None if self._gestionnaire_cr_mistral is None
                   else self._gestionnaire_cr_mistral.disponible())
        prompts = self._prompts_exploitables()
        actif = self._config.get("prompt_actif") or 0
        locuteurs, nb = self._etat_locuteurs(ligne)
        etat = self._modele.etat_affiche(ligne)
        echec = self._modele.echec_de(ligne.chemin)
        if etat in (HistoryState.ECHEC, HistoryState.EN_ATTENTE, HistoryState.EN_PAUSE):
            etat = ligne.etat          # le reste de la barre suit l'état des fichiers
        return A.ContexteActions(
            etat=etat,
            echec=echec if isinstance(echec, A.EchecReunion) else None,
            local=local,
            mistral=mistral,
            prompts=tuple(prompts),
            prompt_actif=actif if 0 <= actif < len(prompts) else 0,
            audio=bool(ligne.audio),
            locuteurs=locuteurs,
            nb_locuteurs=nb,
            diarization_prete=(local and mode_transcription.avec_diarization()
                               and self._gestionnaire is not None
                               and self._gestionnaire.diarization_prete()),
            moteur_local=(local and self._gestionnaire is not None
                          and self._gestionnaire.disponible()),
            job_ici=self._job_en_cours()[0] == ligne.chemin,
            prochain_rang=self.file.prochain_rang(
                locale=ligne.en_attente and self._transcrit_sur_place()),
            attente=self._attente_de(ligne.chemin),
            a_transcription=not ligne.en_attente,
            importee=est_importee(ligne.chemin),
            raccourci_transcrire=_raccourci_transcrire_lisible(),
            raccourci_supprimer=_raccourci_supprimer_lisible(),
        )

    def _detail_pour(self, ligne) -> DetailReunion:
        chemin = ligne.chemin
        texte_cr = _lire(chemin_cr_mistral(chemin)) if ligne.cr_disponible else None
        texte_tr = fichier_tr = None
        if not ligne.en_attente:
            fichier_tr = chemin_locuteurs(chemin) if ligne.locuteurs else chemin
            brut = _lire(fichier_tr)
            texte_tr = _sans_entete(brut) if brut is not None else None
        participants: tuple[str, ...] = ()
        correspondances: int | None = None
        if ligne.associe:
            asso = bluemind_association.lire(chemin)
            if asso is not None:
                participants = tuple(i.nom for i in asso.invites if i.coche and i.nom)
        elif self._bluemind_configure():
            correspondances = len(self._evenements_correspondants_pour(chemin))
        actif = self._config.get("prompt_actif") or 0
        prompts = self._prompts_exploitables()
        return DetailReunion(
            chemin=chemin,
            titre=ligne.titre_affiche,
            date_longue=date_longue(ligne.debut),
            duree=ligne.duree_texte,
            etat=self._modele.etat_affiche(ligne),
            barre=A.barre_actions(self._contexte_actions(ligne)),
            local=mode_transcription.avec_transcription_locale(),
            texte_cr=texte_cr,
            texte_transcription=texte_tr,
            fichier_cr=chemin_cr_mistral(chemin) if texte_cr is not None else None,
            fichier_transcription=fichier_tr,
            correspondances=correspondances,
            associe=ligne.associe,
            participants=participants,
            prompts=tuple((t, c, i == actif) for i, (t, c) in enumerate(prompts)),
            regenerer=bool(self._gestionnaire_cr_mistral is not None
                           and self._gestionnaire_cr_mistral.disponible()),
            job_ici=self._job_en_cours()[0] == chemin,
            vide_attente=self._vide_attente(chemin),
            renommable=chemin != self._chemin_actif,
            importee=est_importee(chemin),
        )

    def _chemin_panneau(self) -> Path | None:
        detail = self._panneau.detail()
        chemins = self._chemins_selectionnes()
        if detail is None or chemins != [detail.chemin]:
            return None
        return detail.chemin

    def _sur_action(self, cle: str, argument: object) -> None:
        """Exécute l'action cliquée dans le panneau (clés de `actions_reunion`)."""
        chemin = self._chemin_panneau()
        if chemin is None:
            return
        toast = None
        if cle == A.TRANSCRIRE:
            self._transcrire(chemin)
        elif cle == A.TRANSCRIRE_MISTRAL:
            self._transcrire_mistral(chemin)
        elif cle == A.GENERER_CR:
            self._generer_cr_mistral(chemin, prompt=argument if isinstance(argument, str) else None)
        elif cle == A.ASSISTANT_MISTRAL:
            self._ouvrir_assistant_mistral()
        elif cle == A.COPIER_CR_RICHE:
            toast = "CR copié, mis en forme" if self._copier_cr_mis_en_forme(chemin) else None
        elif cle == A.COPIER_CR_TEXTE:
            toast = "CR copié en texte brut" if self._copier_cr_texte(chemin) else None
        elif cle == A.COPIER_CR_MARKDOWN:
            toast = "CR copié en Markdown" if self._copier_cr(chemin) else None
        elif cle == A.COPIER_TRANSCRIPTION:
            toast = "Transcription copiée" if self._copier(chemin) else None
        elif cle == A.COPIER_FICHIER:
            toast = "Fichier copié" if self._copier_fichier(chemin) else None
        elif cle == A.IDENTIFIER_LOCUTEURS:
            self._generer(chemin)
        elif cle == A.ASSISTANT_LOCUTEURS:
            self._ouvrir_assistant_locuteurs()
        elif cle == A.NOMMER_LOCUTEURS:
            self._nommer_locuteurs(chemin)
        elif cle == A.OUVRIR_DOSSIER:
            self._ouvrir(chemin.parent)
        elif cle == A.SUPPRIMER:
            self._tout_supprimer_un(chemin)
        elif cle == A.REESSAYER:
            self._reessayer(chemin)
        elif cle == A.RETIRER_DE_LA_FILE:
            self.file.retirer(chemin)
        elif cle == A.COPIER_DETAIL:
            toast = "Détail copié" if self._copier_detail(chemin) else None
        elif cle == A.OUVRIR_CONSOLE_MISTRAL:
            QDesktopServices.openUrl(QUrl(URL_CONSOLE_MISTRAL))
        elif cle == A.CORRIGER_CLE:
            self._corriger_cle(chemin)
        elif cle == A.VERIFIER_MICRO:
            self.preferences_demandees.emit()
        else:
            logger.warning("Action de panneau inconnue : %s", cle)
        if toast:
            self._panneau.afficher_toast(toast)

    def _ouvrir_assistant_mistral(self, etape: int = 0) -> bool:
        """« Générer le CR » sans clé Mistral : l'assistant plutôt qu'un bouton grisé
        (docs/54 §4.3). Au retour, la clé a pu être posée → le panneau se met à jour.
        Rend True si l'assistant s'est terminé sur une connexion réussie."""
        from debrief_meet.ui.assistant_mistral import AssistantMistral
        dlg = AssistantMistral(self._config, self, etape=etape)
        reussi = dlg.exec() == QDialog.DialogCode.Accepted
        self.recharger()
        return reussi

    # ── File de traitements (ticket #17) ───────────────────────────────────────

    def titre_dans_la_file(self, element: Element) -> str:
        """Titre d'une réunion de la file, même si un filtre ou la recherche la cache."""
        md = resoudre_chemin_reunion(element.md)
        ligne = self._ligne(md)
        if ligne is not None:
            return ligne.titre_affiche
        debut = date_heure_reunion(md)
        return titre_reunion(md) or (titre_par_defaut(debut) if debut else md.parent.name)

    def _etat_bandeau(self) -> EtatBandeau | None:
        attente, courant = self.file.en_attente(), self.file.en_cours()
        pause = self.file.pause()
        if not attente and courant is None:
            return None
        lignes = tuple(LigneFile(e.md, self.titre_dans_la_file(e), objectif(e)) for e in attente)
        if pause is not None:
            texte = textes_file.PAUSES[pause.erreur.categorie]
            boutons = ([texte.geste] if texte.geste else []) + [("Reprendre", textes_file.REPRENDRE)]
            return EtatBandeau(textes_file.titre_pause(pause.erreur.categorie),
                               textes_file.nombre_en_attente(len(attente)), lignes,
                               TON_JOB if texte.ambre else TON_PAUSE, True, tuple(boutons))
        sous_titre = textes_file.nombre_en_attente(len(attente))
        if courant is None:
            # Que des traitements locaux, retenus par une réunion transcrite en direct.
            return EtatBandeau(sous_titre, "Reprendra après la réunion", lignes)
        return EtatBandeau(textes_file.titre_en_cours(courant, self.titre_dans_la_file(courant)),
                           sous_titre, lignes)

    def _attente_de(self, chemin: Path) -> A.AttenteFile | None:
        rang = self.file.rang(chemin)
        if rang is None:
            return None
        pause = self.file.pause()
        return A.AttenteFile(rang, pause.erreur.categorie if pause and rang == 1 else None)

    def _vide_attente(self, chemin: Path) -> tuple[str, str] | None:
        element = self.file.element(chemin)
        if element is None or self._job_en_cours()[0] == chemin:
            return None
        rang = self.file.rang(chemin)
        if self.file.pause() is not None and rang == 1:
            return textes_file.texte_attente_en_pause(element)
        attente, courant = self.file.en_attente(), self.file.en_cours()
        precedente = attente[rang - 2] if rang > 1 else courant
        return textes_file.texte_attente(
            element, self.titre_dans_la_file(precedente) if precedente else None,
            apres_reunion=self.file.attend_la_reunion(element))

    def agir_sur_la_file(self, cle: str) -> None:
        if cle == textes_file.REPRENDRE:
            self.file.reprendre()
        elif cle == textes_file.CORRIGER_CLE:
            from debrief_meet.ui.assistant_mistral import ETAPE_CLE
            if self._ouvrir_assistant_mistral(etape=ETAPE_CLE):
                self.file.reprendre()
        elif cle == textes_file.CONSOLE_MISTRAL:
            QDesktopServices.openUrl(QUrl(URL_CONSOLE_MISTRAL))
        elif cle == textes_file.CHOISIR_MODELE:
            self.section_demandee.emit("Comptes-rendus")

    def _annoncer_ajout(self, chemin: Path, ajout: Ajout) -> None:
        """Rien à dire si le traitement est parti tout de suite : il se voit."""
        if ajout is Ajout.DEJA:
            self._panneau.afficher_toast("Déjà dans la file")
        elif self.file.rang(chemin) is not None:
            self._panneau.afficher_toast("Ajoutée à la file")

    # ── Échecs de traitement (docs/54 §4.8) ────────────────────────────────────

    def _fin_de(self, md: object) -> Fin | None:
        """Ce que la file sait de l'étape qui vient de finir sur cette réunion."""
        fin = self.file.derniere_fin()
        if fin is None or md is None or fin.identite != identite_reunion(Path(md)):
            return None
        return fin

    @Slot(object, object)
    def _sur_traitement_refuse(self, md: object, erreur: object) -> None:
        """Échec constaté par la file au moment de lancer (audio disparu, clé retirée)."""
        fin = self._fin_de(md)
        if fin is not None:
            self._modele.definir_echec(Path(md), self._echec_de_fin(fin, erreur))

    @staticmethod
    def _echec_de_fin(fin: Fin, erreur: ErreurTraitement) -> A.EchecReunion:
        return A.EchecReunion(_TACHES_ETAPE[fin.etape], erreur, fin.prompt,
                              puis_cr=Etape.CR in fin.non_faites)

    def _echec(self, chemin: Path) -> A.EchecReunion | None:
        echec = self._modele.echec_de(chemin)
        return echec if isinstance(echec, A.EchecReunion) else None

    def _memoriser_echec(self, md: object, tache: str, gestionnaire, message: str) -> None:
        """L'échec reste affiché dans le panneau tant qu'il n'est pas résolu — plus de
        dialogue bloquant. La cause classée vient du gestionnaire (posée avant
        l'émission), le signal n'ayant que le message."""
        if md is None:
            return
        erreur = getattr(gestionnaire, "derniere_erreur", lambda: None)()
        if not isinstance(erreur, ErreurTraitement) or erreur.message != message:
            erreur = depuis_message(message)
        fin = self._fin_de(md)
        self._modele.definir_echec(Path(md), self._echec_de_fin(fin, erreur) if fin is not None
                                   else A.EchecReunion(tache, erreur))

    def _reessayer(self, chemin: Path) -> None:
        echec = self._echec(chemin)
        if echec is None:
            return
        # Un CR resté derrière une transcription locale ratée repart avec elle.
        if echec.tache == A.TACHE_CR or (
                echec.puis_cr and echec.tache == A.TACHE_TRANSCRIPTION_LOCALE):
            self._generer_cr_mistral(chemin, prompt=echec.prompt)
        elif echec.tache == A.TACHE_TRANSCRIPTION_MISTRAL:
            self._transcrire_mistral(chemin)
            if echec.puis_cr and self._fait_partie_de_la_file(chemin):
                self.file.generer_cr([chemin], echec.prompt)
        elif echec.tache == A.TACHE_TRANSCRIPTION_LOCALE:
            self._transcrire(chemin)
        elif echec.tache == A.TACHE_LOCUTEURS:
            self._generer(chemin)

    def _fait_partie_de_la_file(self, chemin: Path) -> bool:
        return self.file.rang(chemin) is not None or self._job_en_cours()[0] == chemin

    def texte_detail_echec(self, chemin: Path) -> str | None:
        """Ce que « Copier le détail » met au presse-papiers, pour le support : version,
        traitement, réunion (identité horodatée, pas le titre) et le message complet,
        type d'exception compris (code HTTP, motif `detail_429`…)."""
        echec = self._echec(chemin)
        if echec is None:
            return None
        from debrief_meet import VERSION_COMPLETE
        return (f"debriefMeet {VERSION_COMPLETE} — "
                f"{_LIBELLES_TACHE.get(echec.tache, echec.tache)} — "
                f"réunion {identite_reunion(chemin)}\n{echec.erreur.detail or echec.erreur.message}")

    def _copier_detail(self, chemin: Path) -> bool:
        texte = self.texte_detail_echec(chemin)
        if texte is None:
            return False
        self._copier_texte(texte)
        return True

    def _corriger_cle(self, chemin: Path) -> None:
        """Clé refusée : l'assistant Mistral directement à l'étape « Coller la clé ».
        Une connexion réussie RÉSOUT l'échec (sa cause a disparu) : le panneau revient
        à l'action normale, que l'utilisateur relance quand il veut."""
        from debrief_meet.ui.assistant_mistral import ETAPE_CLE
        if self._ouvrir_assistant_mistral(etape=ETAPE_CLE):
            self._modele.definir_echec(chemin, None)
            self.recharger()
            pause = self.file.pause()
            if pause is not None and pause.erreur.categorie is Categorie.CLE:
                self.file.reprendre()

    def _sur_job_demarre(self, md: object) -> None:
        """Un nouveau lancement efface l'échec précédent de la réunion."""
        if md is not None:
            self._modele.definir_echec(Path(md), None)
        self.recharger()

    def _signaler_fin(self, md: object, quoi: str) -> None:
        """Succès d'un job : le panneau de la réunion montre déjà le résultat, aucun
        dialogue. Si l'utilisateur regarde une AUTRE réunion, un toast discret dit que
        celle-là est prête (la ligne a aussi changé de pastille)."""
        fin = self._fin_de(md)
        if md is None or (fin is not None and not fin.finale):
            return
        affiche = self._chemin_panneau()
        if affiche is not None and identite_reunion(affiche) == identite_reunion(Path(md)):
            return
        if affiche is None:
            return
        ligne = self._ligne(Path(md))
        titre = ligne.titre_affiche if ligne is not None else Path(md).parent.name
        self._panneau.afficher_toast(f"{quoi} : « {titre} »")

    def _ouvrir_assistant_locuteurs(self) -> None:
        from debrief_meet.ui.assistant_diarization import AssistantDiarization
        AssistantDiarization(self).exec()
        self.recharger()

    # ── Renommer en place (docs/54 §4.7) ──────────────────────────────────────

    def _renommer_selection(self) -> None:
        """F2 : n'a de sens que sur UNE réunion."""
        if self._chemin_panneau() is not None:
            self._panneau.commencer_renommage()

    def _sur_renommage(self, titre: str) -> None:
        chemin = self._chemin_panneau()
        if chemin is None:
            return
        if chemin == self._chemin_actif:
            # Handles audio ouverts (WinError 32, docs/43 §6.3) : jamais pendant SON
            # enregistrement. Elle est exclue du listing, ce cas ne devrait pas venir.
            dialogues.avertir(self, titre="Renommer",
                              description="Impossible de renommer une réunion pendant son "
                              "enregistrement.")
            return
        try:
            nouveau = self._modele.renommer(chemin, titre)
        except OSError as exc:
            logger.warning("Renommage impossible : %s", chemin, exc_info=True)
            dialogues.avertir(self, titre="Renommer",
                              description=f"La réunion n'a pas pu être renommée :\n{exc}")
            return
        if nouveau is None:
            return
        self.selectionner_reunion(nouveau)
        self._panneau.afficher_toast("Réunion renommée")

    # ── Interco BlueMind (docs/40 §6) ─────────────────────────────────────────

    def _sur_association_demandee(self) -> None:
        """« Associer à un événement BlueMind » sous le titre, ou clic sur les
        participants pour changer d'événement (docs/54 §4.6, porte 2). La feuille
        gère elle-même l'attente de la resynchro et le cas « aucun événement »."""
        chemin = self._chemin_panneau()
        if chemin is None or not self._bluemind_configure():
            return
        self._associer_bluemind(chemin)

    def _agenda_connecte(self) -> bool:
        """Compte BlueMind renseigné (serveur, email, clé) — lu en config, en direct :
        l'encart de l'état vide disparaît dès qu'un assistant l'a enregistré."""
        return all(self._config.get(cle) for cle in
                   ("bluemind_url", "bluemind_email", "bluemind_token"))

    def ouvrir_assistant_bluemind(self) -> bool:
        """« Connecter » de l'état vide (docs/54 §4.15). Une connexion enregistrée
        relance une synchronisation complète, puis la vue se recharge (l'encart s'en
        va, « Associer… » apparaît). Import tardif : les tests substituent la fonction."""
        from debrief_meet.ui import assistant_bluemind
        synchro = self._synchro_bluemind
        connecte = assistant_bluemind.ouvrir_assistant_bluemind(
            self._config, self,
            sur_connexion=synchro.reinitialiser if synchro is not None else None)
        self.recharger()
        return connecte

    def _bluemind_configure(self) -> bool:
        """L'interco est-elle utilisable ? La réplique est construite par `__main__`
        **même sans compte BlueMind** : c'est la configuration de la synchro (lue en
        direct, elle suit les Préférences) qui décide. Sans synchro fournie (tests,
        rendus), la seule présence de la réplique fait foi."""
        if self._store_bluemind is None:
            return False
        return self._synchro_bluemind is None or bool(self._synchro_bluemind.configuree())

    # ── BlueMind : correspondances et feuille d'association ─────────────────────

    def _evenements_correspondants_pour(self, chemin: Path) -> list[Evenement]:
        """Correspondances de la réplique locale pour cette réunion (§6.1) : pré-filtre SQL
        large autour du début, puis tolérance fine de `evenements_correspondants`. Liste
        vide si BlueMind n'est pas configuré ou si la date d'enregistrement est illisible."""
        if self._store_bluemind is None:
            return []
        debut = date_heure_reunion(chemin)
        if debut is None:
            return []
        marge = timedelta(hours=6)
        debut_ms = int((debut - marge).timestamp() * 1000)
        fin_ms = int((debut + marge).timestamp() * 1000)
        candidats = self._store_bluemind.evenements_dans_plage(debut_ms, fin_ms)
        return evenements_correspondants(candidats, debut, duree_reunion(chemin))

    def _ouvrir_feuille_association(self, chemin: Path, *, contexte_cr: bool):
        """Construit et exécute la feuille d'association ; rend le dialogue fermé.
        Import tardif : les tests substituent la classe dans son module."""
        from debrief_meet.ui.bluemind_association import DialogAssociationBluemind
        dlg = DialogAssociationBluemind(chemin, self._store_bluemind, self,
                                        synchro=self._synchro_bluemind, contexte_cr=contexte_cr)
        code = dlg.exec()
        return dlg, code

    def _associer_bluemind(self, chemin: Path) -> None:
        dlg, code = self._ouvrir_feuille_association(chemin, contexte_cr=False)
        if code == dlg.DialogCode.Accepted:
            # Le dossier a pu être renommé (titre appliqué, docs/43 §6.1) — recharger
            # avant de re-sélectionner, sinon la ligne visée n'existe pas encore.
            self.selectionner_reunion(dlg.chemin_md)
        else:
            self.recharger()            # la resynchro a pu changer les correspondances

    # ── Interco BlueMind — F2 (docs/40 §7) ──────────────────────────────────────

    def _nommer_locuteurs(self, chemin: Path) -> None:
        """Disponible même sans BlueMind configuré — le mapping reste utilisable en
        saisie libre seule (§7)."""
        loc = chemin_locuteurs(chemin)
        if not loc.exists():
            return
        from debrief_meet.ui.bluemind_mapping import DialogMappingLocuteurs
        email_moi = self._config.get("bluemind_email") or ""
        dlg = DialogMappingLocuteurs(chemin, loc, email_moi, self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self.recharger()

    # ── Sélection ──────────────────────────────────────────────────────────────

    def _chemins_selectionnes(self) -> list[Path]:
        """Réunions sélectionnées, dans l'ordre de la liste (la ligne « en cours »,
        non sélectionnable, n'y figure jamais)."""
        out: list[Path] = []
        for proxy_idx in sorted(self._liste.selectionModel().selectedRows(),
                                key=lambda i: i.row()):
            source = self._proxy.mapToSource(proxy_idx)
            chemin = self._modele.chemin_a_la_ligne(source.row())
            if chemin is not None:
                out.append(chemin)
        return out

    def _cibles(self, chemin: Path | None) -> list[Path]:
        selection = self._chemins_selectionnes()
        if chemin is None:
            return selection
        if chemin in selection and len(selection) > 1:
            return selection
        return [chemin]

    # ── Actions simples (mono-cible) ────────────────────────────────────────────

    def _copier(self, chemin: Path) -> bool:
        """Copie brute — jamais de préfixe prompt/lexique : le prompt actif et le
        lexique ne servent plus qu'au CR Mistral (décision du 2026-08-21)."""
        source = chemin
        loc = chemin_locuteurs(chemin)
        if loc.exists():
            source = loc
        if not source.exists():
            return False
        self._copier_texte(source.read_text(encoding="utf-8"))
        return True

    def _copier_texte(self, texte: str) -> None:
        if self._presse_papiers:
            self._presse_papiers.copier(texte)
        else:
            try:
                subprocess.run(["pbcopy"], input=texte.encode("utf-8"), check=True)
            except Exception:
                pass

    def _copier_fichier(self, chemin: Path) -> bool:
        """Pose `transcription.md` lui-même (jamais la version diarizée) dans le
        presse-papiers — collable dans le gestionnaire de fichiers ou un mail."""
        if self._presse_papiers and chemin.exists():
            self._presse_papiers.copier_fichier(chemin)
            return True
        return False

    def _copier_cr(self, chemin: Path) -> bool:
        """Copie le CR généré tel quel (Markdown) — pas de préfixe de prompt :
        contrairement à la transcription, le CR est déjà rédigé."""
        cr = chemin_cr_mistral(chemin)
        if not cr.exists():
            return False
        self._copier_texte(cr.read_text(encoding="utf-8"))
        return True

    def _copier_cr_texte(self, chemin: Path) -> bool:
        """Copie le CR en **texte brut** : sans marqueurs Markdown (`**`, `-`…), pour
        un champ qui n'interprète ni HTML ni Markdown. Passe par le même convertisseur
        que la copie mise en forme (docs/51), puis le texte du document rendu."""
        cr = chemin_cr_mistral(chemin)
        if not cr.exists():
            return False
        document = QTextDocument()
        document.setHtml(convertir(cr.read_text(encoding="utf-8")))
        self._copier_texte(document.toPlainText())
        return True

    def _copier_cr_mis_en_forme(self, chemin: Path) -> bool:
        """Copie le CR en HTML (+ repli markdown) : collé dans une note Pipedrive, un
        webmail ou un traitement de texte, il arrive **mis en forme**. Sans ce flavor
        HTML, `**gras**` reste littéral — l'éditeur ne met en forme que ce qu'il reçoit
        déjà en HTML, il n'interprète jamais le markdown d'un texte collé (docs/51)."""
        cr = chemin_cr_mistral(chemin)
        if not cr.exists():
            return False
        texte = cr.read_text(encoding="utf-8")
        if self._presse_papiers:
            self._presse_papiers.copier_riche(convertir(texte), texte)
        else:
            # Repli des vues sans adaptateur injecté. `pbcopy` ne portant pas de
            # flavor HTML, on dégrade en texte brut : l'utilisateur a cliqué
            # « copier », mieux vaut le markdown que rien du tout.
            try:
                subprocess.run(["pbcopy"], input=texte.encode("utf-8"), check=True)
            except Exception:
                pass
        return True

    def _ouvrir(self, chemin: Path) -> None:
        # `open` (macOS) n'existe pas sur Windows — trouvé en test interactif réel
        # sur la VM (2026-07-04) : crash FileNotFoundError [WinError 2] ailleurs
        # dans les Préférences pour ce même motif.
        if not chemin.exists():
            return
        if sys.platform == "win32":
            os.startfile(str(chemin))  # noqa: S606 — ouverture explicite demandée par l'utilisateur
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(chemin)])
        else:
            subprocess.Popen(["xdg-open", str(chemin)])

    def _reveler(self, chemin: Path) -> None:
        if not chemin.exists():
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(chemin)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(chemin)])
        else:
            subprocess.Popen(["xdg-open", str(chemin.parent)])

    # ── Diarization (déléguée au gestionnaire persistant) ───────────────────────

    def _generer(self, chemin: Path) -> None:
        if self._gestionnaire is None or not self._gestionnaire.diarization_prete():
            return
        if not pistes_audio_existantes(chemin):
            dialogues.avertir(
                self, titre="Diarization",
                description=f"Aucun audio retenu pour « {chemin.name} ».\n"
                "Activez la rétention audio dans les Préférences avant la réunion.",
                icone="waveform")
            return
        self._annoncer_ajout(chemin, self.file.identifier_locuteurs(chemin))

    def _transcrire(self, chemin: Path) -> None:
        if self._gestionnaire is None or not self._gestionnaire.disponible():
            return
        if not pistes_audio_existantes(chemin):
            dialogues.avertir(self, titre="Transcription",
                              description=f"Aucun audio retenu pour « {chemin.name} ».", icone="waveform")
            return
        self._annoncer_ajout(chemin, *self.file.transcrire([chemin]))

    def _cabler_gestionnaire(self) -> None:
        if self._gestionnaire is None:
            return
        self._gestionnaire.demarre.connect(self._sur_job_demarre)
        self._gestionnaire.termine.connect(self._sur_diar_termine)
        self._gestionnaire.echoue.connect(self._sur_diar_echoue)

    def _sur_diar_termine(self, md: object, _sortie: object = None) -> None:
        fin = self._fin_de(md)
        if md is not None:
            self._modele.definir_echec(Path(md), None)
        self.recharger()
        self._signaler_fin(md, "Locuteurs identifiés" if fin is not None
                           and fin.etape is Etape.LOCUTEURS else "Transcription terminée")

    def _sur_diar_echoue(self, md: object, message: str) -> None:
        self._memoriser_echec(md, A.TACHE_LOCUTEURS, self._gestionnaire, message)
        self.recharger()

    # ── CR Mistral (déléguée au gestionnaire persistant, docs/42) ───────────────

    def _proposer_association_avant_cr(self, chemin: Path) -> Path | None:
        """Propose l'association BlueMind **avant** l'envoi (docs/40 §6, docs/42 §4.1,
        docs/54 §4.6 porte 3) : le sidecar fournit au CR le sujet, la date et les
        participants, et les noms d'invités servent de `context_bias` à Voxtral — un CR
        n'étant pas régénéré, c'est le seul moment où l'utilisateur peut encore enrichir
        le contexte.

        La feuille force une resynchro (attente intégrée : la détection ne doit pas
        manquer un événement créé depuis la dernière synchro) puis propose l'événement
        qui chevauche, ou le message « aucun événement » avec « Générer sans associer ».

        Retourne le chemin sur lequel lancer le job (**celui d'après renommage** si le
        titre de l'événement a été appliqué), ou None si l'utilisateur renonce au CR.
        No-op transparent si BlueMind n'est pas configuré ou si la réunion est déjà
        associée."""
        if not self._bluemind_configure() or bluemind_association.existe(chemin):
            return chemin
        dlg, code = self._ouvrir_feuille_association(chemin, contexte_cr=True)
        if code != dlg.DialogCode.Accepted:
            self.recharger()
            return None                               # « Annuler » : ni association, ni CR
        if dlg.association_ignoree:
            self.recharger()
            return chemin                             # « Générer sans associer »
        # Le dossier a pu être renommé (titre appliqué, docs/43 §6.1) : le job doit porter
        # sur le nouveau chemin, sinon il travaillerait sur un dossier disparu.
        nouveau = dlg.chemin_md
        self.selectionner_reunion(nouveau)
        return nouveau if nouveau.exists() else chemin

    def _generer_cr_mistral(self, chemin: Path, prompt: str | None = None) -> None:
        """`prompt` : contenu ponctuel choisi via la flèche du bouton « Générer le CR »
        (None → prompt actif de la config, cf. pipeline)."""
        if self._gestionnaire_cr_mistral is None or not self._gestionnaire_cr_mistral.disponible():
            return
        if self._proposition_en_cours:
            # Dialogues + attente de sync laissent tourner l'event loop : sans ce garde-fou,
            # un second clic (bouton dédié ou menu ⋯) rentrerait une 2ᵉ fois dans le flux.
            return
        self._proposition_en_cours = True
        try:
            if chemin_cr_mistral(chemin).exists():
                # Le CR n'est jamais régénéré silencieusement (docs/42) — le remplacer est
                # un choix explicite (ex. relancer avec un autre prompt). Le dialogue
                # cite le modèle qui va rédiger (maquette `Dialogues`).
                confirme = dialogues.confirmer(
                    self, titre="Remplacer le compte-rendu ?",
                    description="Le CR actuel sera remplacé par une nouvelle version rédigée "
                    f"avec le modèle « {self._titre_prompt(prompt)} ».",
                    label_action="Remplacer", icone="notebook",
                    intention=dialogues.Intention.ACCENT)
                if not confirme:
                    return
            chemin_cible = self._proposer_association_avant_cr(chemin)
        finally:
            self._proposition_en_cours = False
        if chemin_cible is None:
            return
        chemin = chemin_cible
        if not self._consentement_mistral(chemin, cr=True):
            return
        self._annoncer_ajout(chemin, *self.file.generer_cr([chemin], prompt))

    def _titre_prompt(self, prompt: str | None) -> str:
        """Titre du prompt qui va rédiger : le ponctuel s'il est connu, sinon l'actif."""
        prompts = self._prompts_exploitables()
        if prompt is not None:
            for titre, contenu in prompts:
                if contenu == prompt:
                    return titre
        actif = self._config.get("prompt_actif") or 0
        if 0 <= actif < len(prompts):
            return prompts[actif][0]
        return "CR simple"

    def _consentement_mistral(self, chemin: Path, *, cr: bool) -> bool:
        """« Envoyer cette réunion à Mistral ? » — au **premier** envoi seulement
        (docs/42 §2, docs/54 §4.9), mémorisé dans `mistral_confidentialite_acceptee`
        (clé existante, partagée par le CR et la transcription : ce qui part va vers
        les mêmes serveurs). Le texte dit CE qui part : la transcription si le CR
        peut s'appuyer dessus, sinon l'audio, avec son nombre de pistes et sa durée."""
        note = "Cette question n’est posée qu’une fois."
        if not cr and est_importee(chemin) and transcription_en_attente(chemin):
            note += " Annuler garde la réunion en « Audio seul »."
        # En mode local, une réunion sans texte passe d'abord par Whisper : seul le texte part.
        if cr and not self.file.cr_envoie_l_audio(chemin):
            description = ("La transcription part vers l’API Mistral, hébergée en Europe, "
                           "pour la rédaction du compte-rendu. Rien n’est envoyé sans "
                           "votre accord.")
        else:
            pistes = pistes_audio_existantes(chemin)
            n = len(pistes)
            duree = formater_duree(duree_reunion(chemin))
            quoi = f"{n} piste{'s' if n > 1 else ''}" + (f", {duree}" if duree else "")
            but = "la transcription puis le compte-rendu" if cr else "la transcription"
            description = (f"L’audio ({quoi}) part vers l’API Mistral, hébergée en Europe, "
                           f"pour {but}. Rien n’est envoyé sans votre accord.")
        return self._demander_consentement(
            "Envoyer cette réunion à Mistral ?", description, note)

    def _demander_consentement(self, titre: str, description: str, note: str) -> bool:
        if self._config.get("mistral_confidentialite_acceptee"):
            return True
        if not dialogues.confirmer(
                self, titre=titre, description=description, label_action="Envoyer",
                icone="file-arrow-up", intention=dialogues.Intention.ACCENT, note=note):
            return False
        self._config.set("mistral_confidentialite_acceptee", True)
        self._config.sauvegarder()
        return True

    # ── Import d'un fichier audio (#26) ─────────────────────────────────────────

    def dragEnterEvent(self, event) -> None:  # noqa: N802 — override Qt
        if fichiers_deposes(event.mimeData()):
            event.acceptProposedAction()
            self._voile_depot.montrer()

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802 — override Qt
        self._voile_depot.hide()

    def dropEvent(self, event) -> None:  # noqa: N802 — override Qt
        self._voile_depot.hide()
        fichiers = fichiers_deposes(event.mimeData())
        if not fichiers:
            return
        event.acceptProposedAction()
        # Après le retour à la boucle d'événements : une feuille modale ouverte d'ici
        # laisserait l'explorateur de fichiers en attente de la fin du dépôt.
        QTimer.singleShot(0, self, lambda: self._sur_depot(fichiers))

    def _sur_depot(self, fichiers: list[Path]) -> None:
        if len(fichiers) > 1:
            refuser_plusieurs_fichiers(self, len(fichiers))
            return
        self.importer_enregistrement(fichiers[0])

    def importer_enregistrement(self, source: Path | None = None) -> None:
        """Importe un fichier comme réunion ; sans `source`, le demande d'abord.
        Possible pendant un enregistrement : rien de partagé, sauf du processeur."""
        if self._import_en_cours:
            return
        self._import_en_cours = True
        try:
            resultat = demander_import(
                self, self._dossier(), source=source if isinstance(source, Path) else None,
                local=self._transcrit_sur_place(), mistral_pret=self._mistral_pret,
                configurer_mistral=self._ouvrir_assistant_mistral,
                prochain_rang=self.file.prochain_rang(locale=self._transcrit_sur_place()))
        finally:
            self._import_en_cours = False
        if resultat is None:
            return
        # Une réunion importée peut être ancienne : sans cela, un filtre ou une
        # recherche la cacherait, et rien ne dirait où elle est passée.
        self._volet.filtres.choisir("toutes")
        self.definir_recherche("")
        self.recherche_effacee.emit()
        self.selectionner_reunion(resultat.chemin)
        self._panneau.afficher_toast("Réunion importée")
        if resultat.transcrire:
            self._transcrire_apres_import(resultat.chemin)

    def _transcrit_sur_place(self) -> bool:
        """Même choix que le bouton « Transcrire » (`actions_reunion._principale`)."""
        return (mode_transcription.avec_transcription_locale()
                and self._gestionnaire is not None and self._gestionnaire.disponible())

    def _mistral_pret(self) -> bool:
        return (self._gestionnaire_cr_mistral is not None
                and self._gestionnaire_cr_mistral.disponible())

    def _transcrire_apres_import(self, chemin: Path) -> None:
        """« Transcrire dès l'import » : en file comme les autres ; la feuille a annoncé
        le rang."""
        if self._transcrit_sur_place():
            self._transcrire(chemin)
        else:
            self._transcrire_mistral(chemin)

    # ── Sélection multiple (ticket #18) ─────────────────────────────────────────

    def _lot(self) -> Lot:
        mistral = self._mistral_pret()
        return composer(
            [self._candidat(c) for c in self._chemins_selectionnes()],
            refaire=self._panneau_selection.refaire.isChecked(), peut_rediger=mistral,
            peut_transcrire=mistral or self._transcrit_sur_place(),
            agenda=self._bluemind_configure())

    def _candidat(self, chemin: Path) -> Candidat:
        ligne = self._ligne(chemin)
        return Candidat(
            chemin, self._titre_de(chemin), ligne.duree_s if ligne else None,
            audio=bool(pistes_audio_existantes(chemin)),
            texte=not transcription_en_attente(chemin),
            cr=chemin_cr_mistral(chemin).exists(),
            occupee=self._fait_partie_de_la_file(chemin),
            associee=bluemind_association.existe(chemin))

    def _rafraichir_lot(self) -> None:
        self._panneau_selection.afficher_lot(
            self._lot(), choix_modele=len(self._prompts_exploitables()) > 1,
            actif=self._mistral_pret() or self._transcrit_sur_place())

    def _choisir_modele_lot(self) -> None:
        menu = self.menu_modeles_lot()
        fleche = self._panneau_selection.bouton_generer.fleche
        menu.exec(fleche.mapToGlobal(fleche.rect().bottomLeft()))

    def menu_modeles_lot(self):
        actif = self._config.get("prompt_actif") or 0
        return construire_menu([
            LigneMenu(titre, lambda c=contenu: self._generer_lot(c),
                      note="par défaut" if i == actif else "")
            for i, (titre, contenu) in enumerate(self._prompts_exploitables())], self)

    def _generer_lot(self, prompt: str | None = None) -> None:
        cibles = self._lot().cr
        remplaces = [c for c in cibles if c.cr]
        n, reste = len(remplaces), len(cibles) - len(remplaces)
        titres = " et ".join(f"« {c.titre} »" for c in remplaces) if n < 3 else (
            _liste_titres([f"« {c.titre} »" for c in remplaces]))
        description = (
            (f"Le CR de {titres} sera remplacé par une nouvelle version rédigée" if n == 1 else
             f"Les CR de {titres} seront remplacés par de nouvelles versions rédigées")
            + f" avec le modèle « {self._titre_prompt(prompt)} ».")
        if reste:
            description += (" L’autre réunion n’en a pas encore." if reste == 1 else
                            f" Les {reste} autres réunions n’en ont pas encore.")
        self._ajouter_lot(
            cibles, lambda mds: self.file.generer_cr(mds, prompt), cr=True,
            question=dict(titre=f"Remplacer {n} compte{'s' if n > 1 else ''}-"
                          f"rendu{'s' if n > 1 else ''} ?", description=description,
                          label_action="Remplacer et générer", icone="notebook") if n else None)

    def _transcrire_lot(self, mistral: bool | None = None) -> None:
        """`mistral` None : même moteur que le bouton « Transcrire » d'une réunion."""
        if mistral is None:
            mistral = not self._transcrit_sur_place()
        cibles = self._lot().transcription
        n = sum(c.texte for c in cibles)
        question = dict(
            titre="Remplacer 1 transcription ?" if n == 1 else f"Remplacer {n} transcriptions ?",
            description=("La transcription actuelle sera remplacée" if n == 1 else
                         "Les transcriptions actuelles seront remplacées")
            + ", et les noms des locuteurs devront être refaits. Les comptes-rendus existants "
            "ne sont pas modifiés.",
            label_action="Remplacer et transcrire", icone="file-text") if n else None
        self._ajouter_lot(cibles, lambda mds: self.file.transcrire(mds, mistral=mistral),
                          cr=False, question=question, envoi=mistral)

    def _ajouter_lot(self, cibles, ajouter, *, cr: bool, question: dict | None,
                     envoi: bool = True) -> None:
        """Au plus deux questions, groupées : ce qui est remplacé, ce qui part."""
        if not cibles or self._proposition_en_cours:
            return
        self._proposition_en_cours = True
        try:
            if question is not None and not dialogues.confirmer(
                    self, intention=dialogues.Intention.ACCENT, **question):
                return
            if envoi and not self._consentement_lot(cibles, cr=cr):
                return
        finally:
            self._proposition_en_cours = False
        ajouter([c.md for c in cibles])
        self._liste.clearSelection()
        self._bandeau_file.deplier(True)

    def _consentement_lot(self, cibles, *, cr: bool) -> bool:
        if len(cibles) == 1:
            return self._consentement_mistral(cibles[0].md, cr=cr)
        audios = [c for c in cibles if not cr or self.file.cr_envoie_l_audio(c.md)]
        n, m = len(audios), len(cibles) - len(audios)
        duree = formater_duree(sum(c.duree_s or 0 for c in audios))
        audio = f"L’audio de {n} réunion{'s' if n > 1 else ''} ({duree})"
        if not n:
            quoi = f"La transcription des {m} réunions part"
        elif not m:
            quoi = f"{audio} part"
        else:
            quoi = (f"{audio} et la transcription "
                    + ("de l’autre" if m == 1 else f"des {m} autres") + " partent")
        but = "rédiger les comptes-rendus" if cr else "les transcrire"
        return self._demander_consentement(
            f"Envoyer {len(cibles)} réunions à Mistral ?",
            f"{quoi} vers l’API Mistral, hébergée en Europe, pour {but}. Rien n’est envoyé "
            "sans votre accord.", "Cette question n’est posée qu’une fois.")

    # ── Transcription distante seule (Voxtral, sans CR) ─────────────────────────

    def _transcrire_mistral_selection(self) -> None:
        """Cible du raccourci : la réunion sélectionnée, ou toutes celles de la sélection
        qui ont besoin d'être transcrites. Toujours par Mistral, comme pour une seule."""
        cibles = self._chemins_selectionnes()
        if not cibles:
            dialogues.avertir(
                self, titre="Transcription Mistral",
                description="Sélectionnez la réunion à transcrire.", icone="file-text")
            return
        if len(cibles) > 1:
            if not self._mistral_pret():
                self._ouvrir_assistant_mistral()
            elif not self._lot().transcription:
                dialogues.avertir(
                    self, titre="Transcription Mistral",
                    description="Aucune de ces réunions n’est à transcrire. Cochez « Refaire "
                    "aussi ce qui existe déjà » pour les retranscrire.", icone="file-text")
            else:
                self._transcrire_lot(mistral=True)
            return
        self._transcrire_mistral(cibles[0])

    def _transcrire_mistral(self, chemin: Path) -> None:
        """Transcription Voxtral de la réunion, sans rédaction de CR.

        L'association BlueMind n'est **pas** proposée ici (contrairement au flux CR,
        docs/42 §4.1) : le raccourci doit rester un geste court, et une association
        déjà faite continue d'alimenter le `context_bias` du pipeline."""
        if self._gestionnaire_cr_mistral is None:
            return
        if not self._gestionnaire_cr_mistral.disponible():
            # Sans clé, ⌘T mène à l'assistant comme l'entrée « Retranscrire » du menu
            # (docs/54 §4.3) — il ne faisait rien, sans un mot.
            self._ouvrir_assistant_mistral()
            return
        if not pistes_audio_existantes(chemin):
            dialogues.avertir(
                self, titre="Transcription Mistral",
                description=f"Aucun audio retenu pour « {chemin.name} ».\n"
                "Activez la rétention audio dans les Préférences avant la réunion.",
                icone="waveform")
            return
        if self._proposition_en_cours:
            # Même garde-fou que le flux CR : les dialogues laissent tourner l'event
            # loop, donc un second raccourci rentrerait une 2ᵉ fois dans le flux.
            return
        self._proposition_en_cours = True
        try:
            if not transcription_en_attente(chemin):
                if chemin_locuteurs(chemin).exists():
                    # Dit ici parce que le pipeline le fait vraiment : garder un
                    # débrief locuteurs périmé ferait rédiger le prochain CR sur le
                    # texte remplacé, sans que rien ne le signale.
                    description = ("La transcription actuelle sera remplacée, et les noms "
                                   "des locuteurs devront être refaits. Le compte-rendu "
                                   "existant n’est pas modifié.")
                else:
                    description = ("La transcription actuelle sera remplacée. Le "
                                   "compte-rendu existant n’est pas modifié.")
                if not dialogues.confirmer(
                        self, titre="Remplacer la transcription ?",
                        description=description, label_action="Retranscrire",
                        icone="file-text", intention=dialogues.Intention.ACCENT):
                    return
            if not self._consentement_mistral(chemin, cr=False):
                return
        finally:
            self._proposition_en_cours = False
        self._annoncer_ajout(chemin, *self.file.transcrire([chemin], mistral=True))

    def _cabler_gestionnaire_cr_mistral(self) -> None:
        if self._gestionnaire_cr_mistral is None:
            return
        self._gestionnaire_cr_mistral.demarre.connect(self._sur_job_demarre)
        self._gestionnaire_cr_mistral.termine.connect(self._sur_cr_mistral_termine)
        self._gestionnaire_cr_mistral.echoue.connect(self._sur_cr_mistral_echoue)
        self._gestionnaire_cr_mistral.transcription_terminee.connect(
            self._sur_transcription_mistral_termine)
        self._gestionnaire_cr_mistral.transcription_echouee.connect(
            self._sur_transcription_mistral_echoue)

    # Fins de job : plus de dialogue « Ouvrir » ni d'`avertir()` bloquant (docs/54
    # §4.8-4.9). Le succès se voit dans le panneau et la pastille ; l'échec reste en
    # bandeau dans le panneau, et la ligne passe à « Échec », jusqu'à résolution.

    def _sur_transcription_mistral_termine(self, md: object, _sortie: Path) -> None:
        if md is not None:
            self._modele.definir_echec(Path(md), None)
        self.recharger()
        self._signaler_fin(md, "Transcription terminée")

    def _sur_transcription_mistral_echoue(self, md: object, message: str) -> None:
        self._memoriser_echec(md, A.TACHE_TRANSCRIPTION_MISTRAL,
                              self._gestionnaire_cr_mistral, message)
        self.recharger()


    def _sur_cr_mistral_termine(self, md: object, _sortie: Path) -> None:
        if md is not None:
            self._modele.definir_echec(Path(md), None)
        self.recharger()
        self._signaler_fin(md, "CR prêt")

    def _sur_cr_mistral_echoue(self, md: object, message: str) -> None:
        self._memoriser_echec(md, A.TACHE_CR, self._gestionnaire_cr_mistral, message)
        self.recharger()

    # ── Suppressions ────────────────────────────────────────────────────────────

    def _tout_supprimer_un(self, chemin: Path) -> None:
        self._tout_supprimer(chemin)

    def _tout_supprimer(self, chemin: Path | None) -> None:
        cibles = self._cibles(chemin)
        if not cibles:
            return
        n = len(cibles)
        titres = [self._titre_de(c) for c in cibles]
        if n == 1:
            titre = f"Supprimer « {titres[0]} » ?"
            description = ("La transcription, le compte-rendu et l’audio seront supprimés "
                           "définitivement.")
            action = "Supprimer"
        else:
            titre = f"Supprimer {n} réunions ?"
            description = (f"{_liste_titres(titres)} — transcriptions, comptes-rendus et "
                           "audio compris. C’est définitif.")
            action = f"Supprimer les {n}"
        confirme = dialogues.confirmer(
            self, titre=titre, description=description, label_action=action, icone="trash")
        if not confirme:
            return
        for c in cibles:
            self._supprimer_un(c)
        self.recharger()

    def _titre_de(self, chemin: Path) -> str:
        ligne = self._ligne(chemin)
        return ligne.titre_affiche if ligne is not None else chemin.parent.name

    def _supprimer_un(self, chemin: Path) -> None:
        """Supprime le dossier entier de la réunion (docs/43 §8) — plus aucun
        artefact dérivé ne peut rester orphelin."""
        dossier = chemin.parent
        try:
            racine = self._dossier().resolve()
            cible = dossier.resolve()
        except OSError:
            logger.warning("Suppression impossible (résolution du chemin) : %s", dossier)
            return
        if cible != racine and racine not in cible.parents:
            # Garde-fou : ne jamais rmtree en dehors du dossier des réunions
            # (protège contre un chemin corrompu).
            logger.warning("Suppression refusée : %s n'est pas sous %s", cible, racine)
            return
        try:
            shutil.rmtree(dossier)
        except OSError:
            logger.warning("Suppression du dossier réunion impossible : %s", dossier, exc_info=True)
            return
        self.file.retirer(chemin)

    # ── Rafraîchissement live ────────────────────────────────────────────────────

    def _installer_surveillance(self) -> None:
        self._watcher = QFileSystemWatcher(self)
        self._chemin_actif: Path | None = None
        dossier = str(self._dossier())
        if Path(dossier).exists():
            self._watcher.addPath(dossier)
        self._watcher.directoryChanged.connect(self._sur_dossier_change)
        # Le dossier racine ne réagit qu'aux entrées ajoutées/retirées (une réunion
        # apparaît/disparaît) — les modifications d'un fichier DANS un sous-dossier
        # (tranches ajoutées en direct) ne remontent pas. `fileChanged` couvre ce cas
        # pour le `transcription.md` de la réunion active, ajouté par
        # `definir_reunion_active` (docs/43 §9).
        self._watcher.fileChanged.connect(self._sur_dossier_change)
        self._timer_refresh = QTimer(self)
        self._timer_refresh.setSingleShot(True)
        self._timer_refresh.setInterval(200)
        self._timer_refresh.timeout.connect(self.recharger)
        self._machine.mode_change.connect(self._sur_mode_change_surveillance)

    def _sur_dossier_change(self, _chemin: str) -> None:
        self._timer_refresh.start()

    def _sur_mode_change_surveillance(self, mode: Mode) -> None:
        if mode is Mode.IDLE:
            self._direct_cede = False
            # Fin d'enregistrement : la réunion redevient une ligne normale du listing.
            # Si l'utilisateur regardait le panneau d'enregistrement, il voit la réunion
            # qui vient de finir (« Générer le CR », docs/54 §4.5) — sinon on ne touche
            # pas à ce qu'il a sélectionné entre-temps.
            suivre = self._en_cours_selectionnee() and not self._chemins_selectionnes()
            terminee = self._chemin_actif
            self.definir_reunion_active(None)
            if suivre and terminee is not None:
                self.selectionner_reunion(resoudre_chemin_reunion(terminee))

    def definir_reunion_active(self, chemin: Path | None) -> None:
        """Réunion tout juste démarrée (`OrchestrateurReunion.reunion_demarree`,
        docs/43 §9) — deux effets :

        1. surveiller son sous-dossier et son `transcription.md`, pour que les tranches
           ajoutées en direct rafraîchissent l'Historique ;
        2. l'**exclure du listing** : son `transcription.md` est créé dès le démarrage,
           donc sans exclusion elle s'afficherait à la fois comme ligne normale et comme
           ligne « en cours » (doublon).

        `chemin=None` remet l'état au repos (fin d'enregistrement)."""
        self._retirer_surveillance_active()
        chemin = Path(str(chemin)) if chemin is not None else None
        self._chemin_actif = chemin
        self._modele.definir_chemin_actif(chemin)
        # Titre explicite (démarrage pré-associé : dossier né titré, docs/43 §5.2) —
        # porté par la ligne « En cours » et le panneau d'enregistrement.
        self._titre_actif = titre_reunion(chemin) if chemin is not None else None
        if chemin is not None and self._enregistrement:
            self._modele.definir_ligne_en_cours(True, self._secondes_enr,
                                                self._titre_ligne_en_cours())
        if chemin is not None:
            dossier = str(chemin.parent)
            if Path(dossier).exists() and dossier not in self._watcher.directories():
                self._watcher.addPath(dossier)
            if chemin.exists() and str(chemin) not in self._watcher.files():
                self._watcher.addPath(str(chemin))
        self.recharger()

    def _retirer_surveillance_active(self) -> None:
        if self._chemin_actif is None:
            return
        dossier, fichier = str(self._chemin_actif.parent), str(self._chemin_actif)
        if dossier in self._watcher.directories():
            self._watcher.removePath(dossier)
        if fichier in self._watcher.files():
            self._watcher.removePath(fichier)
        self._chemin_actif = None

    # ── Sélection programmatique (clic sur notification, association, renommage) ──

    def selectionner_reunion(self, chemin_md: Path | None) -> None:
        """Sélectionne la réunion du `.md` donné (et elle seule)."""
        self.recharger()
        if chemin_md is None:
            return
        row = self._modele.ligne_pour_chemin(Path(chemin_md))
        if row is None:
            return
        if not self._proxy.mapFromSource(self._modele.index(row, 0)).isValid():
            # Masquée par le filtre courant : on revient à « Toutes » pour la montrer.
            self._volet.filtres.choisir("toutes")
        self._selectionner_lignes([row])
