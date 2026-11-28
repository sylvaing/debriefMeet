"""Gabarit unique des assistants guidés (docs/54 §4.15) : Mistral (docs/42 §9.4),
Locuteurs (docs/13) et BlueMind.

Anatomie (maquette `Assistants`) : en-tête « titre · Étape N sur M » + barre de
segments ; par étape une illustration (maquette SVG de l'écran visé), un titre, une
explication, un bouton qui ouvre le site tiers, des champs, une ligne d'état pendant le
test ; pied « Annuler … Précédent · Suivant ». La dernière étape est le **succès**,
jamais atteignable sans un test réussi.

Deux hôtes pour le même contenu (`CorpsAssistant`, un simple `QWidget`) :
- **overlay seul** — `FenetreAssistant`, coquille `CarteFlottante` (Préférences,
  panneau d'une réunion) ;
- **intégré dans une carte** — la carte de bienvenue l'affiche à la place de son propre
  contenu (pas de dialogue empilé), avec « Retour » au lieu d'« Annuler ».

Le corps émet `termine(succès)` et `annule` ; c'est l'hôte qui décide quoi en faire.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QSize, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QFont, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.dialogues import CarteFlottante
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.theme import C, SANS

DOSSIER_ASSETS = Path(__file__).parent / "assets"

#: Largeur de rendu des maquettes : 436 px comme la maquette `Assistants` (carte de
#: 520 px, 22 px de marge de chaque côté, 20 px d'air). Les SVG sont en 360×196 : la
#: hauteur rendue est donc 237 px, celle de la maquette.
LARGEUR_ILLUSTRATION = 436

_TAILLE_ICONE_LIEN = 15


def pixmap_svg(chemin: Path, largeur: int = LARGEUR_ILLUSTRATION, dpr: int = 2) -> QPixmap:
    """Rend un SVG d'asset en QPixmap à `largeur` (ratio préservé, net en Retina via dpr)."""
    from PySide6.QtSvg import QSvgRenderer

    rendu = QSvgRenderer(str(chemin))
    taille = rendu.defaultSize()
    if not taille.isValid() or taille.width() <= 0:
        return QPixmap()
    hauteur = round(largeur * taille.height() / taille.width())
    image = QImage(largeur * dpr, hauteur * dpr, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    peintre = QPainter(image)
    peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
    rendu.render(peintre)
    peintre.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def illustration(fichier: str, largeur: int = LARGEUR_ILLUSTRATION) -> QLabel:
    """Illustration de l'étape (SVG d'asset). Repli discret si l'asset manque."""
    lab = QLabel()
    lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    chemin = DOSSIER_ASSETS / fichier
    pixmap = pixmap_svg(chemin, largeur) if chemin.exists() else QPixmap()
    if pixmap.isNull():
        lab.setText("(illustration indisponible)")
        lab.setStyleSheet("color:gray;")
    else:
        lab.setPixmap(pixmap)
    return lab


def titre_etape(texte: str) -> QLabel:
    lab = QLabel(texte)
    lab.setStyleSheet("font-weight:bold;font-size:15px;")
    return lab


def bouton_lien(libelle: str, url: str) -> QPushButton:
    """Bouton qui ouvre `url` dans le navigateur.

    `objectName` obligatoire : la feuille de style ne donne fond et bordure qu'aux
    boutons nommés (`theme.qss`), un bouton anonyme se peignait donc en gras noir sur
    blanc — indiscernable d'un paragraphe, et les deux assistants n'offraient aucune
    autre affordance de clic. L'icône « sortir du cadre » dit en plus ce que fait le
    clic (quitter l'app pour le navigateur), ce qu'aucune couleur ne porte ; le bleu
    reste réservé à « Suivant », seule sortie de l'étape.
    """
    btn = QPushButton(libelle)
    btn.setObjectName("secondary")
    chemin = icone_phosphor("arrow-square-out")
    icone = QIcon(icone_svg_teintee(chemin, C.INK700, _TAILLE_ICONE_LIEN).pixmap(
        _TAILLE_ICONE_LIEN, _TAILLE_ICONE_LIEN))
    # Le style natif passe l'icône en mode `Active` au focus clavier, où la feuille de
    # style recolore aussi le texte : sans ce pixmap, l'icône y resterait grise.
    icone.addPixmap(
        icone_svg_teintee(chemin, C.ACCENT_INK, _TAILLE_ICONE_LIEN).pixmap(
            _TAILLE_ICONE_LIEN, _TAILLE_ICONE_LIEN),
        QIcon.Mode.Active, QIcon.State.Off)
    btn.setIcon(icone)
    btn.setIconSize(QSize(_TAILLE_ICONE_LIEN, _TAILLE_ICONE_LIEN))
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
    return btn


def page_etape(fichier: str, titre: str, texte: str, url: str,
               libelle_lien: str) -> QWidget:
    """Étape « va sur ce site » : maquette, titre, explication, bouton d'ouverture."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.addWidget(illustration(fichier))
    lay.addWidget(titre_etape(titre))
    corps = QLabel(texte)
    corps.setWordWrap(True)
    lay.addWidget(corps)
    lay.addWidget(bouton_lien(libelle_lien, url), alignment=Qt.AlignmentFlag.AlignLeft)
    lay.addStretch()
    return w


# ── Gabarit (docs/54 §4.15) ─────────────────────────────────────────────────────

LARGEUR_CARTE_ASSISTANT = 520

_STYLE_ANNULER = (
    f"QPushButton {{ background: transparent; border: none; color: {C.INK600};"
    f" font-size: 14px; font-weight: 400; padding: 9px 12px; }}"
    f"QPushButton:hover {{ color: {C.INK900}; }}")


@dataclass(frozen=True)
class Champ:
    """Champ de saisie d'une étape. `secret` : saisie masquée (clé, token)."""
    cle: str
    libelle: str
    placeholder: str = ""
    aide: str = ""
    secret: bool = False


@dataclass(frozen=True)
class Etape:
    """Une étape de l'assistant. `action` (libellé du bouton) fait de l'étape celle
    qui **teste** : le bouton lance le test au lieu d'avancer, et seule la réussite
    mène à l'étape suivante. `fin` : l'étape de succès (bouton « Terminer »)."""
    titre: str
    texte: str = ""
    illustration: str | None = None
    lien: tuple[str, str] | None = None          # (libellé, url)
    champs: tuple[Champ, ...] = field(default_factory=tuple)
    action: str | None = None
    attente: str = ""
    fin: bool = False


class CorpsAssistant(QWidget):
    """Contenu d'un assistant, hébergeable dans n'importe quelle carte.

    Les sous-classes fournissent leurs `Etape`, et, pour l'étape qui teste,
    `_verifier(valeurs)` (message d'erreur ou None, sans réseau) et
    `_tester(valeurs)` — qui finit TOUJOURS par `_test_reussi()` ou
    `_test_echoue(message)`, appelés sur le thread UI."""

    termine = Signal(bool)   # True : « Terminer » après un test réussi
    annule = Signal()        # « Annuler » / « Retour »

    def __init__(self, titre: str, etapes: list[Etape], parent: QWidget | None = None, *,
                 etape: int = 0, libelle_annuler: str = "Annuler") -> None:
        super().__init__(parent)
        self.setObjectName("corpsAssistant")
        self._titre = titre
        self._etapes = list(etapes)
        self._succes = False
        self._en_test = False
        # Fermé (Échap, Retour) pendant un test : son verdict tardif ne doit rien
        # enregistrer — l'utilisateur a renoncé.
        self._abandonne = False
        self._champs: dict[str, QLineEdit] = {}
        self._statuts: list[QLabel] = []
        self._illustrations: list[QLabel | None] = []
        self._construire(libelle_annuler)
        depart = etape if 0 <= etape < self._index_fin() else 0
        self.aller(depart)

    # ── Construction ────────────────────────────────────────────────────────────

    def _construire(self, libelle_annuler: str) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        entete = QWidget(self)
        lay_entete = QVBoxLayout(entete)
        lay_entete.setContentsMargins(22, 20, 22, 0)
        lay_entete.setSpacing(10)
        ligne = QHBoxLayout()
        self.titre_assistant = QLabel(self._titre, entete)
        self.titre_assistant.setFont(QFont(SANS, 16, QFont.Weight.Bold))
        self.titre_assistant.setStyleSheet(f"color: {C.INK900}; font-size: 16px; font-weight: 700;")
        ligne.addWidget(self.titre_assistant, 1)
        self.numero = QLabel("", entete)
        self.numero.setStyleSheet(f"color: {C.INK600}; font-size: 12px;")
        ligne.addWidget(self.numero, 0, Qt.AlignmentFlag.AlignBottom)
        lay_entete.addLayout(ligne)
        segments = QHBoxLayout()
        segments.setSpacing(6)
        self._segments: list[QFrame] = []
        for _ in self._etapes:
            seg = QFrame(entete)
            seg.setFixedHeight(4)
            segments.addWidget(seg, 1)
            self._segments.append(seg)
        lay_entete.addLayout(segments)
        lay.addWidget(entete)

        zone = QWidget(self)
        lay_zone = QVBoxLayout(zone)
        lay_zone.setContentsMargins(22, 18, 22, 4)
        self._stack = QStackedWidget(zone)
        for etape in self._etapes:
            self._stack.addWidget(self._page(etape))
        lay_zone.addWidget(self._stack)
        lay.addWidget(zone, 1)

        filet = QFrame(self)
        filet.setFixedHeight(1)
        filet.setStyleSheet(f"background: {C.BORDER_SOFT};")
        lay.addSpacing(12)
        lay.addWidget(filet)

        pied = QHBoxLayout()
        pied.setContentsMargins(22, 16, 22, 20)
        pied.setSpacing(8)
        self._btn_annuler = QPushButton(libelle_annuler, self)
        self._btn_annuler.setObjectName("annulerAssistant")
        self._btn_annuler.setStyleSheet(_STYLE_ANNULER)
        self._btn_annuler.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_annuler.clicked.connect(self._annuler)
        pied.addWidget(self._btn_annuler)
        pied.addStretch(1)
        self._btn_prec = QPushButton("Précédent", self)
        self._btn_prec.setObjectName("secondary")
        self._btn_prec.clicked.connect(self._precedent)
        pied.addWidget(self._btn_prec)
        self._btn_suiv = QPushButton("Suivant", self)
        self._btn_suiv.setObjectName("primary")
        self._btn_suiv.setDefault(True)
        self._btn_suiv.clicked.connect(self._suivant)
        pied.addWidget(self._btn_suiv)
        lay.addLayout(pied)

    def _page(self, etape: Etape) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        image = illustration(etape.illustration) if etape.illustration else None
        self._illustrations.append(image)
        if image is not None:
            lay.addWidget(image)
            lay.addSpacing(10)
        titre = QLabel(etape.titre, page)
        titre.setObjectName("titreEtape")
        titre.setWordWrap(True)
        titre.setStyleSheet(f"color: {C.INK900}; font-size: 17px; font-weight: 700;")
        lay.addWidget(titre)
        if etape.texte:
            texte = QLabel(etape.texte, page)
            texte.setObjectName("texteEtape")
            texte.setWordWrap(True)
            texte.setStyleSheet(f"color: {C.INK700}; font-size: 14px; line-height: 1.5;")
            lay.addWidget(texte)
        if etape.lien is not None:
            libelle, url = etape.lien
            lay.addWidget(bouton_lien(libelle, url), 0, Qt.AlignmentFlag.AlignLeft)
        for champ in etape.champs:
            lab = QLabel(champ.libelle, page)
            lab.setStyleSheet(f"color: {C.INK700}; font-size: 13px; font-weight: 500;")
            lay.addWidget(lab)
            edit = QLineEdit(page)
            edit.setObjectName(f"champ_{champ.cle}")
            edit.setAccessibleName(champ.libelle)
            edit.setPlaceholderText(champ.placeholder)
            if champ.secret:
                edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.returnPressed.connect(self._suivant)
            lab.setBuddy(edit)
            lay.addWidget(edit)
            self._champs[champ.cle] = edit
            if champ.aide:
                aide = QLabel(champ.aide, page)
                aide.setWordWrap(True)
                aide.setStyleSheet(f"color: {C.INK600}; font-size: 12px;")
                lay.addWidget(aide)
        statut = QLabel("", page)
        statut.setObjectName("statutEtape")
        statut.setWordWrap(True)
        statut.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        statut.hide()
        lay.addWidget(statut)
        self._statuts.append(statut)
        lay.addStretch(1)
        return page

    # ── État ────────────────────────────────────────────────────────────────────

    def _index_fin(self) -> int:
        return next((i for i, e in enumerate(self._etapes) if e.fin), len(self._etapes))

    def index(self) -> int:
        return self._stack.currentIndex()

    def etape(self) -> Etape:
        return self._etapes[self.index()]

    def champ(self, cle: str) -> QLineEdit:
        return self._champs[cle]

    def valeurs(self) -> dict[str, str]:
        return {cle: edit.text().strip() for cle, edit in self._champs.items()}

    def statut(self) -> QLabel:
        """Ligne d'état de l'étape affichée (attente, erreur)."""
        return self._statuts[self.index()]

    def reussi(self) -> bool:
        return self._succes

    def abandonner(self) -> None:
        """L'hôte a fermé l'assistant : un test en vol sera ignoré à son retour."""
        self._abandonne = True
        self._en_test = False

    def abandonne(self) -> bool:
        return self._abandonne

    # ── Navigation ──────────────────────────────────────────────────────────────

    def aller(self, index: int) -> None:
        """L'étape de succès n'est jamais atteinte sans test réussi : elle affirme
        « Connexion réussie » — la montrer après un échec mentirait (défaut du
        2026-09-02 sur les maquettes d'arrivée)."""
        if self._etapes[index].fin and not self._succes:
            return
        self._stack.setCurrentIndex(index)
        self._maj_navigation()

    def _precedent(self) -> None:
        i = self.index()
        if i > 0 and not self.etape().fin and not self._en_test:
            self.aller(i - 1)

    def _suivant(self) -> None:
        if self._en_test:
            return
        etape = self.etape()
        if etape.fin:
            self.termine.emit(True)
        elif etape.action:
            self._lancer_test()
        elif self.index() + 1 < len(self._etapes):
            self.aller(self.index() + 1)

    def _annuler(self) -> None:
        self.annule.emit()

    def _maj_navigation(self) -> None:
        i = self.index()
        etape = self._etapes[i]
        self.numero.setText(f"Étape {i + 1} sur {len(self._etapes)}")
        for k, seg in enumerate(self._segments):
            seg.setStyleSheet(
                f"background: {C.ACCENT if k <= i else C.BORDER}; border-radius: 2px;")
        visible_prec = i > 0 and not etape.fin
        self._btn_prec.setVisible(visible_prec)
        self._btn_prec.setEnabled(visible_prec and not self._en_test)
        self._btn_suiv.setText("Terminer" if etape.fin else (etape.action or "Suivant"))
        self._btn_suiv.setEnabled(not self._en_test)
        self._btn_annuler.setVisible(not etape.fin)
        self._btn_annuler.setEnabled(not self._en_test)
        cible = self._champs.get(etape.champs[0].cle) if etape.champs else None
        if cible is not None:
            cible.setFocus()

    # ── Test ────────────────────────────────────────────────────────────────────

    def _afficher_statut(self, texte: str, erreur: bool = False) -> None:
        statut = self.statut()
        statut.setText(texte)
        statut.setStyleSheet(
            f"color: {C.DANGER if erreur else C.ACCENT_INK}; font-size: 13px;")
        statut.setVisible(bool(texte))

    def _lancer_test(self) -> None:
        valeurs = self.valeurs()
        erreur = self._verifier(valeurs)
        if erreur:
            self._afficher_statut(erreur, erreur=True)
            return
        self._succes = False
        self._en_test = True
        self._afficher_statut(self.etape().attente)
        self._maj_navigation()
        self._tester(valeurs)

    def _test_reussi(self) -> None:
        self._en_test = False
        self._afficher_statut("")
        # Drapeau posé AVANT de naviguer : `aller` refuse l'étape de succès sans lui.
        self._succes = True
        self.aller(min(self.index() + 1, len(self._etapes) - 1))

    def _test_echoue(self, message: str) -> None:
        self._en_test = False
        self._succes = False
        self._afficher_statut(message, erreur=True)
        self._maj_navigation()

    # ── À fournir par les sous-classes ─────────────────────────────────────────

    def _verifier(self, valeurs: dict[str, str]) -> str | None:  # pragma: no cover
        return None

    def _tester(self, valeurs: dict[str, str]) -> None:  # pragma: no cover
        self._test_reussi()


class FenetreAssistant(CarteFlottante):
    """Un assistant ouvert **seul**, en overlay de la fenêtre (Préférences, panneau
    d'une réunion). « Terminer » = `accept`, « Annuler » = `reject`.

    Les attributs du corps sont lisibles directement sur la fenêtre (`_stack`,
    `_btn_suiv`, `champ()`…) : les appelants et les tests écrits avant le gabarit
    continuent de parler à l'assistant comme à un seul objet."""

    def __init__(self, assistant: CorpsAssistant, parent: QWidget | None,
                 titre_fenetre: str) -> None:
        super().__init__(parent, largeur_carte=LARGEUR_CARTE_ASSISTANT)
        self.setWindowTitle(f"{titre_fenetre} — debriefMeet")
        self.assistant = assistant
        # L'assistant porte ses marges (celles de la maquette) : la carte n'en ajoute pas.
        self.corps.setContentsMargins(0, 0, 0, 0)
        self.corps.setSpacing(0)
        self.corps.addWidget(assistant)
        assistant.termine.connect(lambda ok: self.accept() if ok else self.reject())
        assistant.annule.connect(self.reject)

    def done(self, code: int) -> None:  # noqa: D401 — override Qt
        # Échap ferme la carte même pendant un test (« Annuler » est grisé, pas la
        # touche) : le succès tardif enregistrait alors quand même la connexion.
        if code != self.DialogCode.Accepted:
            self.assistant.abandonner()
        super().done(code)

    def __getattr__(self, nom: str):
        assistant = self.__dict__.get("assistant")
        if assistant is None:
            raise AttributeError(nom)
        return getattr(assistant, nom)
