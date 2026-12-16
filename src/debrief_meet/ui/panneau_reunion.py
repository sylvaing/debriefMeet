"""Panneau de détail d'une réunion (volet droit, docs/54 §4.3 et §4.7).

Le panneau **affiche** et **signale** ; il n'exécute rien. `ReunionView` lui pousse un
`DetailReunion` (tout est déjà calculé, y compris la `BarreActions` de
`actions_reunion.barre_actions`) et reçoit en retour la clé de l'action cliquée
(`action_demandee`), le nouveau titre (`renommage_demande`) ou la demande
d'association (`association_demandee`). Aucune lecture disque, aucun gestionnaire de
job ici : le panneau se teste en cliquant et en regardant ce qu'il émet.
"""
from __future__ import annotations

import html
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core.fichiers import NOTE_IMPORT, identite_reunion
from debrief_meet.core.markdown_html import convertir
from debrief_meet.ui import actions_reunion as A
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.menu_panneau import LigneMenu, construire_menu
from debrief_meet.ui.status_pill import HistoryState
from debrief_meet.ui.theme import C, MONO

ONGLET_CR = "cr"
ONGLET_TRANSCRIPTION = "tr"

_NOTE_FICHIER = {
    "darwin": "pièce jointe, Finder",
    "win32": "pièce jointe, Explorateur",
}.get(sys.platform, "pièce jointe, gestionnaire de fichiers")

_MAX_PUCES_PARTICIPANTS = 8
_DUREE_TOAST_MS = 3000


@dataclass(frozen=True)
class DetailReunion:
    chemin: Path
    titre: str
    date_longue: str
    duree: str
    etat: HistoryState
    barre: A.BarreActions
    local: bool = False
    texte_cr: str | None = None              # markdown du CR, None si absent
    texte_transcription: str | None = None   # None si pas encore transcrite
    fichier_cr: Path | None = None
    fichier_transcription: Path | None = None
    # BlueMind : None = interco non configurée (rien n'est affiché)
    correspondances: int | None = None
    associe: bool = False
    participants: tuple[str, ...] = ()
    # Prompts proposés par « Régénérer… » : (titre, contenu, est_actif)
    prompts: tuple[tuple[str, str, bool], ...] = ()
    regenerer: bool = False                  # Mistral configuré → « Régénérer… » possible
    renommable: bool = True
    job_ici: bool = False                    # un traitement tourne sur cette réunion
    vide_attente: tuple[str, str] | None = None   # titre et texte d'un onglet encore vide
    importee: bool = False                   # vient d'un fichier : locuteurs non identifiés


_MOTIF_PARAGRAPHE_IMPORT = re.compile(r"\*\*\[([\d:]+)\]\*\* (.*)", re.DOTALL)


def apercu_import(texte: str) -> str:
    """HTML de l'aperçu d'une transcription importée : les positions dans une colonne à
    gauche (planche `ImportTexte`). Le fichier, lui, garde `**[01:12]** …`."""
    style_note = f"color: {C.INK600}; font-size: 13px;"
    lignes = [f'<tr><td colspan="2" style="{style_note}">'
              "Audio importé : les propos ne sont attribués à personne.</td></tr>"]
    for bloc in re.split(r"\n\s*\n", texte.strip()):
        if bloc.strip() in ("---", f"> {NOTE_IMPORT}"):
            continue
        m = _MOTIF_PARAGRAPHE_IMPORT.fullmatch(bloc.strip())
        propos = html.escape(m.group(2) if m else bloc.strip()).replace("\n", "<br>")
        if m:
            lignes.append(
                f"<tr><td width=\"80\" style=\"white-space: nowrap; font-family: '{MONO}'; {style_note}\">"
                f'{m.group(1)}</td><td>{propos}</td></tr>')
        else:
            lignes.append(f'<tr><td colspan="2">{propos}</td></tr>')
    return f'<table width="100%" cellspacing="0" cellpadding="6">{"".join(lignes)}</table>'


# ── Petits composants ────────────────────────────────────────────────────────────

class _ZoneCliquable(QPushButton):
    """Bouton plat à contenu composé (participants « Modifier », « Associer… »).

    Un `QPushButton` plutôt qu'un `QWidget` à `mouseReleaseEvent` : il prend le focus
    (Tab), se déclenche à Espace comme tout bouton — et à Entrée, ajouté ci-dessous —
    et les lecteurs d'écran l'annoncent comme un bouton. Son contenu est un layout
    d'étiquettes : la taille vient donc du layout, pas du texte (vide) du bouton."""
    clique = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFlat(True)
        self.clicked.connect(self.clique)

    def sizeHint(self) -> QSize:  # noqa: N802 — override Qt
        lay = self.layout()
        return lay.sizeHint() if lay is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — override Qt
        lay = self.layout()
        return lay.minimumSize() if lay is not None else super().minimumSizeHint()

    def keyPressEvent(self, event) -> None:  # noqa: N802 — override Qt
        # Hors dialogue, un QPushButton ignore Entrée (seul `autoDefault` la prend).
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)


def _style_primaire(nom: str, rayon: str) -> str:
    return (
        f"QPushButton#{nom} {{ background: {C.ACCENT}; color: #FFFFFF; border: none;"
        f" border-radius: 0; border-top-left-radius: {rayon[0]}px; border-bottom-left-radius: {rayon[0]}px;"
        f" border-top-right-radius: {rayon[1]}px; border-bottom-right-radius: {rayon[1]}px;"
        f" height: 40px; padding: 0 18px; font-size: 14px; font-weight: 600; }}"
        f"QPushButton#{nom}:hover {{ background: {C.ACCENT_INK}; }}"
        f"QPushButton#{nom}:disabled {{ background: {C.INK200}; color: #FFFFFF; }}")


