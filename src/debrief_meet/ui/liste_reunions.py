"""Volet gauche de la fenêtre (docs/54 §4.2) : filtres en puces, groupes par période,
lignes **sans aucun bouton**.

- `ProxyReunions` : recherche sur le titre + filtre (Toutes / Sans CR / À associer).
- `DelegueLigneReunion` : peint une ligne (icône, titre, `date · durée`, calendrier si
  associée, pastille d'état) et, au-dessus de la PREMIÈRE ligne de chaque groupe,
  l'en-tête du groupe. L'en-tête vit dans la ligne plutôt que dans une ligne de modèle
  à part : la sélection, les raccourcis et les index du proxy restent ceux des
  réunions, sans ligne fantôme à sauter partout.
- `VueListeReunions` : un clic sur la zone d'en-tête ne sélectionne rien.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QModelIndex, QRect, QRectF, QSize, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListView,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.bandeau_file import BandeauFile
from debrief_meet.ui.capture_model import (
    ICONE_REUNION,
    ROLE_GROUPE,
    ROLE_LIGNE,
    CaptureModel,
    etat_affiche_ligne,
    nom_icone_job,
)
from debrief_meet.ui.dates_fr import GROUPE_EN_COURS
from debrief_meet.ui.etats_vides import MessageListeVide, VoletAucuneReunion
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.status_pill import badge_pour_etat
from debrief_meet.ui.theme import C, SANS, color

FILTRE_TOUTES = "toutes"
FILTRE_SANS_CR = "sans_cr"
FILTRE_NON_ASSOCIEES = "non_associees"
_LIBELLES_FILTRES = (
    (FILTRE_TOUTES, "Toutes"),
    (FILTRE_SANS_CR, "Sans CR"),
    # « À associer » et non « Non associées » (maquette) : avec des compteurs à 3
    # chiffres, la 3ᵉ puce sortait du volet (test réel du 2026-11-29).
    (FILTRE_NON_ASSOCIEES, "À associer"),
)
_INFOBULLES_FILTRES = {
    FILTRE_SANS_CR: "Réunions qui n'ont pas encore de compte-rendu",
    FILTRE_NON_ASSOCIEES: "Réunions qui ne sont reliées à aucun événement BlueMind",
}

LARGEUR_VOLET = 372
_MARGE_X = 20
_H_LIGNE = 58
_H_ENTETE = 34
_TAILLE_ICONE = 20
_GAP = 12


def passe_filtre(ligne, filtre: str) -> bool:
    """La ligne apparaît-elle sous ce filtre ? La ligne « en cours » toujours : c'est
    l'enregistrement, pas une réunion à trier."""
    if ligne.en_cours or filtre == FILTRE_TOUTES:
        return True
    if filtre == FILTRE_SANS_CR:
        # Un échec non résolu est « à reprendre », même sur une réunion qui a déjà un
        # CR (régénération ratée) : il doit sortir sous ce filtre (docs/54 §4.8).
        return not ligne.cr_disponible or getattr(ligne, "echec", None) is not None
    if filtre == FILTRE_NON_ASSOCIEES:
        return not ligne.associe
    return True


def compter(lignes, filtre: str) -> int:
    return sum(1 for ligne in lignes if not ligne.en_cours and passe_filtre(ligne, filtre))


def _police(px: float, poids: QFont.Weight = QFont.Weight.Normal) -> QFont:
    police = QFont(SANS)
    police.setPixelSize(round(px))
    police.setWeight(poids)
    return police


