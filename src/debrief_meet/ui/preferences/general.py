"""Préférences › Général (docs/54 §4.11) : Démarrage (session, notifications, langue
des réunions, raccourci « Démarrer une réunion »), Stockage (dossier des réunions),
Mises à jour. Reprend les anciennes sections Général, Dossiers et Raccourcis."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtGui import QFont, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QWidget,
)

from debrief_meet import __version__
from debrief_meet.core import raccourcis as raccourcis_core
from debrief_meet.core.raccourcis import libelle_modificateurs
from debrief_meet.ui import dialogues
from debrief_meet.ui.preferences.commun import LARGEUR_LIBELLE_GENERAL, bouton, groupe, ligne, note
from debrief_meet.ui.theme import C, MONO

logger = logging.getLogger(__name__)

# Langue des réunions : clé de config `langue` (None = détection automatique), lue par
# les moteurs locaux (mlx, faster-whisper), la diarization et Voxtral (pipeline Mistral).
LANGUES = [
    ("Détection automatique", None),
    ("Français", "fr"),
    ("Anglais", "en"),
    ("Espagnol", "es"),
    ("Allemand", "de"),
    ("Italien", "it"),
    ("Portugais", "pt"),
]

_MODIFICATEURS_SUFFISANTS = {"Ctrl", "Alt", "Meta"}


TEXTE_RACCOURCI_INDISPONIBLE = ("Non disponible sous Linux : démarrez une réunion depuis "
                                "la fenêtre ou l'icône de la barre.")


def raccourcis_globaux_disponibles() -> bool:
    """Raccourcis globaux pris en charge par l'OS courant (macOS, Windows) ; sous
    Linux, l'adaptateur est un `RaccourcisStub` (docs/49 L2, portail XDG à venir)."""
    return not sys.platform.startswith("linux")


def _a_modificateur_suffisant(texte_portable: str) -> bool:
    return bool(set(texte_portable.split("+")) & _MODIFICATEURS_SUFFISANTS)


