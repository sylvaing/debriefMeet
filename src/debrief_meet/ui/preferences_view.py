"""Vue Préférences — 5 sections, nav verticale, enregistrement automatique (docs/54
§4.11, maquette `Preferences.dc.html`).

Chaque champ persiste immédiatement (pas de bouton Appliquer) ; la barre du haut de
la fenêtre le dit (« Enregistré automatiquement »). Une section = un module de
`ui/preferences/`, branché ici comme **mixin** : les widgets restent des attributs de
la vue (`vue._check_notifs`…), ce qui garde les tests d'effet lisibles.

Correspondance avec les 10 sections d'avant : Général + Dossiers + Raccourcis →
Général ; Transcription + IA en ligne + Audio → Transcription ; Prompts + Lexique →
Comptes-rendus ; BlueMind → BlueMind ; Journalisation → Diagnostic. Les sections ne
dépendent pas du mode de transcription (docs/45) : seul le CONTENU de Transcription
varie (bloc « Sur cet ordinateur »), pour que le mode local reste découvrable.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, QThread, QTimer, Qt, Slot
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QProgressDialog,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core.config import Config
from debrief_meet.core.verificateur_maj import VerificateurMaj
from debrief_meet.platform.interfaces import DemarrageAuto, MoteurTranscription
from debrief_meet.ui.chargeur_modele import ChargeurModele
from debrief_meet.ui.preferences.bluemind import SectionBlueMind
from debrief_meet.ui.preferences.commun import DelegueNavPreferences
from debrief_meet.ui.preferences.comptes_rendus import SectionComptesRendus
from debrief_meet.ui.preferences.diagnostic import SectionDiagnostic
from debrief_meet.ui.preferences.general import SectionGeneral
from debrief_meet.ui.preferences.transcription import SectionTranscription
from debrief_meet.ui.testeur_connexion_bluemind import TesteurConnexionBlueMind
from debrief_meet.ui.theme import C, M

# `dialogues` reste importé ici : les tests le neutralisent via ce module
# (`pv_module.dialogues`), c'est le même objet module que celui des sections.
from debrief_meet.ui import dialogues  # noqa: F401

_DELAI_AUTOSAVE_MS = 400  # débounce des champs texte (titre/contenu prompt, lexique)

# Largeur maximale du contenu d'une section (maquette : `max-width: 760px`, marges
# 28 × 40 px) — au-delà, les lignes « libellé + champ » deviennent illisibles.
_LARGEUR_CONTENU = 760


class GardeMolette(QObject):
    """Filtre d'événements : une molette sur un champ NON focalisé est ignorée par le
    champ et remonte au parent (la zone de défilement de la page) — `ignore()` +
    `True` laisse `QApplication::notify` la propager."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 — override Qt
        if event.type() == QEvent.Type.Wheel and not obj.hasFocus():
            event.ignore()
            return True
        return False


