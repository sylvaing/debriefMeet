"""Feuille d'association BlueMind (docs/54 §4.6, maquette `Main` vue `association`).

Une seule carte, overlay enfant de la fenêtre (docs/50), qui passe par trois pages :

1. **Attente** — « Recherche des événements du <jour> dans votre agenda BlueMind… »
   pendant la resynchro forcée. Elle remplace la petite fenêtre séparée
   (`attente_sync_bluemind`, retirée) : la synchro est déclenchée (ou rejointe si elle
   tourne déjà) à l'affichage de la feuille, et la page cède la place à la liste à sa
   fin — réussie, en échec ou au bout de `TIMEOUT_SYNC_MS`. Une sync en échec ne bloque
   jamais rien : on liste la réplique locale telle qu'elle est (docs/40 §1.1), avec une
   mention que la liste peut être incomplète.
2. **Liste** — les événements autour de l'enregistrement (fenêtre arrondie à l'heure),
   celui qui **chevauche** l'enregistrement marqué et pré-choisi ; case « Renommer la
   réunion « <titre> » » ; participants cochables avec compteur `(n/N)` et pré-cochage
   à seuil (`SEUIL_PRECOCHAGE`, docs/50, inchangé).
3. **Aucun événement** — message dédié, « Voir toute la journée » (élargit à tous les
   événements du jour) et, avant un CR, « Générer sans associer ».

Trois sorties quand `contexte_cr` est vrai (« Générer le CR » sur une réunion non
associée, docs/42 §4.1) : `Rejected` = renoncer à tout ; `Accepted` avec
`association_ignoree` = générer sans associer ; `Accepted` seul = associé (relire
`chemin_md`, le dossier a pu être renommé). Sans `contexte_cr` : associé ou annulé.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from math import cos, pi, sin
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core.bluemind import association as bluemind_association
from debrief_meet.core.bluemind.association import Association, InviteAssocie, finaliser_association
from debrief_meet.core.bluemind.matching import evenements_correspondants
from debrief_meet.core.bluemind.store import Evenement
from debrief_meet.core.bluemind.sync import libelle_part_status
from debrief_meet.core.fichiers import (
    date_heure_reunion,
    duree_reunion,
    renommer_dossier_reunion,
    titre_reunion,
)
from debrief_meet.ui.dates_fr import jour_long
from debrief_meet.ui.dialogues import CarteFlottante, _ZoneDefilante, rendre_cesurable
from debrief_meet.ui.theme import C, SANS

if TYPE_CHECKING:
    from debrief_meet.core.bluemind.store import StoreCalendrier
    from debrief_meet.core.bluemind.sync import SynchroCalendrier

logger = logging.getLogger(__name__)

#: Au-delà de ce nombre d'invités, on ne pré-coche plus tout le monde (docs/50 §3.5).
#: Seuil bas assumé : se tromper dans ce sens coûte un clic sur « Tout cocher », alors
#: que l'erreur inverse envoie au CR des noms de gens absents — et le modèle **invente
#: alors des participants**, sans que rien ne le signale (correctif du 2026-08-06).
SEUIL_PRECOCHAGE = 8

#: Valeur brute BlueMind du statut « accepté » (cf. `_STATUTS_PART` de `sync.py`) — les
#: seuls, avec l'organisateur, à être pré-cochés au-delà du seuil.
STATUT_ACCEPTE = "Accepted"

#: Garde de temps sur la resynchro : une resync complète (fenêtre 90 j / 30 j) peut
#: durer, on ne bloque jamais l'utilisateur indéfiniment — la réplique suffit.
TIMEOUT_SYNC_MS = 15_000

#: Marge autour de l'enregistrement pour la liste par défaut, avant arrondi à l'heure
#: (14:00 → 15:12 donne « entre 13 h et 16 h », comme la maquette `Dialogues`).
MARGE_FENETRE = timedelta(minutes=45)

PAGE_ATTENTE, PAGE_LISTE, PAGE_VIDE = "attente", "liste", "vide"

_STYLE_LIEN = (
    f"QPushButton {{ background: transparent; border: none; color: {C.ACCENT_INK};"
    f" font-size: 14px; font-weight: 400; padding: 9px 4px; }}"
    f"QPushButton:hover {{ text-decoration: underline; }}")


def pre_cocher(personnes: list[dict]) -> bool:
    """Faut-il pré-cocher tout le monde ? Vrai jusqu'à `SEUIL_PRECOCHAGE` invités —
    cas nominal d'une réunion d'équipe, comportement historique inchangé."""
    return len(personnes) <= SEUIL_PRECOCHAGE


def _coche_par_defaut(personne: dict, tout_cocher: bool) -> bool:
    if tout_cocher:
        return True
    return bool(personne.get("organisateur")) or personne.get("part_status") == STATUT_ACCEPTE


def personnes_de(evt: Evenement) -> list[dict]:
    """Organisateur puis invités, dans l'ordre affiché (et compté) par la feuille."""
    personnes = []
    if evt.organisateur:
        personnes.append({**evt.organisateur, "organisateur": True})
    for inv in evt.invites:
        personnes.append({**inv, "organisateur": False})
    return personnes