def _style_secondaire(nom: str, rayon: tuple[int, int], bordure_droite: bool = True) -> str:
    droite = "" if bordure_droite else " border-right: none;"
    return (
        f"QPushButton#{nom} {{ background: {C.SURFACE}; color: {C.INK900};"
        f" border: 1px solid {C.BORDER_CONTROL};{droite} border-radius: 0;"
        f" border-top-left-radius: {rayon[0]}px; border-bottom-left-radius: {rayon[0]}px;"
        f" border-top-right-radius: {rayon[1]}px; border-bottom-right-radius: {rayon[1]}px;"
        f" height: 38px; padding: 0 14px; font-size: 14px; font-weight: 500; }}"
        f"QPushButton#{nom}:hover {{ border-color: {C.ACCENT}; color: {C.ACCENT_INK}; }}"
        f"QPushButton#{nom}:disabled {{ color: {C.INK300}; }}")


LIBELLE_FLECHE_VARIANTE = "Choisir une variante"
LIBELLE_FLECHE_COPIE = "Choisir le format de copie"


class BoutonScinde(QWidget):
    """Bouton + flèche (split button) : clic = action directe, flèche = variantes."""
    clique = Signal()
    fleche_cliquee = Signal()

    def __init__(self, nom: str, primaire: bool, icone: str | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._nom = nom
        self._primaire = primaire
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bouton = QPushButton(self)
        self.bouton.setObjectName(f"{nom}Bouton")
        self.bouton.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bouton.setFixedHeight(40)
        if icone:
            self.bouton.setIcon(icone_svg_teintee(icone_phosphor(icone), C.INK600, 16))
            self.bouton.setIconSize(QSize(16, 16))
        self.bouton.clicked.connect(self.clique)
        lay.addWidget(self.bouton)
        self.fleche = QPushButton(self)
        self.fleche.setObjectName(f"{nom}Fleche")
        self.fleche.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fleche.setFixedSize(36 if primaire else 32, 40)
        teinte = "#FFFFFF" if primaire else C.INK600
        self.fleche.setIcon(icone_svg_teintee(icone_phosphor("caret-down"), teinte, 12))
        self.fleche.setIconSize(QSize(12, 12))
        self.fleche.clicked.connect(self.fleche_cliquee)
        lay.addWidget(self.fleche)
        self.definir("", True, "", False)

    def definir(self, libelle: str, actif: bool, tooltip: str, avec_fleche: bool,
                libelle_fleche: str = LIBELLE_FLECHE_VARIANTE) -> None:
        self.bouton.setText(libelle)
        self.bouton.setEnabled(actif)
        self.bouton.setToolTip(tooltip)
        # Icône seule : sans nom, un lecteur d'écran n'annonce qu'un « bouton ».
        self.fleche.setToolTip(libelle_fleche)
        self.fleche.setAccessibleName(libelle_fleche)
        self.fleche.setVisible(avec_fleche)
        self.fleche.setEnabled(actif)
        nb, nf = self.bouton.objectName(), self.fleche.objectName()
        if self._primaire:
            style = _style_primaire(nb, (8, 0) if avec_fleche else (8, 8)) + (
                f"QPushButton#{nf} {{ background: {C.ACCENT}; border: none;"
                f" border-left: 1px solid rgba(255,255,255,0.35); border-radius: 0;"
                f" border-top-right-radius: 8px; border-bottom-right-radius: 8px; }}"
                f"QPushButton#{nf}:hover {{ background: {C.ACCENT_INK}; }}"
                f"QPushButton#{nf}:disabled {{ background: {C.INK200}; }}")
        else:
            style = _style_secondaire(nb, (8, 0) if avec_fleche else (8, 8),
                                      bordure_droite=not avec_fleche) + (
                f"QPushButton#{nf} {{ background: {C.SURFACE}; border: 1px solid {C.BORDER_CONTROL};"
                f" border-radius: 0; border-top-right-radius: 8px; border-bottom-right-radius: 8px; }}"
                f"QPushButton#{nf}:hover {{ border-color: {C.ACCENT}; }}")
        self.setStyleSheet(style)


def _bouton_icone(icone: str, tooltip: str, parent: QWidget) -> QPushButton:
    bouton = QPushButton(parent)
    bouton.setObjectName("boutonIconePanneau")
    bouton.setToolTip(tooltip)
    bouton.setAccessibleName(tooltip)
    bouton.setCursor(Qt.CursorShape.PointingHandCursor)
    bouton.setFixedSize(40, 40)
    bouton.setIcon(icone_svg_teintee(icone_phosphor(icone), C.INK600, 18))
    bouton.setIconSize(QSize(18, 18))
    bouton.setStyleSheet(
        f"QPushButton#boutonIconePanneau {{ background: {C.SURFACE}; border: 1px solid {C.BORDER_CONTROL};"
        f" border-radius: 8px; padding: 0; }}"
        f"QPushButton#boutonIconePanneau:hover {{ border-color: {C.ACCENT}; }}")
    return bouton


def _indicateur(parent: QWidget, attente: bool = False) -> QPushButton:
    """Indicateur orange « … en cours », en contour quand la réunion attend : un état, pas un bouton (aucun clic, aucun
    focus) — `QPushButton` seulement pour porter l'icône à côté du texte."""
    indicateur = QPushButton(parent)
    indicateur.setObjectName("indicateurEnCours")
    indicateur.setFixedHeight(40)
    indicateur.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    indicateur.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    icone = icone_phosphor("clock") if attente else icone_phosphor("arrows-clockwise")
    indicateur.setIcon(icone_svg_teintee(icone, C.JOB_INK, 16))
    indicateur.setIconSize(QSize(16, 16))
    indicateur.setStyleSheet(
        f"QPushButton#indicateurEnCours {{ background: {C.SURFACE if attente else C.JOB_BG};"
        f" color: {C.JOB_INK}; border: {f'1px solid {C.JOB_BORDER}' if attente else 'none'};"
        f" border-radius: 8px; padding: 0 16px; font-size: 14px; font-weight: 600; }}")
    return indicateur


_TONS_BANDEAU = {
    A.TON_AMBRE: (C.WARN_BG, C.WARN_BORDER, C.WARN_INK),
    A.TON_ROUGE: (C.DANGER_BG, C.DANGER_BORDER, C.DANGER_INK),
    A.TON_GRIS: (C.SUNKEN, C.BORDER, C.INK700),
}


class BandeauEchec(QFrame):
    """Bandeau d'échec (docs/54 §4.8, maquette `Erreurs`) : titre en gras + texte, fond
    et encre selon le ton. Le texte est sélectionnable — un message d'erreur doit
    pouvoir être relu et copié tel quel."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("bandeauEchec")
        self.setAccessibleName("Erreur")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)
        self.titre = QLabel(self)
        self.titre.setWordWrap(True)
        lay.addWidget(self.titre)
        self.texte = QLabel(self)
        self.texte.setWordWrap(True)
        self.texte.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.texte)
        self._ton = ""

    def definir(self, bandeau: A.Bandeau) -> None:
        from debrief_meet.ui.dialogues import rendre_cesurable
        self._ton = bandeau.ton
        fond, bordure, encre = _TONS_BANDEAU.get(bandeau.ton, _TONS_BANDEAU[A.TON_ROUGE])
        self.setStyleSheet(
            f"QFrame#bandeauEchec {{ background: {fond}; border: 1px solid {bordure};"
            f" border-radius: 10px; }}"
            f"QFrame#bandeauEchec QLabel {{ color: {encre}; background: transparent; border: none; }}")
        self.titre.setText(bandeau.titre)
        self.titre.setStyleSheet("font-size: 14px; font-weight: 700;")
        # Un corps d'erreur d'API est un bloc compact sans espace : sans points de
        # coupure, il élargirait le panneau au lieu de revenir à la ligne.
        self.texte.setText(rendre_cesurable(bandeau.texte))
        self.texte.setStyleSheet("font-size: 14px;")

    def ton(self) -> str:
        return self._ton


def _bouton_echec(bouton: A.BoutonEchec, parent: QWidget) -> QPushButton:
    """Bouton d'un échec, aux styles de la maquette : plein (prim), contour (sec),
    contour rouge (danger)."""
    b = QPushButton(bouton.libelle, parent)
    nom = {"prim": "echecPrimaire", "danger": "echecDanger"}.get(bouton.style, "echecSecondaire")
    b.setObjectName(nom)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFixedHeight(40)
    b.setEnabled(bouton.actif)
    b.setToolTip(bouton.tooltip)
    if bouton.style == "prim":
        b.setStyleSheet(_style_primaire(nom, (8, 8)))
    elif bouton.style == "danger":
        b.setStyleSheet(
            _style_secondaire(nom, (8, 8))
            + f"QPushButton#{nom} {{ color: {C.DANGER}; border-color: {C.DANGER_BORDER}; }}"
            f"QPushButton#{nom}:hover {{ color: {C.DANGER}; border-color: {C.DANGER}; }}")
    else:
        b.setStyleSheet(_style_secondaire(nom, (8, 8)))
    return b


def _lien(texte: str, parent: QWidget) -> QPushButton:
    bouton = QPushButton(texte, parent)
    bouton.setObjectName("lienPanneau")
    bouton.setCursor(Qt.CursorShape.PointingHandCursor)
    bouton.setStyleSheet(
        f"QPushButton#lienPanneau {{ background: transparent; border: none; color: {C.ACCENT_INK};"
        f" font-size: 13px; font-weight: 400; padding: 0 10px; height: 34px; }}"
        f"QPushButton#lienPanneau:hover {{ color: {C.ACCENT}; text-decoration: underline; }}"
        f"QPushButton#lienPanneau:disabled {{ color: {C.INK300}; text-decoration: none; }}")
    return bouton


class _Onglet(QPushButton):
    def __init__(self, texte: str, parent: QWidget | None = None) -> None:
        super().__init__(texte, parent)
        self.setObjectName("ongletPanneau")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(40)
        self.definir_disponible(True)

    def definir_disponible(self, dispo: bool) -> None:
        self._dispo = dispo
        repos = C.INK600 if dispo else C.INK300
        self.setStyleSheet(
            f"QPushButton#ongletPanneau {{ background: transparent; border: none;"
            f" border-bottom: 2px solid transparent; border-radius: 0; padding: 0 14px;"
            f" font-size: 14px; font-weight: 500; color: {repos}; }}"
            f"QPushButton#ongletPanneau:checked {{ border-bottom-color: {C.ACCENT};"
            f" font-weight: 600; color: {C.INK900}; }}")


# ── Panneau ──────────────────────────────────────────────────────────────────────

class PanneauReunion(QWidget):
    action_demandee = Signal(str, object)     # (clé actions_reunion, argument)
    renommage_demande = Signal(str)
    association_demandee = Signal()
    ouverture_demandee = Signal(object)       # Path du fichier à ouvrir dans l'éditeur

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._detail: DetailReunion | None = None
        self._onglet = ONGLET_CR
        self._construire()

    # ── Construction ──
    def _construire(self) -> None:
        racine = QVBoxLayout(self)
        racine.setContentsMargins(36, 28, 36, 28)
        racine.setSpacing(20)

        # En-tête : titre + crayon, ou champ de renommage
        entete = QVBoxLayout()
        entete.setSpacing(8)
        ligne_titre = QHBoxLayout()
        ligne_titre.setSpacing(8)
        self._titre = QLabel(self)
        self._titre.setWordWrap(True)
        self._titre.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {C.INK900};")
        ligne_titre.addWidget(self._titre, 0)
        self._crayon = QToolButton(self)
        self._crayon.setObjectName("crayonRenommer")
        self._crayon.setToolTip("Renommer la réunion (F2)")
        self._crayon.setAccessibleName("Renommer la réunion")
        self._crayon.setCursor(Qt.CursorShape.PointingHandCursor)
        self._crayon.setIcon(icone_svg_teintee(icone_phosphor("pencil-simple"), C.INK500, 16))
        self._crayon.setIconSize(QSize(16, 16))
        self._crayon.setFixedSize(32, 32)
        self._crayon.clicked.connect(self.commencer_renommage)
        ligne_titre.addWidget(self._crayon, 0, Qt.AlignmentFlag.AlignVCenter)
        ligne_titre.addStretch(1)
        # Corbeille en haut à droite (remplace « Supprimer la réunion » du menu ⋯,
        # retiré au test réel du 2026-11-28) : alignée sur la 1ʳᵉ ligne du titre.
        self.corbeille = QToolButton(self)
        self.corbeille.setObjectName("corbeilleReunion")
        self.corbeille.setAccessibleName("Supprimer la réunion")
        self.corbeille.setCursor(Qt.CursorShape.PointingHandCursor)
        self.corbeille.setIcon(icone_svg_teintee(icone_phosphor("trash"), C.INK500, 18))
        self.corbeille.setIconSize(QSize(18, 18))
        self.corbeille.setFixedSize(34, 34)
        self.corbeille.setStyleSheet(
            f"QToolButton#corbeilleReunion {{ background: transparent; border: 1px solid transparent;"
            f" border-radius: 8px; }}"
            f"QToolButton#corbeilleReunion:hover {{ background: {C.DANGER_BG}; border-color: {C.DANGER_BG}; }}")
        self.corbeille.clicked.connect(lambda: self.action_demandee.emit(A.SUPPRIMER, None))
        ligne_titre.addWidget(self.corbeille, 0, Qt.AlignmentFlag.AlignTop)
        self._zone_titre = QWidget(self)
        self._zone_titre.setLayout(ligne_titre)
        ligne_titre.setContentsMargins(0, 0, 0, 0)
        entete.addWidget(self._zone_titre)

        self._zone_renommage = QWidget(self)
        lay_r = QVBoxLayout(self._zone_renommage)
        lay_r.setContentsMargins(0, 0, 0, 0)
        lay_r.setSpacing(6)
        champs = QHBoxLayout()
        champs.setSpacing(6)
        self.champ_titre = QLineEdit(self._zone_renommage)
        self.champ_titre.setObjectName("champRenommage")
        self.champ_titre.setAccessibleName("Titre de la réunion")
        self.champ_titre.setFixedHeight(40)
        self.champ_titre.setMaximumWidth(540)
        self.champ_titre.setStyleSheet(
            f"QLineEdit#champRenommage {{ background: {C.SURFACE}; border: 2px solid {C.ACCENT};"
            f" border-radius: 8px; padding: 0 10px; font-size: 20px; font-weight: 700; color: {C.INK900}; }}")
        self.champ_titre.returnPressed.connect(self.valider_renommage)
        echap = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.champ_titre)
        echap.setContext(Qt.ShortcutContext.WidgetShortcut)
        echap.activated.connect(self.annuler_renommage)
        champs.addWidget(self.champ_titre, 1)
        self.bouton_valider = QPushButton(self._zone_renommage)
        self.bouton_valider.setObjectName("validerRenommage")
        self.bouton_valider.setAccessibleName("Valider le nouveau titre")
        self.bouton_valider.setToolTip("Valider le nouveau titre")
        self.bouton_valider.setFixedSize(40, 40)
        self.bouton_valider.setIcon(icone_svg_teintee(icone_phosphor("check"), "#FFFFFF", 16))
        self.bouton_valider.setStyleSheet(
            f"QPushButton#validerRenommage {{ background: {C.ACCENT}; border: none; border-radius: 8px; padding: 0; }}")
        self.bouton_valider.clicked.connect(self.valider_renommage)
        champs.addWidget(self.bouton_valider)
        self.bouton_annuler = QPushButton(self._zone_renommage)
        self.bouton_annuler.setObjectName("annulerRenommage")
        self.bouton_annuler.setAccessibleName("Annuler")
        self.bouton_annuler.setToolTip("Annuler")
        self.bouton_annuler.setFixedSize(40, 40)
        self.bouton_annuler.setIcon(icone_svg_teintee(icone_phosphor("x"), C.INK600, 14))
        self.bouton_annuler.setStyleSheet(
            f"QPushButton#annulerRenommage {{ background: {C.SURFACE}; border: 1px solid {C.BORDER_CONTROL};"
            f" border-radius: 8px; padding: 0; }}")
        self.bouton_annuler.clicked.connect(self.annuler_renommage)
        champs.addWidget(self.bouton_annuler)
        champs.addStretch(0)
        lay_r.addLayout(champs)
        aide = QLabel("Entrée pour valider, Échap pour annuler. Le dossier de la réunion est "
                      "renommé aussi. Impossible pendant un enregistrement.", self._zone_renommage)
        aide.setWordWrap(True)
        aide.setStyleSheet(f"color: {C.INK600}; font-size: 12px;")
        lay_r.addWidget(aide)
        self._zone_renommage.hide()
        entete.addWidget(self._zone_renommage)

        self._date = QLabel(self)
        self._date.setStyleSheet(f"font-family: '{MONO}'; font-size: 13px; color: {C.INK600};")
        entete.addWidget(self._date)

        self._zone_bluemind = QWidget(self)
        self._lay_bluemind = QHBoxLayout(self._zone_bluemind)
        self._lay_bluemind.setContentsMargins(0, 4, 0, 0)
        self._lay_bluemind.setSpacing(6)
        entete.addWidget(self._zone_bluemind)
        racine.addLayout(entete)

        # Bandeau d'échec (docs/54 §4.8) : au-dessus des actions, tant que non résolu.
        self.bandeau = BandeauEchec(self)
        self.bandeau.hide()
        racine.addWidget(self.bandeau)

        # Barre d'actions
        barre = QHBoxLayout()
        barre.setSpacing(8)
        # Boutons de l'échec, en tête de barre (reconstruits à chaque affichage).
        self._zone_echec = QWidget(self)
        self._lay_echec = QHBoxLayout(self._zone_echec)
        self._lay_echec.setContentsMargins(0, 0, 0, 0)
        self._lay_echec.setSpacing(8)
        self.boutons_echec: list[QPushButton] = []
        barre.addWidget(self._zone_echec)
        self._barre = barre
        self.principale = BoutonScinde("principale", primaire=True, parent=self)
        self.principale.clique.connect(self._sur_principale)
        self.principale.fleche_cliquee.connect(
            lambda: self._ouvrir_menu(self.menu_principale(), self.principale))
        barre.addWidget(self.principale)
        self.en_cours = _indicateur(self)
        barre.addWidget(self.en_cours)
        self.en_attente = _indicateur(self, attente=True)
        barre.addWidget(self.en_attente)
        self.retirer = QPushButton("Retirer de la file", self)
        self.retirer.setObjectName("retirerFile")
        self.retirer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retirer.setFixedHeight(40)
        self.retirer.setStyleSheet(_style_secondaire("retirerFile", (8, 8)))
        self.retirer.clicked.connect(lambda: self.action_demandee.emit(A.RETIRER_DE_LA_FILE, None))
        barre.addWidget(self.retirer)
        self.copie = BoutonScinde("copieTranscription", primaire=False, icone="copy", parent=self)
        self.copie.definir("Copier la transcription", True, "Copier la transcription (texte brut)", True,
                           LIBELLE_FLECHE_COPIE)
        self.copie.clique.connect(lambda: self.action_demandee.emit(A.COPIER_TRANSCRIPTION, None))
        self.copie.fleche_cliquee.connect(lambda: self._ouvrir_menu(self.menu_copie(), self.copie))
        barre.addWidget(self.copie)
        self.locuteurs = QPushButton(self)
        self.locuteurs.setObjectName("boutonLocuteurs")
        self.locuteurs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.locuteurs.setFixedHeight(40)
        self.locuteurs.setIcon(icone_svg_teintee(icone_phosphor("users"), C.INK600, 16))
        self.locuteurs.setStyleSheet(_style_secondaire("boutonLocuteurs", (8, 8)))
        self.locuteurs.clicked.connect(self._sur_locuteurs)
        barre.addWidget(self.locuteurs)
        self.locuteurs_en_cours = _indicateur(self)
        self.locuteurs_en_cours.setText(A.LIBELLE_IDENTIFICATION)
        barre.addWidget(self.locuteurs_en_cours)
        self.dossier = _bouton_icone("folder", "Ouvrir le dossier", self)
        self.dossier.clicked.connect(lambda: self.action_demandee.emit(A.OUVRIR_DOSSIER, None))
        barre.addWidget(self.dossier)
        self.note_file = QLabel(self)
        self.note_file.setStyleSheet(f"color: {C.INK600}; font-size: 13px; padding-left: 4px;")
        barre.addWidget(self.note_file)
        self.toast = QLabel(self)
        self.toast.setStyleSheet(f"color: {C.SUCCESS_INK}; font-size: 13px; padding-left: 4px;")
        self.toast.hide()
        barre.addWidget(self.toast)
        self._timer_toast = QTimer(self)
        self._timer_toast.setSingleShot(True)
        self._timer_toast.timeout.connect(self._fin_toast)
        barre.addStretch(1)
        racine.addLayout(barre)

        # Onglets
        zone_onglets = QWidget(self)
        zone_onglets.setObjectName("zoneOnglets")
        zone_onglets.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        zone_onglets.setStyleSheet(f"QWidget#zoneOnglets {{ border-bottom: 1px solid {C.BORDER}; }}")
        onglets = QHBoxLayout(zone_onglets)
        onglets.setContentsMargins(0, 0, 0, 0)
        onglets.setSpacing(4)
        self.onglet_cr = _Onglet("Compte-rendu", self)
        self.onglet_cr.clicked.connect(lambda: self.choisir_onglet(ONGLET_CR))
        onglets.addWidget(self.onglet_cr)
        self.onglet_tr = _Onglet("Transcription", self)
        self.onglet_tr.clicked.connect(lambda: self.choisir_onglet(ONGLET_TRANSCRIPTION))
        onglets.addWidget(self.onglet_tr)
        onglets.addStretch(1)
        self.regenerer = _lien("Régénérer…", self)
        self.regenerer.clicked.connect(lambda: self._ouvrir_menu(self.menu_regenerer(), self.regenerer))
        onglets.addWidget(self.regenerer, 0, Qt.AlignmentFlag.AlignVCenter)
        self.retranscrire = _lien("Retranscrire", self)
        self.retranscrire.clicked.connect(self._sur_retranscrire)
        onglets.addWidget(self.retranscrire, 0, Qt.AlignmentFlag.AlignVCenter)
        self.renommer_locuteurs = _lien("Renommer les locuteurs", self)
        self.renommer_locuteurs.clicked.connect(
            lambda: self.action_demandee.emit(A.NOMMER_LOCUTEURS, None))
        onglets.addWidget(self.renommer_locuteurs, 0, Qt.AlignmentFlag.AlignVCenter)
        self.editeur = _lien("Ouvrir dans l'éditeur", self)
        self.editeur.clicked.connect(self._sur_editeur)
        onglets.addWidget(self.editeur, 0, Qt.AlignmentFlag.AlignVCenter)
        racine.addWidget(zone_onglets)

        # Aperçu / état vide
        self._pile = QStackedWidget(self)
        self.apercu = QTextBrowser(self)
        self.apercu.setObjectName("apercuPanneau")
        self.apercu.setOpenExternalLinks(True)
        self.apercu.document().setDocumentMargin(18)
        self.apercu.setStyleSheet(
            f"QTextBrowser#apercuPanneau {{ background: {C.SUNKEN}; border: 1px solid {C.BORDER_SOFT};"
            f" border-radius: 10px; padding: 2px 6px; font-size: 14px; color: {C.INK700}; }}")
        self._pile.addWidget(self.apercu)
        self._vide = QWidget(self)
        self._vide.setObjectName("videPanneau")
        self._vide.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._vide.setStyleSheet(
            f"QWidget#videPanneau {{ border: 1px dashed {C.BORDER_CONTROL}; border-radius: 10px; }}")
        lay_vide = QVBoxLayout(self._vide)
        lay_vide.setContentsMargins(24, 40, 24, 40)
        lay_vide.setSpacing(8)
        lay_vide.addStretch(1)
        self.vide_titre = QLabel(self._vide)
        self.vide_titre.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.vide_titre.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {C.INK900}; border: none;")
        lay_vide.addWidget(self.vide_titre)
        self.vide_texte = QLabel(self._vide)
        self.vide_texte.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.vide_texte.setWordWrap(True)
        # Largeur FIXE : un QLabel à retour à la ligne centré sous une largeur maximale
        # calcule mal sa hauteur et se fait rogner (constaté au rendu offscreen).
        self.vide_texte.setFixedWidth(420)
        self.vide_texte.setStyleSheet(f"font-size: 14px; color: {C.INK600}; border: none;")
        lay_vide.addWidget(self.vide_texte, 0, Qt.AlignmentFlag.AlignHCenter)
        lay_vide.addStretch(1)
        self._pile.addWidget(self._vide)
        racine.addWidget(self._pile, 1)

    # ── Affichage ──
    def detail(self) -> DetailReunion | None:
        return self._detail

    def afficher(self, detail: DetailReunion, onglet: str | None = None) -> None:
        """Affiche `detail`. `onglet` choisi par l'appelant au changement de réunion ;
        None (rechargement de la même réunion) garde l'onglet courant."""
        meme_reunion = self._detail is not None and self._detail.chemin == detail.chemin
        if self._detail is not None and not meme_reunion and (
                identite_reunion(self._detail.chemin) != identite_reunion(detail.chemin)):
            self._timer_toast.stop()       # il parlait de la réunion précédente
            self.toast.hide()
        self._detail = detail
        if not meme_reunion and self.renommage_en_cours():
            self.annuler_renommage()
        self._titre.setText(detail.titre)
        self._crayon.setEnabled(detail.renommable)
        self._date.setText(f"{detail.date_longue} · {detail.duree}")
        self._peindre_bluemind(detail)
        self._peindre_barre(detail.barre)
        if onglet is not None:
            self._onglet = onglet
        self.choisir_onglet(self._onglet)

    def _peindre_bluemind(self, detail: DetailReunion) -> None:
        while self._lay_bluemind.count():
            item = self._lay_bluemind.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # Détaché tout de suite : `deleteLater` n'agit qu'au retour à la boucle
                # d'événements, l'ancien widget resterait peint sous le nouveau d'ici là.
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._zone_bluemind.setVisible(
            detail.correspondances is not None or detail.associe or detail.importee)
        if detail.importee:
            self._lay_bluemind.addWidget(self._pastille_import())
        if detail.associe:
            zone = _ZoneCliquable(self._zone_bluemind)
            zone.setObjectName("participantsAssocies")
            zone.setToolTip("Changer l'événement associé")
            zone.setAccessibleName("Changer l'événement associé")
            zone.setStyleSheet(
                f"QPushButton#participantsAssocies {{ background: transparent;"
                f" border: 1px solid transparent; border-radius: 8px; padding: 0; }}"
                f"QPushButton#participantsAssocies:focus {{ border-color: {C.ACCENT}; }}")
            lay = QHBoxLayout(zone)
            lay.setContentsMargins(0, 4, 6, 4)
            lay.setSpacing(6)
            icone = QLabel(zone)
            icone.setPixmap(icone_svg_teintee(icone_phosphor("calendar-check"), C.ACCENT, 15).pixmap(15, 15))
            lay.addWidget(icone)
            noms = list(detail.participants)
            for nom in noms[:_MAX_PUCES_PARTICIPANTS]:
                puce = QLabel(nom, zone)
                puce.setStyleSheet(
                    f"background: {C.DIVIDER}; color: {C.INK700}; border-radius: 10px;"
                    f" padding: 3px 10px; font-size: 12px;")
                lay.addWidget(puce)
            if len(noms) > _MAX_PUCES_PARTICIPANTS:
                reste = QLabel(f"+{len(noms) - _MAX_PUCES_PARTICIPANTS}", zone)
                reste.setStyleSheet(f"color: {C.INK600}; font-size: 12px;")
                lay.addWidget(reste)
            modifier = QLabel("Modifier", zone)
            modifier.setStyleSheet(f"color: {C.ACCENT_INK}; font-size: 12px;")
            lay.addWidget(modifier)
            zone.clique.connect(self.association_demandee)
            self._lay_bluemind.addWidget(zone)
        elif detail.correspondances is not None:
            # Visible dès que BlueMind est configuré, même à 0 correspondance : la
            # feuille gère « aucun événement » et « Voir toute la journée » (§4.6).
            zone = _ZoneCliquable(self._zone_bluemind)
            zone.setObjectName("boutonAssocier")
            zone.setAccessibleName("Associer à un événement BlueMind")
            zone.setFixedHeight(30)
            # Bordure PLEINE, pas les pointillés de la maquette : rendus par Qt, ils
            # faisaient un contour tremblé, « bizarre » au test réel du 2026-11-28.
            zone.setStyleSheet(
                f"QPushButton#boutonAssocier {{ background: {C.SURFACE}; border: 1px solid {C.BORDER_CONTROL};"
                f" border-radius: 15px; padding: 0; }}"
                f"QPushButton#boutonAssocier:hover {{ border-color: {C.ACCENT}; }}"
                f"QPushButton#boutonAssocier:focus {{ border: 1px solid {C.ACCENT}; }}")
            lay = QHBoxLayout(zone)
            lay.setContentsMargins(10, 0, 12, 0)
            lay.setSpacing(6)
            icone = QLabel(zone)
            icone.setPixmap(icone_svg_teintee(icone_phosphor("calendar-plus"), C.ACCENT_INK, 14).pixmap(14, 14))
            lay.addWidget(icone)
            texte = QLabel("Associer à un événement BlueMind", zone)
            texte.setStyleSheet(f"color: {C.ACCENT_INK}; font-size: 13px; border: none;")
            lay.addWidget(texte)
            n = detail.correspondances
            if n:
                compte = QLabel(f"· {n} correspond" + ("ent" if n > 1 else ""), zone)
                compte.setObjectName("compteCorrespondances")
                compte.setStyleSheet(f"color: {C.INK600}; font-size: 12px; border: none;")
                lay.addWidget(compte)
            zone.clique.connect(self.association_demandee)
            self._lay_bluemind.addWidget(zone)
        self._lay_bluemind.addStretch(1)

    def _pastille_import(self) -> QFrame:
        """« Audio importé » : une information, pas un bouton."""
        pastille = QFrame(self._zone_bluemind)
        pastille.setObjectName("pastilleImport")
        pastille.setFixedHeight(30)
        pastille.setStyleSheet(
            f"QFrame#pastilleImport {{ background: {C.DIVIDER}; border: none; border-radius: 15px; }}")
        lay = QHBoxLayout(pastille)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(6)
        icone = QLabel(pastille)
        icone.setPixmap(icone_svg_teintee(
            icone_phosphor("download-simple"), C.INK600, 14).pixmap(14, 14))
        lay.addWidget(icone)
        texte = QLabel("Audio importé", pastille)
        texte.setStyleSheet(f"color: {C.INK700}; font-size: 13px; background: transparent;")
        lay.addWidget(texte)
        return pastille

    def _peindre_echec(self, barre: A.BarreActions) -> None:
        self.bandeau.setVisible(barre.bandeau is not None)
        if barre.bandeau is not None:
            self.bandeau.definir(barre.bandeau)
        for bouton in self.boutons_echec:
            bouton.hide()
            bouton.setParent(None)
            bouton.deleteLater()
        self.boutons_echec = []
        for spec in barre.echec:
            bouton = _bouton_echec(spec, self._zone_echec)
            bouton.clicked.connect(lambda _=False, c=spec.cle: self.action_demandee.emit(c, None))
            self._lay_echec.addWidget(bouton)
            self.boutons_echec.append(bouton)
        self._zone_echec.setVisible(bool(barre.echec))
        # Avant l'action principale quand ils la remplacent ; après elle quand elle
        # reste (« Copier le CR » d'une réunion qui a déjà son CR).
        self._barre.removeWidget(self._zone_echec)
        pos = self._barre.indexOf(self.principale)
        self._barre.insertWidget(pos + 1 if barre.principale is not None else pos,
                                 self._zone_echec)

    def _peindre_barre(self, barre: A.BarreActions) -> None:
        self._peindre_echec(barre)
        self.corbeille.setToolTip("Supprimer la réunion" + (
            f" ({barre.raccourci_supprimer})" if barre.raccourci_supprimer else ""))
        p = barre.principale
        self.principale.setVisible(p is not None)
        if p is not None:
            # « Copier le CR ▾ » : la flèche choisit un FORMAT, comme celle de la
            # transcription ; « Générer le CR ▾ » : un modèle de CR.
            copie = p.cle in (A.COPIER_CR_RICHE, A.COPIER_CR_TEXTE, A.COPIER_CR_MARKDOWN)
            self.principale.definir(p.libelle, p.actif, p.tooltip, bool(p.variantes),
                                    LIBELLE_FLECHE_COPIE if copie else LIBELLE_FLECHE_VARIANTE)
        self.en_cours.setVisible(barre.en_cours is not None)
        if barre.en_cours:
            self.en_cours.setText(barre.en_cours)
        self.en_attente.setVisible(barre.attente is not None)
        self.en_attente.setText(barre.attente or "")
        self.retirer.setVisible(barre.retirer)
        self.note_file.setText(barre.note)
        self.note_file.setVisible(bool(barre.note) and self.toast.isHidden())
        self.copie.setVisible(barre.copier_transcription)
        self.locuteurs.setVisible(barre.locuteurs is not None)
        if barre.locuteurs is not None:
            self.locuteurs.setText(barre.locuteurs.libelle)
        self.locuteurs_en_cours.setVisible(barre.locuteurs_en_cours)

    def choisir_onglet(self, onglet: str) -> None:
        self._onglet = onglet
        d = self._detail
        self.onglet_cr.setChecked(onglet == ONGLET_CR)
        self.onglet_tr.setChecked(onglet == ONGLET_TRANSCRIPTION)
        if d is None:
            return
        self.onglet_cr.definir_disponible(d.texte_cr is not None)
        self.onglet_tr.definir_disponible(d.texte_transcription is not None)
        self.regenerer.setVisible(onglet == ONGLET_CR and d.texte_cr is not None and d.regenerer)
        self.regenerer.setEnabled(not d.job_ici)
        self.regenerer.setToolTip(A.TOOLTIP_JOB_ICI if d.job_ici else "")
        r = d.barre.retranscrire
        sur_tr = onglet == ONGLET_TRANSCRIPTION
        self.retranscrire.setVisible(sur_tr and r is not None)
        if r is not None:
            self.retranscrire.setText(r.libelle)
            self.retranscrire.setEnabled(r.actif)
            if d.job_ici:
                self.retranscrire.setToolTip(A.TOOLTIP_JOB_ICI)
            elif not r.actif:
                self.retranscrire.setToolTip("L'audio de cette réunion a été supprimé.")
            else:
                self.retranscrire.setToolTip(f"Retranscrire l'audio ({r.raccourci})" if r.raccourci else "")
        self.renommer_locuteurs.setVisible(sur_tr and d.barre.renommer_locuteurs)
        if onglet == ONGLET_CR:
            texte, fichier = d.texte_cr, d.fichier_cr
        else:
            texte, fichier = d.texte_transcription, d.fichier_transcription
        self.editeur.setVisible(texte is not None and fichier is not None)
        if texte is not None:
            if onglet == ONGLET_CR:
                self.apercu.setHtml(convertir(texte))
            elif d.importee:
                self.apercu.setHtml(apercu_import(texte))
            else:
                self.apercu.setPlainText(texte)
            self._pile.setCurrentWidget(self.apercu)
        else:
            titre, corps = textes_vides(d, onglet)
            self.vide_titre.setText(titre)
            self.vide_texte.setText(corps)
            # Hauteur posée à la main : aligné dans son layout, un QLabel à retour à la
            # ligne reçoit sa hauteur d'une seule ligne et se fait rogner.
            self.vide_texte.setFixedHeight(self.vide_texte.heightForWidth(420))
            self._pile.setCurrentWidget(self._vide)

    def onglet(self) -> str:
        return self._onglet

    def afficher_toast(self, texte: str) -> None:
        self.toast.setText(f"✓  {texte}")
        self.toast.show()
        self.note_file.hide()          # les deux ne tiennent pas côte à côte
        self._timer_toast.start(_DUREE_TOAST_MS)

    def _fin_toast(self) -> None:
        self.toast.hide()
        self.note_file.setVisible(bool(self.note_file.text()))

    # ── Menus (construits à la demande, à partir du détail courant) ──
    def _ouvrir_menu(self, menu, ancre: QWidget) -> None:
        if menu is None:
            return
        menu.exec(ancre.mapToGlobal(QPoint(0, ancre.height() + 6)))

    def menu_principale(self):
        p = self._detail.barre.principale if self._detail else None
        if p is None or not p.variantes:
            return None
        return construire_menu([
            LigneMenu(v.libelle, lambda v=v: self.action_demandee.emit(v.cle, v.argument), note=v.note)
            for v in p.variantes], self)

    def menu_copie(self):
        return construire_menu([
            LigneMenu("Texte", lambda: self.action_demandee.emit(A.COPIER_TRANSCRIPTION, None),
                      note="à coller n'importe où"),
            LigneMenu("Fichier transcription.md", lambda: self.action_demandee.emit(A.COPIER_FICHIER, None),
                      note=_NOTE_FICHIER),
        ], self)

    def menu_regenerer(self):
        if self._detail is None or not self._detail.prompts or self._detail.job_ici:
            return None
        return construire_menu([
            LigneMenu(titre or "Sans titre",
                      lambda c=(None if actif else contenu): self.action_demandee.emit(A.GENERER_CR, c),
                      note="par défaut" if actif else "")
            for titre, contenu, actif in self._detail.prompts], self)

    # ── Clics ──
    def _sur_principale(self) -> None:
        p = self._detail.barre.principale if self._detail else None
        if p is not None and p.actif:
            self.action_demandee.emit(p.cle, p.argument)

    def _sur_locuteurs(self) -> None:
        b = self._detail.barre.locuteurs if self._detail else None
        if b is not None:
            self.action_demandee.emit(b.cle, None)

    def _sur_retranscrire(self) -> None:
        r = self._detail.barre.retranscrire if self._detail else None
        if r is not None and r.actif:
            self.action_demandee.emit(r.cle, None)

    def _sur_editeur(self) -> None:
        d = self._detail
        if d is None:
            return
        fichier = d.fichier_cr if self._onglet == ONGLET_CR else d.fichier_transcription
        if fichier is not None:
            self.ouverture_demandee.emit(fichier)

    # ── Renommage en place (docs/54 §4.7) ──
    def renommage_en_cours(self) -> bool:
        return not self._zone_renommage.isHidden()

    def commencer_renommage(self) -> None:
        if self._detail is None or not self._detail.renommable:
            return
        self.champ_titre.setText(self._detail.titre)
        self._zone_titre.hide()
        self._zone_renommage.show()
        self.champ_titre.setFocus()
        self.champ_titre.selectAll()

    def annuler_renommage(self) -> None:
        self._zone_renommage.hide()
        self._zone_titre.show()

    def valider_renommage(self) -> None:
        if not self.renommage_en_cours():
            return
        nouveau = self.champ_titre.text().strip()
        self.annuler_renommage()
        if self._detail is not None and nouveau and nouveau != self._detail.titre:
            self.renommage_demande.emit(nouveau)


def textes_vides(d: DetailReunion, onglet: str) -> tuple[str, str]:
    """Titre et texte de l'état vide de l'aperçu (libellés de la maquette)."""
    if d.vide_attente is not None:
        return d.vide_attente
    if onglet == ONGLET_CR:
        if d.etat is HistoryState.CR_EN_COURS:
            return ("Le compte-rendu arrive",
                    "Mistral rédige le CR. Vous pouvez renommer ou associer la réunion pendant ce temps.")
        if d.texte_transcription is not None:
            p = d.barre.principale
            if p is not None and p.cle == A.GENERER_CR and p.variantes:
                return ("Pas encore de compte-rendu",
                        "Générez-le avec le bouton ci-dessus : le modèle par défaut est "
                        "utilisé, la flèche permet d'en choisir un autre.")
            # Pas de flèche (un seul modèle, pas de clé, job en cours) : ne pas en
            # promettre une.
            return ("Pas encore de compte-rendu",
                    "Générez-le avec le bouton « Générer le CR » ci-dessus.")
        return ("Pas encore de compte-rendu", "Transcrivez d'abord la réunion.")
    if d.etat is HistoryState.TRANSCRIPTION_EN_COURS:
        return ("Transcription en cours…",
                "Le texte s'affichera ici à la fin. Vous pouvez renommer, associer ou travailler "
                "sur une autre réunion pendant ce temps.")
    if d.local:
        return ("Pas encore de transcription",
                "L'audio de la réunion est conservé. « Transcrire » la lance sur cet ordinateur, "
                "puis vous pourrez générer le CR.")
    return ("Pas encore de transcription",
            "L'audio de la réunion est conservé. « Transcrire » l'envoie à Mistral, "
            "puis vous pourrez générer le CR.")

