"""Bloc « Compte Mistral » de Préférences › Transcription (docs/54 §4.11, docs/42 §9.1).

Clé API + « Tester » sur une ligne, puis le verdict du test et « M'aider à obtenir une
clé » (assistant Mistral existant) ; modèles et durée maximale vivent dans des
**Réglages avancés** repliés — personne ne devrait avoir à y toucher depuis la
migration v6 (seuls les `ministral-*` sont servis, docs/42 §10.7).

Avant la refonte, ce bloc était une section entière (« IA en ligne »), et la case
« Toujours transcrire via Voxtral » y vivait ; elle a rejoint le bloc « Sur cet
ordinateur » de la section Transcription, seul endroit où elle a un effet.
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core.arret_threads import proteger_thread
from debrief_meet.core.config import MODELES_CR, Config
from debrief_meet.ui.assistant_mistral import AssistantMistral
from debrief_meet.ui.preferences.commun import (
    LARGEUR_LIBELLE_COMPTE,
    SectionRepliable,
    bouton,
    groupe,
    icone_succes,
    lien,
    ligne,
)
from debrief_meet.ui.testeur_connexion_mistral import TesteurConnexionMistral
from debrief_meet.ui.theme import C

# Modèles proposés au combo — à reconfirmer sur docs.mistral.ai (docs/42 §5).
_MODELES_TRANSCRIPTION = ["voxtral-mini-latest"]
# Liste importée, JAMAIS recopiée : la migration v6 remplace toute valeur absente de
# `MODELES_CR`, donc un sélecteur qui divergerait proposerait un modèle que la config
# refuserait au prochain démarrage. Ne contient que du servi — cf. la mesure du
# 2026-09-08 en tête de `core/config.py` (mistral-medium/small : 429 à 0 req/min ;
# mistral-large : 403 tier_not_allowed).
_MODELES_CR = list(MODELES_CR)


class CompteMistral(QWidget):
    #: La clé enregistrée a changé (saisie ou assistant) — la section Transcription
    #: recalcule son avertissement « aucune clé ».
    cle_changee = Signal()

    def __init__(self, config: Config, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._thread_test: QThread | None = None
        self._testeur: TesteurConnexionMistral | None = None

        bloc, lay = groupe("Compte Mistral")
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.addWidget(bloc)

        self._edit_cle = QLineEdit(self._config.get("mistral_cle_api"))
        self._edit_cle.setEchoMode(QLineEdit.EchoMode.Password)
        self._edit_cle.setAccessibleName("Clé API Mistral")
        self._edit_cle.editingFinished.connect(self._sur_cle_editee)
        self._btn_tester = bouton("Tester")
        self._btn_tester.clicked.connect(self._tester_connexion)
        lay.addLayout(ligne("Clé API", self._edit_cle, self._btn_tester,
                            largeur=LARGEUR_LIBELLE_COMPTE))

        # Verdict du test · lien vers l'assistant (maquette : « ✓ Connexion réussie ·
        # M'aider à obtenir une clé »). Le point médian n'apparaît qu'avec un verdict.
        self._icone_statut = icone_succes()
        self._icone_statut.hide()
        self._label_statut = QLabel("")
        self._label_statut.setStyleSheet("font-size: 13px;")
        self._label_point = QLabel("·")
        self._label_point.setStyleSheet(f"color: {C.INK600}; font-size: 13px;")
        self._label_point.hide()
        self._lien_assistant = lien("M'aider à obtenir une clé")
        self._lien_assistant.clicked.connect(self._ouvrir_assistant)
        lay.addLayout(ligne(None, self._icone_statut, self._label_statut, self._label_point,
                            self._lien_assistant, etirer=False))

        self._avance = SectionRepliable("Réglages avancés", filet=True)
        la = self._avance.lay_contenu

        self._combo_modele_transcription = QComboBox()
        for nom in _MODELES_TRANSCRIPTION:
            self._combo_modele_transcription.addItem(nom, nom)
        idx = self._combo_modele_transcription.findData(self._config.get("mistral_modele_transcription"))
        if idx >= 0:
            self._combo_modele_transcription.setCurrentIndex(idx)
        self._combo_modele_transcription.currentIndexChanged.connect(
            lambda _i: self._definir(
                "mistral_modele_transcription", self._combo_modele_transcription.currentData()))
        la.addLayout(ligne("Modèle de transcription", self._combo_modele_transcription,
                           largeur=200, etirer=False))

        self._combo_modele_cr = QComboBox()
        for nom in _MODELES_CR:
            self._combo_modele_cr.addItem(nom, nom)
        idx = self._combo_modele_cr.findData(self._config.get("mistral_modele_cr"))
        if idx >= 0:
            self._combo_modele_cr.setCurrentIndex(idx)
        self._combo_modele_cr.currentIndexChanged.connect(
            lambda _i: self._definir("mistral_modele_cr", self._combo_modele_cr.currentData()))
        la.addLayout(ligne("Modèle de rédaction du CR", self._combo_modele_cr,
                           largeur=200, etirer=False))

        # Le message d'erreur du pipeline renvoie ici : il doit y avoir quelque chose à
        # régler (le garde-fou était invisible dans l'UI jusqu'au 2026-08-18).
        self._spin_duree_max = QSpinBox()
        self._spin_duree_max.setMinimumWidth(120)
        self._spin_duree_max.setRange(15, 600)
        self._spin_duree_max.setSuffix(" min")
        self._spin_duree_max.setValue(int(self._config.get("mistral_duree_max_min") or 180))
        self._spin_duree_max.setToolTip(
            "Garde-fou contre un envoi géant accidentel (un enregistrement oublié la "
            "nuit). C'est la durée de la réunion qui compte, pas le cumul des deux "
            "pistes. 180 min correspond à la limite de 3 h par requête de Voxtral.")
        self._spin_duree_max.valueChanged.connect(
            lambda v: self._definir("mistral_duree_max_min", v))
        la.addLayout(ligne("Durée maximale envoyée", self._spin_duree_max,
                           largeur=200, etirer=False))
        lay.addWidget(self._avance)

    # ── Sauvegarde (même pattern que PreferencesView) ───────────────────────────

    def _definir(self, cle: str, valeur) -> None:
        self._config.set(cle, valeur)
        self._config.sauvegarder()

    def _sur_cle_editee(self) -> None:
        nouvelle = self._edit_cle.text().strip()
        if nouvelle == (self._config.get("mistral_cle_api") or ""):
            return
        self._definir("mistral_cle_api", nouvelle)
        self.cle_changee.emit()

    def _ouvrir_assistant(self) -> None:
        AssistantMistral(self._config, self).exec()
        self._edit_cle.setText(self._config.get("mistral_cle_api"))
        self.cle_changee.emit()

    # ── Tester ──────────────────────────────────────────────────────────────────

    def _afficher_statut(self, texte: str, couleur: str, succes: bool = False) -> None:
        self._icone_statut.setVisible(succes)
        self._label_statut.setText(texte)
        self._label_statut.setStyleSheet(f"color: {couleur}; font-size: 13px;")
        self._label_point.setVisible(bool(texte))

    def _tester_connexion(self) -> None:
        cle = self._edit_cle.text().strip()
        if not cle:
            self._afficher_statut("Clé API requise.", C.INK600)
            return
        if self._thread_test is not None and self._thread_test.isRunning():
            return
        self._afficher_statut("Connexion en cours…", C.INK600)
        self._btn_tester.setEnabled(False)          # jusqu'au verdict

        self._thread_test = QThread()
        self._testeur = TesteurConnexionMistral(self._config.get("mistral_base_url"), cle)
        proteger_thread(self._thread_test, self._testeur)
        self._testeur.moveToThread(self._thread_test)
        self._thread_test.started.connect(self._testeur.executer)
        self._testeur.reussi.connect(self._thread_test.quit)
        self._testeur.echec.connect(self._thread_test.quit)
        self._thread_test.finished.connect(self._testeur.deleteLater)
        self._testeur.reussi.connect(self._sur_test_reussi)
        self._testeur.echec.connect(self._sur_test_echec)
        self._thread_test.start()

    @Slot(str)
    def _sur_test_reussi(self, message: str) -> None:
        self._btn_tester.setEnabled(True)
        self._afficher_statut(message, C.SUCCESS_INK, succes=True)

    @Slot(str)
    def _sur_test_echec(self, message: str) -> None:
        self._btn_tester.setEnabled(True)
        self._afficher_statut(f"Échec : {message}", C.DANGER)