def _heure(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).strftime("%H:%M")


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def fenetre_par_defaut(debut: datetime, duree_s: int | None) -> tuple[datetime, datetime]:
    """Plage de la liste par défaut : l'enregistrement élargi de `MARGE_FENETRE` de part
    et d'autre, arrondi à l'heure pleine (vers l'extérieur) — c'est aussi la plage citée
    par le message « aucun événement … entre 13 h et 16 h »."""
    bas = (debut - MARGE_FENETRE).replace(minute=0, second=0, microsecond=0)
    fin = debut + timedelta(seconds=duree_s or 0) + MARGE_FENETRE
    haut = fin.replace(minute=0, second=0, microsecond=0)
    if haut < fin:
        haut += timedelta(hours=1)
    return bas, haut


class _Roue(QWidget):
    """Indicateur d'attente de la maquette : anneau `ACCENT_SOFT` + arc `ACCENT` qui
    tourne. Le timer ne tourne que tant que la roue est visible."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(36, 36)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tourner)

    def _tourner(self) -> None:
        self._angle = (self._angle + 18) % 360
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802 — override Qt
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802 — override Qt
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 — override Qt
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(4, 4, 28, 28)
        p.setPen(QPen(QColor(C.ACCENT_SOFT), 4))
        p.drawEllipse(rect)
        stylo = QPen(QColor(C.ACCENT), 4)
        stylo.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(stylo)
        # Angles Qt en 1/16 de degré, sens trigonométrique depuis 3 h.
        p.drawArc(rect, (90 - self._angle) * 16, -90 * 16)


class CaseElidee(QCheckBox):
    """Case à cocher dont le libellé se raccourcit (« … ») au lieu d'imposer sa largeur.

    Un `QCheckBox` ne sait ni couper ni renvoyer son texte à la ligne : sa largeur
    minimale est celle du libellé entier. Deux noms longs côte à côte élargissaient donc
    tout le contenu défilant au-delà de la carte, qui rognait le surplus. `text()` rend
    toujours le libellé complet ; seul l'affichage est raccourci."""

    def __init__(self, texte: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._texte = ""
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setText(texte)

    def text(self) -> str:
        return self._texte

    def setText(self, texte: str) -> None:  # noqa: N802 — override Qt
        self._texte = texte
        self._elider()
        self.updateGeometry()

    def texte_affiche(self) -> str:
        return super().text().replace("&&", "&")

    def _debut_texte(self) -> int:
        """Abscisse du libellé (indicateur + espacement, d'après le style réel)."""
        option = QStyleOptionButton()
        self.initStyleOption(option)
        return self.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxContents, option, self).left()

    def _elider(self) -> None:
        visible = self.fontMetrics().elidedText(
            self._texte, Qt.TextElideMode.ElideRight, self.width() - self._debut_texte())
        # « & » doublé : sinon Qt en fait un raccourci clavier (« R&D » → « RD »).
        visible = visible.replace("&", "&&")
        if visible != super().text():
            super().setText(visible)

    def resizeEvent(self, event) -> None:  # noqa: N802 — override Qt
        super().resizeEvent(event)
        self._elider()

    def sizeHint(self) -> QSize:  # noqa: N802 — override Qt
        self.ensurePolished()
        largeur = self._debut_texte() + self.fontMetrics().horizontalAdvance(self._texte) + 2
        return QSize(largeur, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — override Qt
        return QSize(self._debut_texte() + 24, super().sizeHint().height())


#: Statuts dans l'ordre de la légende (libellés de `libelle_part_status`).
STATUTS_LEGENDE = ("organisateur", "accepté", "provisoire", "refusé", "sans réponse")


class IconeStatut(QWidget):
    """Statut d'un participant en 14 px : le libellé, écrit à côté de chaque nom, ne
    laissait pas la place à deux colonnes. Les **formes** diffèrent, pas seulement les
    teintes (lisible sans percevoir les couleurs) ; le libellé est dans l'infobulle et
    dans la légende sous la liste."""

    TAILLE = 14

    def __init__(self, statut: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.statut = statut
        self.setFixedSize(self.TAILLE, self.TAILLE)
        self.setToolTip(statut)
        self.setAccessibleName(statut)

    def paintEvent(self, _event) -> None:  # noqa: N802 — override Qt
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.statut == "organisateur":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C.ACCENT))
            centre = QPointF(7, 7.4)
            p.drawPolygon(QPolygonF([
                centre + QPointF(r * sin(i * pi / 5), -r * cos(i * pi / 5))
                for i in range(10) for r in ((6.8 if i % 2 == 0 else 3.0),)]))
            return
        rond = QRectF(1, 1, 12, 12)
        if self.statut == "sans réponse":
            p.setPen(QPen(QColor(C.INK350), 1.4))
            p.drawEllipse(rond)
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor({"accepté": C.SUCCESS_INK, "refusé": C.DANGER}.get(
            self.statut, C.JOB_INK)))
        p.drawEllipse(rond)
        trait = QPen(QColor(C.SURFACE), 1.6)
        trait.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(trait)
        if self.statut == "accepté":
            p.drawPolyline(QPolygonF([QPointF(4.4, 7.2), QPointF(6.2, 9), QPointF(9.7, 5.3)]))
        elif self.statut == "refusé":
            p.drawLine(QPointF(5, 5), QPointF(9, 9))
            p.drawLine(QPointF(9, 5), QPointF(5, 9))
        else:                               # provisoire
            police = QFont(SANS)
            police.setPixelSize(11)
            police.setWeight(QFont.Weight.Bold)
            p.setFont(police)
            p.drawText(rond, Qt.AlignmentFlag.AlignCenter, "?")