class PreferencesView(SectionGeneral, SectionTranscription, SectionComptesRendus,
                      SectionBlueMind, SectionDiagnostic, QWidget):
    def __init__(
        self,
        config: Config,
        demarrage_auto: DemarrageAuto | None = None,
        moteur: MoteurTranscription | None = None,
        reappliquer_raccourcis: Callable[[], list[str]] | None = None,
        bluemind_reinitialiser_sync: Callable[[], None] | None = None,
        bluemind_declencher_sync: Callable[[], None] | None = None,
        parent: QWidget | None = None,
        verificateur_maj: VerificateurMaj | None = None,
        garde_sortie: Callable[[], bool] | None = None,
    ) -> None:
        QWidget.__init__(self, parent)
        self._config = config
        # « Redémarrer maintenant » quitte l'app : pendant un enregistrement, la même
        # question que « Quitter » du tray (`ui/sortie.py`). None = au repos (tests).
        self._garde_sortie = garde_sortie
        self._verificateur_maj = verificateur_maj
        self._demarrage_auto = demarrage_auto
        self._moteur = moteur
        self._reappliquer_raccourcis = reappliquer_raccourcis
        self._bluemind_reinitialiser_sync = bluemind_reinitialiser_sync
        self._bluemind_declencher_sync = bluemind_declencher_sync
        self._chargeur: ChargeurModele | None = None
        self._thread_modele: QThread | None = None
        self._dlg_modele: QProgressDialog | None = None
        self._thread_test_bm: QThread | None = None
        self._testeur_bm: TesteurConnexionBlueMind | None = None

        self._timer_autosave = QTimer(self)
        self._timer_autosave.setSingleShot(True)
        self._timer_autosave.setInterval(_DELAI_AUTOSAVE_MS)
        self._timer_autosave.timeout.connect(self._config.sauvegarder)
        # Une écriture différée (prompts, lexique : 400 ms après la dernière frappe)
        # encore en attente au Quitter serait perdue — le timer meurt avec l'app.
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.ecrire_en_attente)

        self._garde_molette = GardeMolette(self)
        self._construire_ui()

    # ── Slots des signaux émis depuis un autre thread ─────────────────────────
    # PySide ne recense comme slots QUE les méthodes du dictionnaire de la classe
    # QObject elle-même, jamais celles d'un mixin Python : connecté à une méthode de
    # mixin, un signal émis par un worker l'appelait DANS le thread du worker (vu :
    # fermeture d'un QProgressDialog hors du thread GUI → interblocage). Les
    # ré-exposer ici rétablit l'aiguillage automatique vers le thread de la vue.
    @Slot()
    def _sur_modele_charge(self) -> None:
        SectionTranscription._sur_modele_charge(self)

    @Slot(str)
    def _sur_modele_echec(self, message: str) -> None:
        SectionTranscription._sur_modele_echec(self, message)

    @Slot(str, str)
    def _sur_test_bluemind_reussi(self, nom_affiche: str, email: str) -> None:
        SectionBlueMind._sur_test_bluemind_reussi(self, nom_affiche, email)

    @Slot(str)
    def _sur_test_bluemind_echec(self, message: str) -> None:
        SectionBlueMind._sur_test_bluemind_echec(self, message)

    @Slot(object)
    def _sur_maj_verifiee(self, version: object) -> None:
        SectionGeneral._sur_maj_verifiee(self, version)

    @Slot(str)
    def _sur_maj_echec(self, message: str) -> None:
        SectionGeneral._sur_maj_echec(self, message)

    # ── Sauvegarde ───────────────────────────────────────────────────────────

    def _definir(self, cle: str, valeur) -> None:
        """Persiste immédiatement une valeur (autosave)."""
        self._config.set(cle, valeur)
        self._config.sauvegarder()

    @Slot()
    def ecrire_en_attente(self) -> None:
        """Écrit tout de suite une sauvegarde différée encore en attente."""
        if self._timer_autosave.isActive():
            self._timer_autosave.stop()
            self._config.sauvegarder()

    def _definir_differe(self, cle: str, valeur) -> None:
        """Comme `_definir`, mais débounce l'écriture disque (champs texte tapés au clavier)."""
        self._config.set(cle, valeur)
        self._timer_autosave.start()

    # ── Construction UI ────────────────────────────────────────────────────────

    def _sections(self) -> list[tuple[str, str, Callable[[], QWidget]]]:
        """(titre, sous-titre, constructeur) — source unique de la nav et de la pile.
        Libellés de la maquette, ordre du plus courant au plus technique."""
        return [
            ("Général", "démarrage, dossier, mises à jour", self._section_general),
            ("Transcription", "Mistral, micro", self._section_transcription),
            ("Comptes-rendus", "modèles, lexique", self._section_comptes_rendus),
            ("BlueMind", "agenda, rappels", self._section_bluemind),
            ("Diagnostic", "support, journaux", self._section_diagnostic),
        ]

    def _construire_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._nav = QListWidget(self)
        self._nav.setObjectName("prefNav")
        self._nav.setAccessibleName("Sections")
        self._nav.setFixedWidth(M.PREF_NAV_W)
        self._nav.setItemDelegate(DelegueNavPreferences(self._nav))
        self._nav.setMouseTracking(True)
        self._nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._pages = QStackedWidget(self)

        # Nav et pile remplies dans la MÊME boucle : l'index de nav est égal à l'index de
        # page par construction, il n'y a pas deux tuples parallèles à synchroniser.
        for titre, sous_titre, construire in self._sections():
            item = QListWidgetItem(titre)
            item.setData(DelegueNavPreferences.ROLE_SOUS_TITRE, sous_titre)
            item.setToolTip(sous_titre)
            self._nav.addItem(item)
            self._pages.addWidget(self._enrober_scroll(construire()))

        # Connecté APRÈS le remplissage : `currentRowChanged` sur une pile encore vide
        # indexerait dans le vide.
        self._nav.currentRowChanged.connect(self._on_section_change)
        layout.addWidget(self._nav)
        layout.addWidget(self._pages, 1)
        self._nav.setCurrentRow(0)

    def _page_section(self) -> tuple[QWidget, QVBoxLayout]:
        """Contenu d'une section : colonne de groupes espacés de 28 px (maquette)."""
        page = QWidget()
        page.setObjectName("prefPage")
        page.setMaximumWidth(_LARGEUR_CONTENU)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(40, 28, 40, 28)
        lay.setSpacing(28)
        return page, lay

    def _enrober_scroll(self, contenu: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Le contenu est borné à 760 px et calé à gauche : on l'enveloppe pour que la
        # zone de défilement, elle, occupe toute la largeur.
        hote = QWidget()
        hote.setObjectName("prefHote")
        lay = QHBoxLayout(hote)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(contenu, 1)
        lay.addStretch(0)
        scroll.setWidget(hote)
        # La molette fait défiler la PAGE, jamais une liste déroulante survolée en
        # passant : sans ça, la langue, la durée max, le délai de rappel — et surtout
        # le modèle Whisper en local (téléchargement de ~3 Go) — changeaient pendant le
        # défilement. Un champ ne prend la molette qu'une fois focalisé (clic, Tab).
        for champ in contenu.findChildren(QComboBox) + contenu.findChildren(QAbstractSpinBox):
            champ.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            champ.installEventFilter(self._garde_molette)
        # Fond blanc posé sur le VIEWPORT seul (piège Fusion/Linux de docs/50 : sur le
        # QScrollArea la feuille de style bascule aussi la barre de défilement, et une
        # palette est écrasée par le `QWidget {…}` global du thème).
        # Sélecteur obligatoire : une règle nue s'appliquerait aussi à TOUS les
        # descendants (le bouton plein « Exporter le diagnostic » devenait blanc).
        scroll.viewport().setObjectName("prefViewport")
        scroll.viewport().setStyleSheet(f"QWidget#prefViewport {{ background: {C.SURFACE}; }}")
        hote.setStyleSheet(f"QWidget#prefHote {{ background: {C.SURFACE}; }}")
        return scroll

    def _on_section_change(self, index: int) -> None:
        if index >= 0:
            self._pages.setCurrentIndex(index)
            # La clé Mistral peut avoir changé hors de la vue (assistant ouvert depuis
            # le panneau d'une réunion) : l'avertissement se recalcule à chaque
            # navigation (peu coûteux, toujours juste).
            if hasattr(self, "_avertissement_mistral"):
                self._maj_avertissement_mistral()

    def afficher_section(self, titre: str) -> None:
        """Ouvre une section par son titre (« Diagnostic »…) — pour les points d'entrée
        externes (tray, infobulles), sans dépendre de sa position."""
        for i in range(self._nav.count()):
            if self._nav.item(i).text() == titre:
                self._nav.setCurrentRow(i)
                return
        raise KeyError(titre)