class ProxyReunions(QSortFilterProxyModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._texte = ""
        self._texte_saisi = ""
        self._filtre = FILTRE_TOUTES

    def definir_texte(self, texte: str) -> None:
        self._texte_saisi = texte.strip()
        self._texte = self._texte_saisi.casefold()
        self.invalidateFilter()

    def texte(self) -> str:
        """La recherche telle que saisie (sans les espaces autour)."""
        return self._texte_saisi

    def definir_filtre(self, filtre: str) -> None:
        self._filtre = filtre
        self.invalidateFilter()

    def filtre(self) -> str:
        return self._filtre

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:  # noqa: N802
        source: CaptureModel = self.sourceModel()
        ligne = source.info_ligne(row)
        if ligne is None:
            return False
        if ligne.en_cours:
            return True
        if self._texte and self._texte not in ligne.titre_affiche.casefold():
            return False
        return passe_filtre(ligne, self._filtre)


def _premiere_du_groupe(index: QModelIndex) -> bool:
    if index.row() == 0:
        return True
    precedent = index.siblingAtRow(index.row() - 1)
    return precedent.data(ROLE_GROUPE) != index.data(ROLE_GROUPE)


def _taille_groupe(index: QModelIndex) -> int:
    modele = index.model()
    groupe = index.data(ROLE_GROUPE)
    n, row = 0, index.row()
    while row < modele.rowCount() and modele.index(row, 0).data(ROLE_GROUPE) == groupe:
        n += 1
        row += 1
    return n


class DelegueLigneReunion(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        hauteur = _H_LIGNE + (_H_ENTETE if _premiere_du_groupe(index) else 0)
        return QSize(option.rect.width() or LARGEUR_VOLET, hauteur)

    @staticmethod
    def hauteur_entete(index: QModelIndex) -> int:
        return _H_ENTETE if _premiere_du_groupe(index) else 0

    def paint(self, painter: QPainter, option, index) -> None:
        ligne = index.data(ROLE_LIGNE)
        if ligne is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRect(option.rect)
        if _premiere_du_groupe(index):
            entete = QRect(rect.left(), rect.top(), rect.width(), _H_ENTETE)
            self._peindre_entete(painter, entete, index)
            rect.setTop(rect.top() + _H_ENTETE)
        self._peindre_ligne(painter, rect, option, ligne, index)
        painter.restore()

    def _peindre_entete(self, painter: QPainter, rect: QRect, index: QModelIndex) -> None:
        police = _police(11, QFont.Weight.DemiBold)
        police.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106)
        painter.setFont(police)
        painter.setPen(color(C.INK600))
        zone = rect.adjusted(_MARGE_X, 12, -_MARGE_X, -6)
        painter.drawText(zone, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                         str(index.data(ROLE_GROUPE) or "").upper())
        if index.data(ROLE_GROUPE) != GROUPE_EN_COURS:
            painter.drawText(zone, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                             str(_taille_groupe(index)))
        painter.setPen(QPen(color(C.BORDER_SOFT), 1))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

    def _peindre_ligne(self, painter: QPainter, rect: QRect, option, ligne, index) -> None:
        selectionnee = bool(option.state & QStyle.StateFlag.State_Selected)
        survolee = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if ligne.en_cours:
            painter.fillRect(rect, color(C.REC_BG))
        elif selectionnee:
            painter.fillRect(rect, color(C.ACCENT_SOFT))
        elif survolee:
            painter.fillRect(rect, color(C.HOVER))
        painter.setPen(QPen(color(C.BORDER_SOFT), 1))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

        # Icône
        x = rect.left() + _MARGE_X
        y_icone = rect.top() + (rect.height() - _TAILLE_ICONE) // 2
        if ligne.en_cours:
            painter.setPen(Qt.PenStyle.NoPen)
            centre_x, centre_y = x + _TAILLE_ICONE / 2, y_icone + _TAILLE_ICONE / 2
            painter.setBrush(color(C.REC_HALO))
            painter.drawEllipse(QRectF(centre_x - 8, centre_y - 8, 16, 16))
            painter.setBrush(color(C.REC))
            painter.drawEllipse(QRectF(centre_x - 4.5, centre_y - 4.5, 9, 9))
        else:
            if ligne.type_job is not None:
                icone = icone_svg_teintee(icone_phosphor(nom_icone_job(ligne.type_job)), C.JOB, _TAILLE_ICONE)
            else:
                icone = icone_svg_teintee(icone_phosphor(ICONE_REUNION), C.INK500, _TAILLE_ICONE)
            icone.paint(painter, x, y_icone, _TAILLE_ICONE, _TAILLE_ICONE)

        # Pastille (à droite)
        badge = badge_pour_etat(etat_affiche_ligne(ligne), ligne.rang_file)
        police_pastille = _police(12, QFont.Weight.DemiBold)
        m = QFontMetrics(police_pastille)
        larg_pastille = m.horizontalAdvance(badge.label) + 20
        haut_pastille = m.height() + 6
        x_pastille = rect.right() - _MARGE_X - larg_pastille
        y_pastille = rect.top() + (rect.height() - haut_pastille) / 2
        fond = QPainterPath()
        fond.addRoundedRect(QRectF(x_pastille, y_pastille, larg_pastille, haut_pastille),
                            haut_pastille / 2, haut_pastille / 2)
        painter.fillPath(fond, color(badge.bg))
        if badge.bordure:
            painter.strokePath(fond, QPen(color(badge.bordure), 1))
        painter.setFont(police_pastille)
        painter.setPen(color(badge.fg))
        painter.drawText(QRectF(x_pastille, y_pastille, larg_pastille, haut_pastille),
                         Qt.AlignmentFlag.AlignCenter, badge.label)

        # Titre + date · durée
        x_texte = x + _TAILLE_ICONE + _GAP
        largeur_texte = int(x_pastille - _GAP - x_texte)
        police_titre = _police(14, QFont.Weight.DemiBold)
        police_meta = _police(12)
        h_titre = QFontMetrics(police_titre).height()
        h_meta = QFontMetrics(police_meta).height()
        y_texte = rect.top() + (rect.height() - (h_titre + 2 + h_meta)) // 2
        painter.setFont(police_titre)
        painter.setPen(color(C.INK900))
        titre = QFontMetrics(police_titre).elidedText(
            ligne.titre_affiche, Qt.TextElideMode.ElideRight, largeur_texte)
        painter.drawText(QRect(x_texte, y_texte, largeur_texte, h_titre),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, titre)
        meta = ligne.date_texte if ligne.en_cours else f"{ligne.date_texte} · {ligne.duree_texte}"
        painter.setFont(police_meta)
        painter.setPen(color(C.INK600))
        y_meta = y_texte + h_titre + 2
        painter.drawText(QRect(x_texte, y_meta, largeur_texte, h_meta),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, meta)
        if ligne.associe and not ligne.en_cours:
            x_cal = x_texte + QFontMetrics(police_meta).horizontalAdvance(meta) + 6
            if x_cal + 13 <= x_texte + largeur_texte:
                icone_svg_teintee(icone_phosphor("calendar-check"), C.ACCENT, 13).paint(
                    painter, x_cal, y_meta + (h_meta - 13) // 2, 13, 13)


class VueListeReunions(QListView):
    """Liste des réunions : sélection multiple ⌘/⇧-clic (Ctrl ailleurs), aucune
    édition en place (le renommage est dans le panneau, docs/54 §4.7)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("listeReunions")
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        # Le modèle a plusieurs colonnes et la vue n'en montre qu'une : sans
        # `SelectRows`, un clic ne sélectionne que la colonne 0, or `selectedRows()`
        # ne compte une ligne que si TOUTES ses colonnes le sont — le clic ne
        # sélectionnait alors aucune réunion (panneau vide au test réel du 2026-11-28).
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.setUniformItemSizes(False)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setItemDelegate(DelegueLigneReunion(self))

    def _dans_entete(self, pos) -> bool:
        index = self.indexAt(pos)
        if not index.isValid():
            return False
        rect = self.visualRect(index)
        return pos.y() < rect.top() + DelegueLigneReunion.hauteur_entete(index)

    def mousePressEvent(self, event) -> None:  # noqa: N802 — override Qt
        if self._dans_entete(event.position().toPoint()):
            event.accept()
            return
        super().mousePressEvent(event)


class _Puce(QPushButton):
    def __init__(self, libelle: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._libelle = libelle
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("puceFiltre")
        self.toggled.connect(lambda _c: self._styler())
        self.definir_compte(0)

    def definir_compte(self, n: int) -> None:
        self._compte = n
        self.setText(f"{self._libelle} {n}")
        self._styler()

    def _styler(self) -> None:
        actif = self.isChecked()
        self.setStyleSheet(
            "QPushButton { height: 28px; padding: 0 8px; border-radius: 15px; font-size: 13px;"
            f" border: 1px solid {C.ACCENT if actif else C.BORDER};"
            f" background: {C.ACCENT_SOFT if actif else C.SURFACE};"
            f" color: {C.ACCENT_INK if actif else C.INK700};"
            f" font-weight: {600 if actif else 500}; }}")


class BarreFiltres(QWidget):
    filtre_change = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(_MARGE_X, 14, _MARGE_X, 6)
        lay.setSpacing(4)
        self.puces: dict[str, _Puce] = {}
        for cle, libelle in _LIBELLES_FILTRES:
            puce = _Puce(libelle, self)
            puce.setToolTip(_INFOBULLES_FILTRES.get(cle, ""))
            puce.clicked.connect(lambda _c=False, k=cle: self.choisir(k))
            lay.addWidget(puce)
            self.puces[cle] = puce
        lay.addStretch()
        self._filtre = FILTRE_TOUTES
        self.puces[FILTRE_TOUTES].setChecked(True)

    def choisir(self, filtre: str) -> None:
        self._filtre = filtre
        for cle, puce in self.puces.items():
            puce.setChecked(cle == filtre)
        self.filtre_change.emit(filtre)

    def filtre(self) -> str:
        return self._filtre

    def definir_compteurs(self, lignes) -> None:
        for cle, puce in self.puces.items():
            puce.definir_compte(compter(lignes, cle))

    def definir_non_associees_visible(self, visible: bool) -> None:
        self.puces[FILTRE_NON_ASSOCIEES].setVisible(visible)
        if not visible and self._filtre == FILTRE_NON_ASSOCIEES:
            self.choisir(FILTRE_TOUTES)


_TOUCHE_SELECTION = "⌘" if sys.platform == "darwin" else "Ctrl"


class ListeReunions(QWidget):
    """Le volet : filtres, aide à la sélection multiple, liste — ou l'un des états
    vides (docs/54 §4.10) : aucune réunion du tout, recherche ou filtre sans résultat."""

    # « Effacer la recherche » de l'état vide : le champ vit dans la barre du haut,
    # c'est la fenêtre qui le vide.
    effacement_recherche_demande = Signal()

    def __init__(self, modele: CaptureModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("voletListe")
        self.setFixedWidth(LARGEUR_VOLET)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"QWidget#voletListe {{ background: {C.HEADER}; border-right: 1px solid {C.BORDER}; }}"
            f" QListView#listeReunions {{ background: {C.HEADER}; border: none; }}")
        self._modele = modele
        self.proxy = ProxyReunions(self)
        self.proxy.setSourceModel(modele)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 1, 0)
        lay.setSpacing(0)
        # Au-dessus des filtres : il montre toute la file, filtrée ou non.
        self.bandeau_file = BandeauFile(self)
        lay.addWidget(self.bandeau_file)
        self.filtres = BarreFiltres(self)
        self.filtres.filtre_change.connect(self._sur_filtre)
        lay.addWidget(self.filtres)
        self.aide = QLabel(f"{_TOUCHE_SELECTION}-clic ou ⇧-clic pour sélectionner plusieurs réunions", self)
        self.aide.setStyleSheet(f"color: {C.INK600}; font-size: 12px; padding: 2px {_MARGE_X}px 6px;")
        lay.addWidget(self.aide)
        self.vue = VueListeReunions(self)
        self.vue.setModel(self.proxy)
        lay.addWidget(self.vue, 1)
        self.vide = MessageListeVide(self)
        self.vide.action.connect(self._sur_action_vide)
        self.vide.hide()
        lay.addWidget(self.vide, 1)
        self.aucune = VoletAucuneReunion(self)
        self.aucune.hide()
        lay.addWidget(self.aucune, 1)
        for signal in (self.proxy.layoutChanged, self.proxy.modelReset,
                       self.proxy.rowsInserted, self.proxy.rowsRemoved):
            signal.connect(self._maj_vide)
        self._maj_vide()

    # ── Recherche et filtre ────────────────────────────────────────────────────

    def definir_recherche(self, texte: str) -> None:
        self.proxy.definir_texte(texte)
        self._maj_vide()

    def _sur_filtre(self, filtre: str) -> None:
        self.proxy.definir_filtre(filtre)
        self._maj_vide()

    def _sur_action_vide(self) -> None:
        if self.proxy.texte():
            self.definir_recherche("")
            self.effacement_recherche_demande.emit()
        else:
            self.filtres.choisir(FILTRE_TOUTES)

    # ── États vides (docs/54 §4.10) ────────────────────────────────────────────

    def aucune_reunion(self) -> bool:
        """Aucune réunion du tout (ni enregistrement en cours) : l'état « après
        installation », indépendant de la recherche et du filtre."""
        return self._modele.rowCount() == 0

    def _maj_vide(self, *_args) -> None:
        aucune = self.aucune_reunion()
        sans_resultat = not aucune and self.proxy.rowCount() == 0
        if sans_resultat:
            if self.proxy.texte():
                self.vide.afficher_recherche(self.proxy.texte())
            else:
                self.vide.afficher_filtre(self.proxy.filtre())
        self.aucune.setVisible(aucune)
        self.filtres.setVisible(not aucune)
        self.aide.setVisible(not aucune)
        self.vue.setVisible(not aucune and not sans_resultat)
        self.vide.setVisible(sans_resultat)