class LigneEvenement(QFrame):
    """Un événement de la liste : radio + titre + « 14:00 – 15:00 · 6 invités », et la
    pastille « chevauche l'enregistrement ». Toute la ligne est cliquable."""

    choisie = Signal(object)

    def __init__(self, evt: Evenement, chevauche: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.evenement = evt
        self.chevauche = chevauche
        self.setObjectName("ligneEvenement")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)
        self.radio = QRadioButton(self)
        self.radio.setAccessibleName(evt.titre)
        # Indicateur dessiné ici : la feuille de style globale n'en pose aucun, et le
        # rendu Fusion par défaut est blanc sur blanc (invisible hors sélection).
        self.radio.setStyleSheet(
            f"QRadioButton {{ background: transparent; }}"
            f"QRadioButton::indicator {{ width: 16px; height: 16px; border-radius: 9px;"
            f" border: 1px solid {C.BORDER_CONTROL}; background: {C.SURFACE}; }}"
            f"QRadioButton::indicator:checked {{ border: 5px solid {C.ACCENT};"
            f" width: 8px; height: 8px; }}")
        lay.addWidget(self.radio, 0, Qt.AlignmentFlag.AlignTop)
        textes = QVBoxLayout()
        textes.setSpacing(2)
        titre = QLabel(rendre_cesurable(evt.titre or "(sans titre)"), self)
        titre.setWordWrap(True)
        titre.setStyleSheet(f"color: {C.INK900}; font-size: 14px; font-weight: 600;"
                            " background: transparent;")
        textes.addWidget(titre)
        n = len(personnes_de(evt))
        horaire = QLabel(f"{_heure(evt.debut_ms)} – {_heure(evt.fin_ms)} · "
                         f"{n} invité{'s' if n > 1 else ''}", self)
        horaire.setStyleSheet(f"color: {C.INK600}; font-size: 12px; background: transparent;")
        textes.addWidget(horaire)
        lay.addLayout(textes, 1)
        self.pastille: QLabel | None = None
        if chevauche:
            self.pastille = QLabel("chevauche l'enregistrement", self)
            self.pastille.setStyleSheet(
                f"color: {C.SUCCESS_INK}; background: {C.SUCCESS_BG}; border-radius: 9px;"
                " padding: 2px 8px; font-size: 12px; font-weight: 600;")
            lay.addWidget(self.pastille, 0, Qt.AlignmentFlag.AlignTop)
        self.radio.toggled.connect(self._peindre)
        self.radio.toggled.connect(lambda coche: coche and self.choisie.emit(self.evenement))
        self._peindre(False)

    def _peindre(self, coche: bool) -> None:
        bordure = C.ACCENT if coche else C.BORDER
        fond = C.CHOIX_BG if coche else C.SURFACE
        self.setStyleSheet(f"QFrame#ligneEvenement {{ border: 1px solid {bordure};"
                           f" border-radius: 10px; background: {fond}; }}")

    def mousePressEvent(self, event) -> None:  # noqa: N802 — override Qt
        if event.button() == Qt.MouseButton.LeftButton:
            self.radio.setChecked(True)
        super().mousePressEvent(event)


class _ListeDefilante(_ZoneDefilante):
    """Corps défilant de la liste : la barre n'apparaît que si le contenu ne tient
    **vraiment** pas. En `AsNeeded`, une barre apparue pendant une mise en page
    intermédiaire (page encore vide, puis remplie) ne repartait plus — même piège que
    `_DescriptionDefilante` dans `dialogues.py`."""

    def _trancher(self) -> None:
        contenu = self.widget()
        tient = contenu is None or self.height() >= contenu.sizeHint().height()
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff if tient
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def resizeEvent(self, event) -> None:  # noqa: N802 — override Qt
        self._trancher()
        super().resizeEvent(event)

    def updateGeometry(self) -> None:  # noqa: N802 — override Qt
        super().updateGeometry()
        self._trancher()