class SectionGeneral:
    """Mixin de `PreferencesView` — les widgets restent des attributs de la vue."""

    def _section_general(self) -> QWidget:
        page, lay = self._page_section()

        # ── Démarrage ──
        g, lg = groupe("Démarrage")
        self._check_autostart = QCheckBox("Lancer debriefMeet à l'ouverture de session")
        if self._demarrage_auto:
            self._check_autostart.setChecked(self._demarrage_auto.est_active())
            self._check_autostart.toggled.connect(self._sur_autostart_toggle)
        else:
            self._check_autostart.setEnabled(False)
        lg.addWidget(self._check_autostart)

        self._check_notifs = QCheckBox("Afficher les notifications")
        self._check_notifs.setChecked(bool(self._config.get("notifications")))
        self._check_notifs.toggled.connect(lambda c: self._definir("notifications", c))
        lg.addWidget(self._check_notifs)

        self._combo_langue = QComboBox()
        self._combo_langue.setMinimumWidth(240)
        for libelle, code in LANGUES:
            self._combo_langue.addItem(libelle, code)
        idx = self._combo_langue.findData(self._config.get("langue"))
        if idx >= 0:
            self._combo_langue.setCurrentIndex(idx)
        self._combo_langue.currentIndexChanged.connect(
            lambda _i: self._definir("langue", self._combo_langue.currentData()))
        self._combo_langue.setToolTip(
            "Langue parlée pendant les réunions. « Détection automatique » laisse le "
            "moteur la reconnaître ; la fixer évite une erreur de détection sur les "
            "premières secondes.")
        lg.addLayout(ligne("Langue des réunions", self._combo_langue, etirer=False))

        # Un éditeur par action de `raccourcis.ACTIONS` (Réunion seule depuis le retrait
        # de la Dictée et du Journal, docs/54 §5) — dict : les tests et le câblage en
        # dérivent sans table à resynchroniser.
        self._edits_raccourcis: dict[str, QKeySequenceEdit] = {}
        disponibles = raccourcis_globaux_disponibles()
        for cle, _defaut, nom in raccourcis_core.ACTIONS:
            edit = self._creer_edit_raccourci(cle, nom)
            self._edits_raccourcis[cle] = edit
            lg.addLayout(ligne("Raccourci « Démarrer une réunion »", edit, etirer=False))
            # L'aide passe SOUS le champ (la maquette la laisse revenir à la ligne) :
            # à droite, avec une largeur minimale, elle était rognée (« …fenêtre ferm »).
            if disponibles:
                aide = note("Vide = désactivé. Fonctionne même fenêtre fermée.", 12)
            else:
                # Linux v1 : pas de raccourcis globaux (Wayland, docs/49) — un champ actif
                # promettrait un raccourci qui ne fera rien.
                edit.setEnabled(False)
                aide = note(TEXTE_RACCOURCI_INDISPONIBLE, 12)
            aide.setContentsMargins(LARGEUR_LIBELLE_GENERAL + 12, 0, 0, 0)
            self._aides_raccourcis = getattr(self, "_aides_raccourcis", {})
            self._aides_raccourcis[cle] = aide
            lg.addWidget(aide)
        lay.addWidget(g)

        # ── Stockage ──
        g, lg = groupe("Stockage")
        self._edit_dossier_reunions = QLineEdit(self._config.get("dossier_reunions"))
        self._edit_dossier_reunions.setFont(QFont(MONO, 12))
        self._edit_dossier_reunions.setStyleSheet(
            f"QLineEdit {{ background: {C.SUNKEN}; color: {C.INK700}; border: 1px solid {C.BORDER};"
            f" border-radius: 6px; padding: 7px 12px; font-family: '{MONO}'; font-size: 12px; }}")
        self._edit_dossier_reunions.setToolTip(
            "Changer de dossier ne déplace pas les réunions déjà enregistrées.")
        self._edit_dossier_reunions.editingFinished.connect(
            lambda: self._sur_dossier_edite("dossier_reunions", self._edit_dossier_reunions))
        btn = bouton("Choisir…")
        btn.clicked.connect(
            lambda: self._choisir_dossier("dossier_reunions", self._edit_dossier_reunions))
        lg.addLayout(ligne("Dossier des réunions", self._edit_dossier_reunions, btn))
        lay.addWidget(g)

        # ── Mises à jour (docs/53) — le seul appel réseau que l'app fait sans action
        # de l'utilisateur hors intercos configurées : débrayable, et dit comme tel.
        g, lg = groupe("Mises à jour")
        self._check_maj = QCheckBox("Vérifier automatiquement (une fois par jour)")
        self._check_maj.setChecked(bool(self._config.get("maj_verifier_auto")))
        self._check_maj.toggled.connect(lambda c: self._definir("maj_verifier_auto", c))
        lg.addWidget(self._check_maj)
        self._btn_maj = bouton("Vérifier maintenant")
        self._btn_maj.clicked.connect(self._verifier_maj_maintenant)
        self._btn_maj.setEnabled(self._verificateur_maj is not None)
        self._label_maj_statut = QLabel(f"Version installée : {__version__}")
        self._label_maj_statut.setStyleSheet(f"color: {C.INK600}; font-size: 13px;")
        lg.addLayout(ligne(None, self._btn_maj, self._label_maj_statut, etirer=False))
        if self._verificateur_maj is not None:
            self._verificateur_maj.verification_terminee.connect(self._sur_maj_verifiee)
            self._verificateur_maj.verification_echouee.connect(self._sur_maj_echec)
        lay.addWidget(g)

        lay.addStretch()
        return page

    # ── Démarrage automatique ──

    def _sur_autostart_toggle(self, coche: bool) -> None:
        try:
            if coche:
                self._demarrage_auto.activer()
            else:
                self._demarrage_auto.desactiver()
        except OSError as exc:
            logger.error("Erreur démarrage auto : %s", exc)

    # ── Dossier ──

    def _choisir_dossier(self, cle: str, edit: QLineEdit) -> None:
        dossier = QFileDialog.getExistingDirectory(
            self, "Choisir un dossier", edit.text() or str(Path.home()))
        if dossier:
            edit.setText(dossier)
            self._definir(cle, dossier)

    def _sur_dossier_edite(self, cle: str, edit: QLineEdit) -> None:
        valeur = edit.text().strip()
        if valeur:
            self._definir(cle, valeur)

    # ── Raccourci ──

    def _creer_edit_raccourci(self, cle: str, nom: str) -> QKeySequenceEdit:
        edit = QKeySequenceEdit()
        edit.setFont(QFont(MONO, 14))
        # La famille du thème global (`QWidget { font-family }`) l'emporte sur setFont.
        edit.setStyleSheet(f"QKeySequenceEdit, QLineEdit {{ font-family: '{MONO}'; }}")
        edit.setMinimumWidth(160)
        edit.setMaximumSequenceLength(1)
        # Bouton d'effacement : « vide = désactivé » doit être atteignable à la souris
        # (un QKeySequenceEdit ne se vide pas au clavier, Retour arrière y est capturé).
        edit.setClearButtonEnabled(True)
        edit.setAccessibleName("Raccourci « Démarrer une réunion »")
        valeur = self._config.get(cle)
        if valeur:
            edit.setKeySequence(QKeySequence.fromString(valeur))
        edit.keySequenceChanged.connect(
            lambda _seq, c=cle, n=nom, e=edit: self._sur_raccourci_change(c, n, e))
        return edit

    def _sur_raccourci_change(self, cle: str, nom: str, edit: QKeySequenceEdit) -> None:
        sequence = edit.keySequence()
        if sequence.isEmpty():
            self._appliquer_raccourci(cle, "")
            return

        texte = sequence.toString(QKeySequence.SequenceFormat.PortableText)
        if not _a_modificateur_suffisant(texte):
            mods = libelle_modificateurs(("Meta", "Ctrl", "Alt"))
            dialogues.avertir(
                self, titre="Raccourci",
                description=f"Le raccourci « Démarrer une réunion » doit inclure au moins "
                f"une touche {mods} (une lettre seule ou Maj+lettre capturée globalement "
                "rendrait le clavier inutilisable).")
            self._revert_raccourci(cle, edit)
            return

        self._appliquer_raccourci(cle, texte)

    def _revert_raccourci(self, cle: str, edit: QKeySequenceEdit) -> None:
        """Restaure l'affichage sans re-déclencher la validation (signaux bloqués) —
        sinon la ré-émission de `keySequenceChanged` re-sauvegarderait la valeur sous
        sa forme canonique (`QKeySequence.toString()` réordonne les modificateurs)."""
        edit.blockSignals(True)
        edit.setKeySequence(QKeySequence.fromString(self._config.get(cle) or ""))
        edit.blockSignals(False)

    def _appliquer_raccourci(self, cle: str, valeur: str) -> None:
        self._definir(cle, valeur)
        if self._reappliquer_raccourcis is not None:
            echecs = self._reappliquer_raccourcis()
            if echecs:
                dialogues.avertir(
                    self, titre="Raccourci",
                    description="Combinaison déjà utilisée par une autre application :\n"
                    + "\n".join(echecs))

    # ── Mises à jour ──

    def _verifier_maj_maintenant(self) -> None:
        if self._verificateur_maj is None:
            return
        if self._verificateur_maj.verifier():
            self._label_maj_statut.setText("Vérification en cours…")
        else:
            self._label_maj_statut.setText("Une vérification est déjà en cours…")
        self._label_maj_statut.setStyleSheet(f"color: {C.INK600}; font-size: 13px;")

    def _sur_maj_verifiee(self, version: object) -> None:
        if version:
            self._label_maj_statut.setText(
                f"✓ Version {version} disponible — cliquez sur le badge de la barre d'outils pour l'installer")
            self._label_maj_statut.setStyleSheet(f"color: {C.ACCENT_INK}; font-size: 13px;")
        else:
            self._label_maj_statut.setText(f"✓ À jour ({__version__})")
            self._label_maj_statut.setStyleSheet(f"color: {C.SUCCESS_INK}; font-size: 13px;")

    def _sur_maj_echec(self, message: str) -> None:
        self._label_maj_statut.setText(f"Échec : {message}")
        self._label_maj_statut.setStyleSheet(f"color: {C.DANGER}; font-size: 13px;")
