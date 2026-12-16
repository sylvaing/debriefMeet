"""Panneau de la réunion en cours d'enregistrement (docs/54 §4.5, chantier 8).

Affiché à droite quand la ligne « En cours » est sélectionnée (elle l'est d'office au
démarrage) : titre, participants si la réunion a été associée automatiquement depuis
l'agenda, **bandeau chrono** (grand chrono + « Arrêter »), **deux vu-mètres** *Mon
micro* / *Son de la visio*, et le rappel « L'enregistrement continue, même fenêtre
fermée ».

Comme `PanneauReunion`, il **affiche** et **signale** : `ReunionView` lui pousse un
`DetailEnregistrement`, le chrono (`definir_secondes`) et la source des niveaux
(`definir_source_niveaux`, en pratique `OrchestrateurReunion.niveaux`) ; « Arrêter »
émet `arret_demande`. La source est lue par un `QTimer` du thread UI, actif seulement
quand le panneau est visible — jamais par la capture (cf. `core/niveaux.py`).

Renommer et changer d'événement sont **inactifs** pendant l'enregistrement : le titre
appliqué renomme le dossier (handles audio ouverts — WinError 32, docs/43 §6.3) et
l'association réécrit `transcription.md` ; aucun mécanisme de titre « appliqué à
l'arrêt » n'existait (chantier 8, docs/54 §10).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core.niveaux import NiveauxPistes
from debrief_meet.ui.barre_haut import _icone_forme
from debrief_meet.ui.dates_fr import date_longue, formater_chrono_long
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.theme import C, MONO, color
from debrief_meet.ui.vu_metre import VuMetre

LIBELLE_ARRETER = "Arrêter"
LIBELLE_EN_COURS = "Enregistrement en cours"
LIBELLE_PISTES = "Micro et son de la visio capturés séparément"
LIBELLE_MICRO_SEUL = "Micro seul — le son de la visio n'est pas capturé"
LIBELLE_VISIO_SEULE = "Son de la visio seul — micro indisponible"
LIBELLE_MICRO = "Mon micro"
LIBELLE_VISIO = "Son de la visio"
SOUS_TITRE_VISIO = "Sortie système"
SOUS_TITRE_INDISPONIBLE = "Indisponible"
RAPPEL_TITRE = "L'enregistrement continue, même fenêtre fermée"
ASSOCIE_AUTO = "— associé automatiquement depuis l'agenda ·"
INFOBULLE_RENOMMER = "Renommage possible à l'arrêt de l'enregistrement"
INFOBULLE_MODIFIER = "L'événement associé se change à l'arrêt de l'enregistrement"

#: ~12 lectures/s : assez pour un vu-mètre vivant, négligeable pour le thread UI.
INTERVALLE_NIVEAUX_MS = 80

CEDE_TITRE = "Cette réunion est enregistrée en audio seul"
CEDE_TEXTE = ("L'ordinateur transcrit déjà d'autres réunions. Celle-ci rejoindra la file toute "
              "seule à l'arrêt.")

_MAX_PUCES = 8


@dataclass(frozen=True)
class DetailEnregistrement:
    titre: str
    debut: datetime | None
    participants: tuple[str, ...] = ()
    associe: bool = False
    #: Action que le panneau proposera à l'arrêt (« Générer le CR », « Transcrire »).
    action_apres: str = "Générer le CR"
    #: Enregistrée en audio seul parce que l'ordinateur transcrit déjà d'autres réunions.
    direct_cede: bool = False


def rappel_sous_titre(action_apres: str) -> str:
    debut = "À l'arrêt, la réunion rejoint la liste avec son audio."
    if not action_apres:
        return debut
    return f"{debut} Le panneau proposera alors « {action_apres} »."



class _PointRec(QWidget):
    """Point rouge sur halo (Ø 18), comme la ligne « En cours » de la liste."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(18, 18)

    def paintEvent(self, _event) -> None:  # noqa: N802 — override Qt
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color(C.REC_HALO))
        p.drawEllipse(1, 1, 16, 16)
        p.setBrush(color(C.REC))
        p.drawEllipse(4.5, 4.5, 9, 9)
        p.end()