def _separateur(parent: QWidget) -> QFrame:
    trait = QFrame(parent)
    trait.setFixedHeight(1)
    trait.setStyleSheet(f"background: {C.BORDER_SOFT}; border: none;")
    return trait


class DialogAssociationBluemind(CarteFlottante):
    """Feuille d'association (voir la docstring du module)."""

    def __init__(
        self, chemin_md: Path, store: "StoreCalendrier", parent: QWidget | None = None, *,
        synchro: "SynchroCalendrier | None" = None, contexte_cr: bool = False,
        timeout_ms: int = TIMEOUT_SYNC_MS,
    ) -> None:
        super().__init__(parent, largeur_carte=600, en_haut=True)
        self._chemin_md = chemin_md
        self._store = store
        self._synchro = synchro
        self._contexte_cr = contexte_cr
        self._timeout_ms = timeout_ms
        self._association_ignoree = False
        self._demarree = False
        self._attente_active = False
        self._attendue = False
        self._echec_sync: str | None = None
        self._toute_journee = False
        self._page = PAGE_ATTENTE
        self._evenement_choisi: Evenement | None = None
        self._lignes: list[LigneEvenement] = []
        self._checks_invites: list[tuple[QCheckBox, dict]] = []
        self._nb_jour = 0

        self._debut = date_heure_reunion(chemin_md)
        self._duree = duree_reunion(chemin_md)
        self._jour = jour_long(self._debut) if self._debut else "jour de la réunion"
        asso = bluemind_association.lire(chemin_md) if bluemind_association.existe(chemin_md) else None
        self._uid_associe = asso.event_uid if asso is not None else None

        self._timer_sync = QTimer(self)
        self._timer_sync.setSingleShot(True)
        self._timer_sync.timeout.connect(self._sur_timeout)

        self.corps.setContentsMargins(0, 0, 0, 0)
        self.corps.setSpacing(0)
        self._construire()
        self._afficher_page(PAGE_ATTENTE)

    # ── Propriétés lues par l'appelant ──────────────────────────────────────────

    @property
    def chemin_md(self) -> Path:
        """Chemin de `transcription.md` — mis à jour après « Associer » si le dossier a
        été renommé (docs/43 §6.1) : l'appelant relit cette propriété après `exec()`."""
        return self._chemin_md

    @property
    def association_ignoree(self) -> bool:
        """Vrai après « Générer sans associer » : feuille acceptée, **rien d'écrit**."""
        return self._association_ignoree

    @property
    def page(self) -> str:
        return self._page

    @property
    def synchro_attendue(self) -> bool:
        """Une resynchro a-t-elle été attendue (la réplique a pu changer) ?"""
        return self._attendue

    # ── Construction ────────────────────────────────────────────────────────────

    def _construire(self) -> None:
        # En-tête (titre + sous-titre), fixe.
        self._entete = QWidget(self._carte)
        lay_e = QVBoxLayout(self._entete)
        lay_e.setContentsMargins(24, 22, 24, 6)
        lay_e.setSpacing(4)
        self.titre = QLabel(self._entete)
        self.titre.setWordWrap(True)
        self.titre.setStyleSheet(f"color: {C.INK900}; font-size: 18px; font-weight: 700;")
        lay_e.addWidget(self.titre)
        self.sous_titre = QLabel(self._entete)
        self.sous_titre.setWordWrap(True)
        self.sous_titre.setStyleSheet(f"color: {C.INK600}; font-size: 13px;")
        lay_e.addWidget(self.sous_titre)
        self.corps.addWidget(self._entete)

        self._pile = QStackedWidget(self._carte)
        self.corps.addWidget(self._pile, 1)

        # Page attente : roue + texte, centrés.
        self._page_attente = QWidget()
        lay_a = QVBoxLayout(self._page_attente)
        lay_a.setContentsMargins(24, 40, 24, 24)
        lay_a.setSpacing(14)
        lay_a.addStretch(1)
        self.roue = _Roue(self._page_attente)
        lay_a.addWidget(self.roue, 0, Qt.AlignmentFlag.AlignHCenter)
        self.texte_attente = QLabel(
            f"Recherche des événements du {self._jour} dans votre agenda BlueMind…",
            self._page_attente)
        self.texte_attente.setWordWrap(True)
        self.texte_attente.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Largeur fixe + hauteur dérivée : un QLabel à retour à la ligne centré ne
        # propage pas sa hauteur-pour-largeur, le texte serait rogné.
        self.texte_attente.setFixedWidth(360)
        self.texte_attente.setMinimumHeight(self.texte_attente.heightForWidth(360))
        self.texte_attente.setStyleSheet(f"color: {C.INK700}; font-size: 14px;")
        lay_a.addWidget(self.texte_attente, 0, Qt.AlignmentFlag.AlignHCenter)
        lay_a.addStretch(1)
        self._pile.addWidget(self._page_attente)

        # Page liste : contenu défilant (seul le corps défile, docs/50 §3.1).
        self._contenu_liste = QWidget()
        # Plancher explicite : sans lui, la zone défilante retient le minimum du contenu
        # et l'élargit au-delà de la carte, qui rogne (barre horizontale désactivée).
        self._contenu_liste.setMinimumWidth(1)
        self._lay_liste = QVBoxLayout(self._contenu_liste)
        self._lay_liste.setContentsMargins(0, 0, 0, 0)
        self._lay_liste.setSpacing(0)
        self._page_liste = _ListeDefilante(self._contenu_liste)
        self._pile.addWidget(self._page_liste)

        # Page vide : tout tient dans l'en-tête et le pied.
        self._page_vide = QWidget()
        self._page_vide.setFixedHeight(8)
        self._pile.addWidget(self._page_vide)

        # Pied.
        self._trait_pied = _separateur(self._carte)
        self.corps.addWidget(self._trait_pied)
        pied = QWidget(self._carte)
        self._pied = QHBoxLayout(pied)
        self._pied.setContentsMargins(24, 14, 24, 20)
        self._pied.setSpacing(8)
        self.bouton_sans_lien = QPushButton("Générer sans associer", pied)
        self.bouton_sans_lien.setStyleSheet(_STYLE_LIEN)
        self.bouton_sans_lien.clicked.connect(self._ignorer)
        self._pied.addWidget(self.bouton_sans_lien)
        self.bouton_journee = QPushButton("Voir toute la journée", pied)
        self.bouton_journee.setStyleSheet(_STYLE_LIEN)
        self.bouton_journee.clicked.connect(self.voir_toute_la_journee)
        self._pied.addWidget(self.bouton_journee)
        self._pied.addStretch(1)
        self.bouton_annuler = QPushButton("Annuler", pied)
        self.bouton_annuler.setObjectName("secondary")
        self.bouton_annuler.clicked.connect(self.reject)
        self._pied.addWidget(self.bouton_annuler)
        self.bouton_sans = QPushButton("Générer sans associer", pied)
        self.bouton_sans.setObjectName("primary")
        self.bouton_sans.clicked.connect(self._ignorer)
        self._pied.addWidget(self.bouton_sans)
        self.bouton_associer = QPushButton(
            "Associer et générer" if self._contexte_cr else "Associer", pied)
        self.bouton_associer.setObjectName("primary")
        # Inactif tant qu'aucun événement n'est choisi : sans ce style local, le thème
        # (aucune règle `:disabled` pour #primary) le peindrait comme actif.
        self.bouton_associer.setStyleSheet(
            f"QPushButton#primary:disabled {{ background: {C.ACCENT_SOFT}; color: {C.INK300}; }}")
        self.bouton_associer.clicked.connect(self._valider)
        self._pied.addWidget(self.bouton_associer)
        self.corps.addWidget(pied)

    # ── Pages ───────────────────────────────────────────────────────────────────

    def _afficher_page(self, page: str) -> None:
        self._page = page
        self._entete.setVisible(page != PAGE_ATTENTE)
        self._trait_pied.setVisible(page == PAGE_LISTE)
        courante = {PAGE_ATTENTE: self._page_attente, PAGE_LISTE: self._page_liste,
                    PAGE_VIDE: self._page_vide}[page]
        # Un QStackedWidget prend la taille de sa plus GRANDE page : les pages cachées
        # passent en `Ignored`, sinon la page vide garderait la hauteur de la liste.
        for w in (self._page_attente, self._page_liste, self._page_vide):
            politique = (QSizePolicy.Policy.Preferred if w is courante
                         else QSizePolicy.Policy.Ignored)
            w.setSizePolicy(politique, politique)
        self._pile.setCurrentWidget(courante)
        # Page vide : le sous-titre EST le message (corps de dialogue, maquette
        # `Dialogues`) ; sur la liste, c'est une légende discrète.
        self.sous_titre.setStyleSheet(
            f"color: {C.INK700}; font-size: 14px;" if page == PAGE_VIDE
            else f"color: {C.INK600}; font-size: 13px;")
        cr = self._contexte_cr
        self.bouton_sans_lien.setVisible(page == PAGE_LISTE and cr)
        self.bouton_journee.setVisible(page == PAGE_VIDE and not self._toute_journee
                                       and self._nb_jour > 0)
        self.bouton_sans.setVisible(page == PAGE_VIDE and cr)
        self.bouton_associer.setVisible(page == PAGE_LISTE)
        self.bouton_associer.setEnabled(self._evenement_choisi is not None)
        if page == PAGE_LISTE:
            self.titre.setText("Associer avant de générer le CR ?" if cr
                               else "Associer à un événement")
            prefixe = "Les participants cochés seront nommés dans le CR. " if cr else ""
            self.sous_titre.setText(f"{prefixe}Événements BlueMind du {self._jour}.")

    # ── Synchro (attente intégrée) ──────────────────────────────────────────────

    def showEvent(self, event) -> None:  # noqa: N802 — override Qt
        super().showEvent(event)
        if not self._demarree:
            self.demarrer()

    def demarrer(self) -> None:
        """Déclenche la resynchro (ou rejoint celle qui tourne) puis liste ; sans
        synchro configurée, liste directement la réplique locale. Idempotent."""
        if self._demarree:
            return
        self._demarree = True
        synchro = self._synchro
        if synchro is not None and synchro.configuree():
            synchro.terminee.connect(self._sur_sync_terminee)
            synchro.echouee.connect(self._sur_sync_echouee)
            self._attente_active = True
            if synchro.synchroniser_si_necessaire() or synchro.en_cours():
                self._attendue = True
                self._afficher_page(PAGE_ATTENTE)
                self._timer_sync.start(self._timeout_ms)
                return
            # Ni démarrée ni en cours = configuration invalide (cf. sync.py) : rien à
            # attendre, on travaille sur la réplique existante.
            self._couper_sync()
        self._charger()

    def _couper_sync(self) -> None:
        if not self._attente_active:
            return
        self._attente_active = False
        self._timer_sync.stop()
        try:
            self._synchro.terminee.disconnect(self._sur_sync_terminee)
            self._synchro.echouee.disconnect(self._sur_sync_echouee)
        except (RuntimeError, TypeError):  # déjà déconnecté / objet détruit
            pass

    def _sur_sync_terminee(self, *_args) -> None:
        if self._attente_active:
            self._couper_sync()
            self._charger()

    def _sur_sync_echouee(self, message: str = "") -> None:
        if self._attente_active:
            self._echec_sync = message or "échec"
            self._couper_sync()
            self._charger()

    def _sur_timeout(self) -> None:
        if self._attente_active:
            logger.info("Sync BlueMind toujours en cours après %d ms — liste de la réplique",
                        self._timeout_ms)
            self._couper_sync()
            self._charger()

    def done(self, code: int) -> None:
        self._couper_sync()                # Annuler pendant l'attente
        super().done(code)

    # ── Chargement des événements ───────────────────────────────────────────────

    def _evenements_jour(self) -> list[Evenement]:
        if self._debut is None:
            return []
        minuit = self._debut.replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            evts = self._store.evenements_dans_plage(_ms(minuit), _ms(minuit + timedelta(days=1)))
        except Exception:  # noqa: BLE001 — réplique illisible : feuille vide, pas de crash
            logger.exception("Lecture de la réplique BlueMind impossible")
            return []
        return [e for e in evts if not e.journee_entiere]

    def _charger(self) -> None:
        jour = self._evenements_jour()
        self._nb_jour = len(jour)
        chevauchants = (evenements_correspondants(jour, self._debut, self._duree)
                        if self._debut is not None else [])
        uids_chevauche = {e.uid for e in chevauchants}
        if self._toute_journee or self._debut is None:
            visibles = list(jour)
        else:
            bas, haut = fenetre_par_defaut(self._debut, self._duree)
            visibles = [e for e in jour
                        if (e.debut_ms <= _ms(haut) and e.fin_ms >= _ms(bas))
                        or e.uid in uids_chevauche or e.uid == self._uid_associe]
        visibles.sort(key=lambda e: (e.uid not in uids_chevauche, e.debut_ms))
        if not visibles:
            self._remplir_vide()
            return
        self._remplir_liste(visibles, uids_chevauche)

    def voir_toute_la_journee(self) -> None:
        """« Voir toute la journée » : tous les événements du jour de l'enregistrement,
        pas seulement ceux de la plage autour de lui."""
        self._toute_journee = True
        self._charger()

    def _remplir_vide(self) -> None:
        self._evenement_choisi = None
        injoignable = self._echec_sync is not None
        if self._nb_jour == 0 or self._debut is None:
            self.titre.setText("Agenda BlueMind injoignable" if injoignable
                               else "Aucun événement ce jour-là")
            texte = f"Votre agenda BlueMind n'a aucun événement le {self._jour}."
        else:
            bas, haut = fenetre_par_defaut(self._debut, self._duree)
            self.titre.setText("Agenda BlueMind injoignable" if injoignable
                               else "Aucun événement à cette heure-là")
            texte = (f"Votre agenda BlueMind n'a aucun événement le {self._jour} "
                     f"entre {bas.hour}\u00a0h et {haut.hour}\u00a0h.")   # insécables : « 12 h » d'un bloc
        if injoignable:
            texte = ("La synchronisation a échoué : d'après la dernière copie de votre "
                     "agenda, " + texte[0].lower() + texte[1:])
        self.sous_titre.setText(texte)
        self._afficher_page(PAGE_VIDE)
        self._reajuster()

    def _vider_liste(self) -> None:
        while self._lay_liste.count():
            item = self._lay_liste.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._lignes = []
        self._checks_invites = []

    def _remplir_liste(self, visibles: list[Evenement], uids_chevauche: set[str]) -> None:
        self._vider_liste()
        self._evenement_choisi = None

        if self._echec_sync is not None:
            alerte = QLabel("BlueMind n'a pas pu être joint : liste tirée de la dernière "
                            "synchronisation, elle peut être incomplète.")
            alerte.setObjectName("alerteSync")
            alerte.setWordWrap(True)
            alerte.setStyleSheet(
                f"color: {C.WARN_INK}; background: {C.WARN_BG}; border: 1px solid {C.WARN_BORDER};"
                " border-radius: 8px; padding: 8px 10px; font-size: 12px;")
            bloc_alerte = QWidget()
            la = QVBoxLayout(bloc_alerte)
            la.setContentsMargins(24, 8, 24, 0)
            la.addWidget(alerte)
            self._lay_liste.addWidget(bloc_alerte)

        bloc_evts = QWidget()
        lay_evts = QVBoxLayout(bloc_evts)
        lay_evts.setContentsMargins(24, 12, 24, 12)
        lay_evts.setSpacing(8)
        groupe = QButtonGroup(bloc_evts)
        groupe.setExclusive(True)
        for evt in visibles:
            ligne = LigneEvenement(evt, evt.uid in uids_chevauche, bloc_evts)
            groupe.addButton(ligne.radio)
            ligne.choisie.connect(self._choisir)
            lay_evts.addWidget(ligne)
            self._lignes.append(ligne)
        if not self._toute_journee and self._nb_jour > len(visibles):
            lien = QPushButton("Voir toute la journée", bloc_evts)
            lien.setObjectName("lienJourneeListe")
            lien.setStyleSheet(_STYLE_LIEN.replace("14px", "13px"))
            lien.clicked.connect(self.voir_toute_la_journee)
            lay_evts.addWidget(lien, 0, Qt.AlignmentFlag.AlignLeft)
        self._lay_liste.addWidget(bloc_evts)

        bloc_renommer = QWidget()
        lay_r = QVBoxLayout(bloc_renommer)
        lay_r.setContentsMargins(24, 4, 24, 12)
        self.check_renommer = CaseElidee(parent=bloc_renommer)
        # Un titre saisi à la main n'est pas écrasé par défaut (comportement historique).
        self.check_renommer.setChecked(titre_reunion(self._chemin_md) is None)
        lay_r.addWidget(self.check_renommer)
        self._bloc_renommer = bloc_renommer
        self._lay_liste.addWidget(bloc_renommer)

        self._lay_liste.addWidget(_separateur(self._contenu_liste))
        self._bloc_participants = QWidget()
        self._lay_participants = QVBoxLayout(self._bloc_participants)
        self._lay_participants.setContentsMargins(24, 8, 24, 12)
        self._lay_participants.setSpacing(8)
        self._lay_liste.addWidget(self._bloc_participants)
        self._lay_liste.addStretch(1)

        a_choisir = next((l for l in self._lignes if l.evenement.uid == self._uid_associe), None)
        if a_choisir is None:
            a_choisir = next((l for l in self._lignes if l.chevauche), None)
        self._afficher_page(PAGE_LISTE)
        if a_choisir is not None:
            a_choisir.radio.setChecked(True)      # → _choisir
        else:
            self._bloc_renommer.hide()
            self._bloc_participants.hide()
        self._reajuster()

    def _reajuster(self) -> None:
        """Le contenu défilant a changé : la carte reprend sa taille naturelle (dans la
        limite de la fenêtre) au lieu de garder celle de la page précédente et de
        faire défiler une liste qui tiendrait."""
        self._page_liste.updateGeometry()
        self._carte.updateGeometry()
        if self.layout() is not None:
            self.layout().activate()

    # ── Choix d'un événement ────────────────────────────────────────────────────

    def ligne_de(self, uid: str) -> LigneEvenement | None:
        return next((l for l in self._lignes if l.evenement.uid == uid), None)

    def _choisir(self, evt: Evenement) -> None:
        self._evenement_choisi = evt
        self.check_renommer.setText(f"Renommer la réunion « {evt.titre} »")
        self.check_renommer.setToolTip(evt.titre)
        self._bloc_renommer.show()
        self._bloc_participants.show()
        self._remplir_participants(evt)
        self.bouton_associer.setEnabled(True)

    def _remplir_participants(self, evt: Evenement) -> None:
        lay = self._lay_participants
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        entete = QWidget(self._bloc_participants)
        lay_h = QHBoxLayout(entete)
        lay_h.setContentsMargins(0, 0, 0, 0)
        lay_h.setSpacing(10)
        self._libelle_participants = QLabel(entete)
        self._libelle_participants.setFont(QFont(SANS, 9, QFont.Weight.DemiBold))
        self._libelle_participants.setStyleSheet(
            f"color: {C.INK600}; font-size: 12px; font-weight: 600; letter-spacing: 0.6px;")
        lay_h.addWidget(self._libelle_participants)
        self._bouton_tout = QPushButton(entete)
        self._bouton_tout.setObjectName("basculeParticipants")
        self._bouton_tout.setStyleSheet(_STYLE_LIEN.replace("14px", "12px")
                                        .replace("padding: 9px 4px", "padding: 0 2px"))
        self._bouton_tout.clicked.connect(self._basculer_tout)
        lay_h.addWidget(self._bouton_tout)
        lay_h.addStretch(1)
        mention = QLabel("transmis à Mistral pour le CR", entete)
        mention.setStyleSheet(f"color: {C.INK600}; font-size: 12px;")
        lay_h.addWidget(mention)
        lay.addWidget(entete)

        grille_w = QWidget(self._bloc_participants)
        grille = QGridLayout(grille_w)
        grille.setContentsMargins(0, 0, 0, 0)
        grille.setHorizontalSpacing(16)
        grille.setVerticalSpacing(6)
        grille.setColumnStretch(0, 1)
        grille.setColumnStretch(1, 1)
        self._checks_invites = []
        statuts: set[str] = set()
        personnes = personnes_de(evt)
        tout_cocher = pre_cocher(personnes)
        for i, p in enumerate(personnes):
            role = "organisateur" if p["organisateur"] else libelle_part_status(p.get("part_status"))
            nom = p.get("nom") or p.get("email", "")
            cellule = QWidget(grille_w)
            # Largeur ignorée : deux colonnes strictement égales, quels que soient les noms.
            cellule.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            lc = QHBoxLayout(cellule)
            lc.setContentsMargins(0, 0, 0, 0)
            lc.setSpacing(8)
            check = CaseElidee(nom, cellule)
            check.setAccessibleName(f"{nom}, {role}")
            check.setToolTip(f"{nom} <{p.get('email', '')}> — {role}")
            check.setChecked(_coche_par_defaut(p, tout_cocher))
            check.toggled.connect(self._maj_compteur)
            lc.addWidget(check)
            lc.addWidget(IconeStatut(role, cellule))
            lc.addStretch(1)
            grille.addWidget(cellule, i // 2, i % 2)
            self._checks_invites.append((check, p))
            statuts.add(role)
        lay.addWidget(grille_w)
        if statuts:
            lay.addWidget(self._legende(statuts))
        self._maj_compteur()
        self._reajuster()

    def _legende(self, statuts: set[str]) -> QWidget:
        """Sens des icônes, limité aux statuts présents dans la liste."""
        legende = QWidget(self._bloc_participants)
        legende.setObjectName("legendeStatuts")
        lay = QHBoxLayout(legende)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(5)
        for statut in (s for s in STATUTS_LEGENDE if s in statuts):
            lay.addWidget(IconeStatut(statut, legende))
            texte = QLabel(statut, legende)
            texte.setStyleSheet(f"color: {C.INK600}; font-size: 12px;")
            lay.addWidget(texte)
            lay.addSpacing(9)
        lay.addStretch(1)
        return legende

    # ── Compteur + bascule « tout cocher / tout décocher » (docs/50) ────────────

    def _maj_compteur(self) -> None:
        total = len(self._checks_invites)
        coches = sum(1 for check, _ in self._checks_invites if check.isChecked())
        self._libelle_participants.setText(f"PARTICIPANTS ({coches}/{total})")
        self._bouton_tout.setText("Tout décocher" if coches == total and total else "Tout cocher")
        self._bouton_tout.setVisible(total > 0)

    def _basculer_tout(self) -> None:
        cible = not all(check.isChecked() for check, _ in self._checks_invites)
        for check, _ in self._checks_invites:
            check.blockSignals(True)       # sinon 34 recalculs du compteur pour rien
            check.setChecked(cible)
            check.blockSignals(False)
        self._maj_compteur()

    # ── Sorties ─────────────────────────────────────────────────────────────────

    def _ignorer(self) -> None:
        self._association_ignoree = True
        self.accept()

    def _valider(self) -> None:
        evt = self._evenement_choisi
        if evt is None:
            return
        invites = [
            InviteAssocie(
                nom=p.get("nom") or p.get("email", ""), email=p.get("email", ""),
                part_status=p.get("part_status"), organisateur=bool(p.get("organisateur")),
                coche=check.isChecked(),
            )
            for check, p in self._checks_invites
        ]
        debut_dt = datetime.fromtimestamp(evt.debut_ms / 1000).astimezone()
        association = Association(
            event_uid=evt.uid, cal_uid=evt.cal_uid, titre=evt.titre,
            debut=debut_dt.isoformat(), invites=invites,
        )
        appliquer_titre = self.check_renommer.isChecked()
        finaliser_association(self._chemin_md, association, appliquer_titre)
        if appliquer_titre:
            # Le dossier reflète toujours le titre courant (docs/43 §6.1).
            self._chemin_md = renommer_dossier_reunion(self._chemin_md, association.titre)
        self.accept()