class CartePiste(QFrame):
    """« Mon micro » / « Son de la visio » : libellé, source à droite, vu-mètre."""

    def __init__(self, libelle: str, sous_titre: str, nom: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(nom)
        self.setStyleSheet(
            f"QFrame#{nom} {{ background: {C.SURFACE}; border: 1px solid {C.BORDER};"
            f" border-radius: 12px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)
        haut = QHBoxLayout()
        haut.setSpacing(8)
        self.libelle = QLabel(libelle, self)
        self.libelle.setStyleSheet(f"font-weight: 600; font-size: 14px; color: {C.INK900}; border: none;")
        haut.addWidget(self.libelle)
        haut.addStretch(1)
        self.sous_titre = QLabel(sous_titre, self)
        self.sous_titre.setStyleSheet(f"font-size: 12px; color: {C.INK600}; border: none;")
        haut.addWidget(self.sous_titre)
        lay.addLayout(haut)
        self.vu_metre = VuMetre(self)
        lay.addWidget(self.vu_metre, 0, Qt.AlignmentFlag.AlignLeft)


class PanneauEnregistrement(QWidget):
    arret_demande = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._detail: DetailEnregistrement | None = None
        self._secondes = 0
        self._source: Callable[[], NiveauxPistes | None] | None = None
        self.modifier: QLabel | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(INTERVALLE_NIVEAUX_MS)
        self._timer.timeout.connect(self.lire_niveaux)
        self._construire()

    # ── Construction ──
    def _construire(self) -> None:
        racine = QVBoxLayout(self)
        racine.setContentsMargins(36, 28, 36, 28)
        racine.setSpacing(24)

        entete = QVBoxLayout()
        entete.setSpacing(8)
        ligne_titre = QHBoxLayout()
        ligne_titre.setSpacing(8)
        self.titre = QLabel(self)
        self.titre.setWordWrap(True)
        self.titre.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {C.INK900};")
        ligne_titre.addWidget(self.titre, 0)
        # Crayon de la maquette, inactif : renommer pendant l'enregistrement renommerait
        # le dossier sous les handles audio ouverts (docs/43 §6.3).
        self.crayon = QToolButton(self)
        self.crayon.setObjectName("crayonEnregistrement")
        self.crayon.setAccessibleName("Renommer la réunion")
        self.crayon.setToolTip(INFOBULLE_RENOMMER)
        self.crayon.setIcon(icone_svg_teintee(icone_phosphor("pencil-simple"), C.INK300, 16))
        self.crayon.setIconSize(QSize(16, 16))
        self.crayon.setFixedSize(32, 32)
        self.crayon.setEnabled(False)
        self.crayon.setStyleSheet("QToolButton#crayonEnregistrement { border: none; background: transparent; }")
        ligne_titre.addWidget(self.crayon, 0, Qt.AlignmentFlag.AlignVCenter)
        ligne_titre.addStretch(1)
        entete.addLayout(ligne_titre)

        self.date = QLabel(self)
        self.date.setStyleSheet(f"font-family: '{MONO}'; font-size: 13px; color: {C.INK600};")
        entete.addWidget(self.date)

        self.zone_participants = QWidget(self)
        self._lay_participants = QHBoxLayout(self.zone_participants)
        self._lay_participants.setContentsMargins(0, 4, 0, 0)
        self._lay_participants.setSpacing(6)
        entete.addWidget(self.zone_participants)
        racine.addLayout(entete)

        # Bandeau chrono
        self.bandeau = QFrame(self)
        self.bandeau.setObjectName("bandeauChrono")
        self.bandeau.setStyleSheet(
            f"QFrame#bandeauChrono {{ background: {C.REC_BANDEAU_BG}; border: 1px solid {C.REC_HALO};"
            f" border-radius: 12px; }}")
        lay_b = QHBoxLayout(self.bandeau)
        lay_b.setContentsMargins(24, 20, 24, 20)
        lay_b.setSpacing(20)
        lay_b.addWidget(_PointRec(self.bandeau), 0, Qt.AlignmentFlag.AlignVCenter)
        self.chrono = QLabel("00:00:00", self.bandeau)
        self.chrono.setObjectName("chronoEnregistrement")
        self.chrono.setStyleSheet(
            f"QLabel#chronoEnregistrement {{ font-family: '{MONO}'; font-size: 44px; font-weight: 500;"
            f" color: {C.INK900}; border: none; background: transparent; }}")
        lay_b.addWidget(self.chrono, 0, Qt.AlignmentFlag.AlignVCenter)
        textes = QVBoxLayout()
        textes.setSpacing(2)
        en_cours = QLabel(LIBELLE_EN_COURS, self.bandeau)
        en_cours.setStyleSheet(f"font-weight: 600; font-size: 14px; color: {C.DANGER}; border: none; background: transparent;")
        textes.addWidget(en_cours)
        self.libelle_pistes = QLabel(LIBELLE_PISTES, self.bandeau)
        self.libelle_pistes.setWordWrap(True)
        self.libelle_pistes.setStyleSheet(f"font-size: 13px; color: {C.INK600}; border: none; background: transparent;")
        textes.addWidget(self.libelle_pistes)
        lay_b.addLayout(textes, 1)
        self.bouton_arreter = QPushButton(f" {LIBELLE_ARRETER}", self.bandeau)
        self.bouton_arreter.setObjectName("arreterBandeau")
        self.bouton_arreter.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bouton_arreter.setIcon(_icone_forme("carre", 12))
        self.bouton_arreter.setIconSize(QSize(12, 12))
        self.bouton_arreter.setFixedHeight(40)
        self.bouton_arreter.setStyleSheet(
            f"QPushButton#arreterBandeau {{ background: {C.REC_BOUTON}; color: #FFFFFF; border: none;"
            f" border-radius: 8px; padding: 0 16px; font-size: 14px; font-weight: 600; }}"
            f"QPushButton#arreterBandeau:disabled {{ background: {C.REC_BOUTON}; color: #FFFFFF; }}")
        self.bouton_arreter.clicked.connect(self._sur_arreter)
        lay_b.addWidget(self.bouton_arreter, 0, Qt.AlignmentFlag.AlignVCenter)
        racine.addWidget(self.bandeau)

        self.encart_cede = QFrame(self)
        self.encart_cede.setObjectName("encartCede")
        self.encart_cede.setStyleSheet(
            f"QFrame#encartCede {{ background: {C.WARN_BG}; border: 1px solid {C.WARN_BORDER};"
            f" border-radius: 10px; }}")
        lay_c = QVBoxLayout(self.encart_cede)
        lay_c.setContentsMargins(16, 12, 16, 12)
        lay_c.setSpacing(2)
        for texte, graisse in ((CEDE_TITRE, 600), (CEDE_TEXTE, 400)):
            lab = QLabel(texte, self.encart_cede)
            lab.setWordWrap(True)
            lab.setStyleSheet(f"font-size: 14px; font-weight: {graisse}; color: {C.WARN_INK};"
                              " border: none; background: transparent;")
            lay_c.addWidget(lab)
        self.encart_cede.hide()
        racine.addWidget(self.encart_cede)

        # Vu-mètres
        grille = QGridLayout()
        grille.setHorizontalSpacing(16)
        grille.setContentsMargins(0, 0, 0, 0)
        self.carte_micro = CartePiste(LIBELLE_MICRO, "", "carteMicro", self)
        self.carte_visio = CartePiste(LIBELLE_VISIO, SOUS_TITRE_VISIO, "carteVisio", self)
        grille.addWidget(self.carte_micro, 0, 0)
        grille.addWidget(self.carte_visio, 0, 1)
        grille.setColumnStretch(0, 1)
        grille.setColumnStretch(1, 1)
        racine.addLayout(grille)

        # Rappel
        self.rappel = QFrame(self)
        self.rappel.setObjectName("rappelEnregistrement")
        self.rappel.setStyleSheet(
            f"QFrame#rappelEnregistrement {{ border: 1px dashed {C.BORDER_CONTROL}; border-radius: 12px;"
            f" background: transparent; }}")
        self.rappel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        lay_r = QVBoxLayout(self.rappel)
        lay_r.setContentsMargins(24, 32, 24, 32)
        lay_r.setSpacing(8)
        lay_r.addStretch(1)
        titre_rappel = QLabel(RAPPEL_TITRE, self.rappel)
        titre_rappel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        titre_rappel.setStyleSheet(f"font-weight: 600; font-size: 14px; color: {C.INK900}; border: none;")
        lay_r.addWidget(titre_rappel)
        self.rappel_detail = QLabel(rappel_sous_titre("Générer le CR"), self.rappel)
        self.rappel_detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rappel_detail.setWordWrap(True)
        # Largeur FIXE (max-width de la maquette) : un label à retour à la ligne posé
        # avec un alignement dans le layout ne reçoit pas la hauteur de ses lignes.
        self.rappel_detail.setFixedWidth(460)
        self.rappel_detail.setStyleSheet(f"font-size: 14px; color: {C.INK600}; border: none;")
        centre = QHBoxLayout()
        centre.addStretch(1)
        centre.addWidget(self.rappel_detail)
        centre.addStretch(1)
        lay_r.addLayout(centre)
        lay_r.addStretch(1)
        racine.addWidget(self.rappel, 1)

    # ── Données ──
    def afficher(self, detail: DetailEnregistrement) -> None:
        self._detail = detail
        self.titre.setText(detail.titre)
        self.rappel_detail.setText(rappel_sous_titre(detail.action_apres))
        self._peindre_participants(detail)
        self.encart_cede.setVisible(detail.direct_cede)
        self.bouton_arreter.setEnabled(True)
        self.bouton_arreter.setText(f" {LIBELLE_ARRETER}")
        self._peindre_chrono()

    def detail(self) -> DetailEnregistrement | None:
        return self._detail

    def definir_secondes(self, secondes: int) -> None:
        self._secondes = max(0, int(secondes))
        self._peindre_chrono()

    def _peindre_chrono(self) -> None:
        chrono = formater_chrono_long(self._secondes)
        self.chrono.setText(chrono)
        debut = self._detail.debut if self._detail is not None else None
        self.date.setText(f"{date_longue(debut)} · {chrono}" if debut is not None else chrono)

    def _peindre_participants(self, detail: DetailEnregistrement) -> None:
        while self._lay_participants.count():
            item = self._lay_participants.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.modifier = None
        self.zone_participants.setVisible(detail.associe)
        if not detail.associe:
            return
        icone = QLabel(self.zone_participants)
        icone.setPixmap(icone_svg_teintee(icone_phosphor("calendar-check"), C.ACCENT, 15).pixmap(15, 15))
        self._lay_participants.addWidget(icone)
        noms = list(detail.participants)
        for nom in noms[:_MAX_PUCES]:
            puce = QLabel(nom, self.zone_participants)
            puce.setStyleSheet(
                f"background: {C.DIVIDER}; color: {C.INK700}; border-radius: 10px;"
                f" padding: 3px 10px; font-size: 12px;")
            self._lay_participants.addWidget(puce)
        if len(noms) > _MAX_PUCES:
            reste = QLabel(f"+{len(noms) - _MAX_PUCES}", self.zone_participants)
            reste.setStyleSheet(f"color: {C.INK600}; font-size: 12px;")
            self._lay_participants.addWidget(reste)
        mention = QLabel(ASSOCIE_AUTO, self.zone_participants)
        mention.setStyleSheet(f"color: {C.INK600}; font-size: 12px;")
        self._lay_participants.addWidget(mention)
        # « Modifier » de la maquette, inactif tant que l'enregistrement tourne
        # (l'association réécrit `transcription.md` et peut renommer le dossier).
        self.modifier = QLabel("Modifier", self.zone_participants)
        self.modifier.setObjectName("modifierAssociation")
        self.modifier.setEnabled(False)
        self.modifier.setToolTip(INFOBULLE_MODIFIER)
        self.modifier.setStyleSheet(f"QLabel#modifierAssociation {{ color: {C.INK300}; font-size: 12px; }}")
        self._lay_participants.addWidget(self.modifier)
        self._lay_participants.addStretch(1)

    # ── Niveaux ──
    def definir_source_niveaux(self, source: Callable[[], NiveauxPistes | None] | None) -> None:
        self._source = source
        self._synchroniser_timer()

    def suivi_actif(self) -> bool:
        return self._timer.isActive()

    def lire_niveaux(self) -> None:
        """Une lecture de la source → les deux vu-mètres. Hors enregistrement (source
        absente ou qui rend None), les barres retombent comme sans signal."""
        niveaux = None
        if self._source is not None:
            try:
                niveaux = self._source()
            except Exception:
                niveaux = None
        if niveaux is None:
            self.carte_micro.vu_metre.pousser(0.0)
            self.carte_visio.vu_metre.pousser(0.0)
            return
        self.carte_micro.vu_metre.pousser(niveaux.micro)
        self.carte_visio.vu_metre.pousser(niveaux.systeme)
        self.carte_micro.sous_titre.setText(
            SOUS_TITRE_INDISPONIBLE if niveaux.micro is None else (niveaux.nom_micro or ""))
        self.carte_visio.sous_titre.setText(
            SOUS_TITRE_INDISPONIBLE if niveaux.systeme is None else SOUS_TITRE_VISIO)
        self.libelle_pistes.setText(
            LIBELLE_MICRO_SEUL if niveaux.systeme is None and niveaux.micro is not None
            else LIBELLE_VISIO_SEULE if niveaux.micro is None and niveaux.systeme is not None
            else LIBELLE_PISTES)

    def reinitialiser_niveaux(self) -> None:
        self.carte_micro.vu_metre.reinitialiser()
        self.carte_visio.vu_metre.reinitialiser()

    def _synchroniser_timer(self) -> None:
        if self._source is not None and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802 — override Qt
        super().showEvent(event)
        self._synchroniser_timer()

    def hideEvent(self, event) -> None:  # noqa: N802 — override Qt
        super().hideEvent(event)
        self._timer.stop()

    # ── Arrêt ──
    def restaurer_bouton(self) -> None:
        """L'arrêt a été refusé (aucune bascule) : « Arrêter » redevient cliquable."""
        self.bouton_arreter.setEnabled(True)
        self.bouton_arreter.setText(f" {LIBELLE_ARRETER}")

    def _sur_arreter(self) -> None:
        """Retour visuel immédiat (l'arrêt est synchrone sur le thread UI : finalisation
        audio, ffmpeg…), comme le bouton de la barre du haut."""
        self.bouton_arreter.setEnabled(False)
        self.bouton_arreter.setText(" Arrêt…")
        self.bouton_arreter.repaint()
        self.arret_demande.emit()
