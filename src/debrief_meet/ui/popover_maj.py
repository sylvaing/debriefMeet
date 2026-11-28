"""Popover de mise à jour (docs/54 §4.13) — ancré sous le badge de la barre du haut.

Jamais une fenêtre qui s'impose : c'est un widget **enfant** de la fenêtre principale
(comme les overlays de docs/50), posé sous le badge, refermé par un clic ailleurs ou
Échap. Il ne décide rien : il affiche l'état que lui donne `ui/maj_actions.ControleurMaj`
et émet un signal par bouton.

États (maquette `Main.dc.html` vue `maj` et `MajCas.dc.html`) :
- DISPONIBLE : versions, « Nouveautés » (lien vers les notes de la Release — le
  manifeste de docs/53 ne porte que `notes_url`, pas le texte des notes), *Plus tard* /
  *Télécharger et installer* ; variante **manuelle** (Linux : commande `apt install` +
  *Ouvrir la page de téléchargement ↗* ; macOS non inscriptible ou sources : la page).
- TELECHARGEMENT : jauge + « N % — la signature est vérifiée à la fin… ».
- PRET : *À la fermeture* / *Redémarrer maintenant* (vert).
- ECHEC : *Télécharger depuis le site ↗* / *Réessayer*.
- REUNION : badge inactif, pas de popover.
"""
from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.theme import C, MONO

LARGEUR = 360       # maquette : 340 ; « À la fermeture » + « Redémarrer maintenant » y sont rognés en IBM Plex rendu par Qt
MARGE = 20            # padding horizontal de la carte (maquette : 18px 20px)
ECART_BADGE = 12      # maquette : popover à top 46 px sous un badge de 34 px


class EtatMaj(Enum):
    CACHE = "cache"
    DISPONIBLE = "disponible"
    TELECHARGEMENT = "telechargement"
    PRET = "pret"
    ECHEC = "echec"
    REUNION = "reunion"     # badge inactif « X après la réunion »


# Libellés exacts de la maquette (repris par les tests).
PLUS_TARD = "Plus tard"
TELECHARGER = "Télécharger et installer"
A_LA_FERMETURE = "À la fermeture"
REDEMARRER = "Redémarrer maintenant"
REESSAYER = "Réessayer"
DEPUIS_LE_SITE = "Télécharger depuis le site ↗"
PAGE_TELECHARGEMENT = "Ouvrir la page de téléchargement ↗"
NOTES = "Voir les notes de version ↗"


def commande_apt(nom_deb: str) -> str:
    return f"sudo apt install ./{nom_deb}"


_STYLE = f"""
QFrame#popoverMaj {{ background: {C.SURFACE}; border: 1px solid {C.BORDER}; border-radius: 12px; }}
QLabel#popTitre {{ font-size: 16px; font-weight: 700; color: {C.INK900}; }}
QLabel#popTexte {{ font-size: 13px; color: {C.INK600}; }}
QLabel#popCorps {{ font-size: 13px; color: {C.INK700}; }}
QLabel#popNote {{ font-size: 12px; color: {C.INK600}; }}
QFrame#popNouveautes {{ background: {C.SUNKEN}; border: none; border-radius: 8px; }}
QLabel#popNouveautesTitre {{ font-size: 13px; font-weight: 600; color: {C.INK700}; }}
QPushButton#popLien {{ background: transparent; border: none; color: {C.ACCENT_INK};
    font-size: 13px; padding: 0; text-align: left; }}
QPushButton#popLien:hover {{ text-decoration: underline; }}
QLineEdit#popCommande {{ font-family: '{MONO}'; font-size: 12px; color: {C.INK700};
    background: {C.SUNKEN}; border: 1px solid {C.BORDER_SOFT}; border-radius: 6px; padding: 8px 10px; }}
QPushButton#popSecondaire {{ background: {C.SURFACE}; color: {C.INK900}; border: 1px solid {C.BORDER_CONTROL};
    border-radius: 8px; height: 36px; padding: 0 14px; font-size: 14px; font-weight: 400; }}
QPushButton#popSecondaire:hover {{ border-color: {C.ACCENT}; color: {C.ACCENT_INK}; }}
QPushButton#popSecondaire:disabled {{ color: {C.INK300}; border-color: {C.BORDER}; }}
QPushButton#popPrincipal {{ background: {C.ACCENT}; color: #FFFFFF; border: none;
    border-radius: 8px; height: 36px; padding: 0 14px; font-size: 14px; font-weight: 600; }}
QPushButton#popPrincipal:hover {{ background: {C.ACCENT_INK}; }}
QPushButton#popSucces {{ background: {C.SUCCESS_INK}; color: #FFFFFF; border: none;
    border-radius: 8px; height: 36px; padding: 0 14px; font-size: 14px; font-weight: 600; }}
QProgressBar#popJauge {{ background: {C.ACCENT_SOFT}; border: none; border-radius: 4px; }}
QProgressBar#popJauge::chunk {{ background: {C.ACCENT}; border-radius: 4px; }}
"""


class PopoverMaj(QFrame):
    plus_tard = Signal()
    installer = Signal()          # « Télécharger et installer » et « Réessayer »
    a_la_fermeture = Signal()
    redemarrer = Signal()
    ouvrir_site = Signal()        # page de la release (site, téléchargement, notes)
    ferme = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("popoverMaj")
        self.setAccessibleName("Mise à jour")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(_STYLE)
        self.setFixedWidth(LARGEUR)
        ombre = QGraphicsDropShadowEffect(self)
        ombre.setBlurRadius(40)
        ombre.setOffset(0, 16)
        ombre.setColor(QColor(16, 24, 40, 46))
        self.setGraphicsEffect(ombre)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(MARGE, 18, MARGE, 18)
        self._lay.setSpacing(12)
        self._ancre: QWidget | None = None
        self.boutons: dict[str, QPushButton] = {}
        self.jauge: QProgressBar | None = None
        self.commande: QLineEdit | None = None
        self.etat: EtatMaj = EtatMaj.CACHE
        self.hide()

    # ── Contenu ─────────────────────────────────────────────────────────────

    def afficher(self, etat: EtatMaj, *, version: str, version_installee: str, pct: int = 0,
                 manuel: bool = False, linux: bool = False, nom_deb: str = "",
                 a_la_fermeture_choisie: bool = False, note: str = "") -> None:
        """(Re)construit le contenu pour `etat`. Ne montre pas le popover."""
        self._vider()
        self.etat = etat
        if etat is EtatMaj.DISPONIBLE and manuel:
            self._construire_manuel(version, linux, nom_deb)
        elif etat is EtatMaj.DISPONIBLE:
            self._construire_disponible(version, version_installee)
        elif etat is EtatMaj.TELECHARGEMENT:
            self._construire_telechargement(version, pct)
        elif etat is EtatMaj.PRET:
            self._construire_pret(version, a_la_fermeture_choisie)
        elif etat is EtatMaj.ECHEC:
            self._construire_echec(version_installee)
        if note:
            self._lay.addWidget(self._label(note, "popNote"))
        if self.isVisible():
            # Reconstruit carte ouverte (progression, échec…) : un enfant ajouté à un
            # parent visible n'est montré qu'au tour de boucle suivant, et d'ici là le
            # layout le compte pour rien — la carte serait dimensionnée trop petite.
            for enfant in self.findChildren(QWidget):
                if not enfant.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
                    enfant.show()
        self.adjustSize()
        self._placer()

    def _construire_disponible(self, version: str, installee: str) -> None:
        self._entete(f"debriefMeet {version} est disponible",
                     f"Vous utilisez la {installee}. Vos réunions et réglages sont conservés.")
        bloc = QFrame(self)
        bloc.setObjectName("popNouveautes")
        lay = QVBoxLayout(bloc)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        titre = QLabel("Nouveautés", bloc)
        titre.setObjectName("popNouveautesTitre")
        lay.addWidget(titre)
        lien = QPushButton(NOTES, bloc)
        lien.setObjectName("popLien")
        lien.setCursor(Qt.CursorShape.PointingHandCursor)
        lien.clicked.connect(self.ouvrir_site)
        self.boutons[NOTES] = lien
        lay.addWidget(lien, 0, Qt.AlignmentFlag.AlignLeft)
        self._lay.addWidget(bloc)
        self._rangee((PLUS_TARD, "popSecondaire", self.plus_tard),
                     (TELECHARGER, "popPrincipal", self.installer))

    def _construire_manuel(self, version: str, linux: bool, nom_deb: str) -> None:
        self._lay.addWidget(self._label(f"debriefMeet {version} est disponible", "popTitre"))
        if linux:
            self._lay.addWidget(self._label(
                "Sous Linux, la mise à jour s'installe avec le nouveau paquet .deb, "
                "puis on relance l'app.", "popCorps"))
            # Champ en lecture seule plutôt qu'un QLabel : il défile horizontalement
            # (maquette : `overflow-x: auto`) et se sélectionne/copie d'un bloc.
            commande = QLineEdit(commande_apt(nom_deb), self)
            commande.setObjectName("popCommande")
            commande.setReadOnly(True)
            commande.setCursorPosition(0)
            commande.setFixedWidth(LARGEUR - 2 * MARGE - 2)
            commande.setAccessibleName("Commande d'installation")
            self.commande = commande
            self._lay.addWidget(commande)
        else:
            self._lay.addWidget(self._label(
                "Cette installation ne peut pas être remplacée automatiquement (dossier "
                "protégé ou exécution depuis les sources) : installez la nouvelle version "
                "depuis la page de téléchargement.", "popCorps"))
        self._rangee((PLUS_TARD, "popSecondaire", self.plus_tard),
                     (PAGE_TELECHARGEMENT, "popPrincipal", self.ouvrir_site))

    def _construire_telechargement(self, version: str, pct: int) -> None:
        self._lay.addWidget(self._label(f"Téléchargement de la {version}…", "popTitre"))
        jauge = QProgressBar(self)
        jauge.setObjectName("popJauge")
        jauge.setRange(0, 100)
        jauge.setValue(max(0, min(100, int(pct))))
        jauge.setTextVisible(False)
        jauge.setFixedHeight(8)
        jauge.setAccessibleName("Progression du téléchargement")
        self.jauge = jauge
        self._lay.addWidget(jauge)
        self._lay.addWidget(self._label(
            f"{int(pct)} % — la signature est vérifiée à la fin. "
            "Vous pouvez continuer à travailler.", "popTexte"))

    def _construire_pret(self, version: str, a_la_fermeture_choisie: bool) -> None:
        self._entete("Prête à installer",
                     f"debriefMeet va se fermer puis se relancer en {version}, en quelques secondes.")
        if a_la_fermeture_choisie:
            self._lay.addWidget(self._label(
                "Elle sera installée quand vous quitterez debriefMeet.", "popNote"))
        self._rangee((A_LA_FERMETURE, "popSecondaire", self.a_la_fermeture),
                     (REDEMARRER, "popSucces", self.redemarrer))
        self.boutons[A_LA_FERMETURE].setEnabled(not a_la_fermeture_choisie)

    def _construire_echec(self, installee: str) -> None:
        self._lay.addWidget(self._label("La mise à jour n'a pas pu être installée", "popTitre"))
        self._lay.addWidget(self._label(
            "Le téléchargement a été interrompu ou le fichier n'a pas passé la vérification "
            f"de signature. Rien n'a été modifié : debriefMeet {installee} fonctionne normalement.",
            "popCorps"))
        self._rangee((DEPUIS_LE_SITE, "popSecondaire", self.ouvrir_site),
                     (REESSAYER, "popPrincipal", self.installer))

    # ── Briques ─────────────────────────────────────────────────────────────

    def _label(self, texte: str, nom: str, wrap: bool = True) -> QLabel:
        label = QLabel(texte, self)
        label.setObjectName(nom)
        label.setWordWrap(wrap)
        label.setFixedWidth(LARGEUR - 2 * MARGE - 2)
        return label

    def _entete(self, titre: str, texte: str) -> None:
        bloc = QVBoxLayout()
        bloc.setSpacing(4)
        bloc.addWidget(self._label(titre, "popTitre"))
        bloc.addWidget(self._label(texte, "popTexte"))
        self._lay.addLayout(bloc)

    def _rangee(self, *specs: tuple[str, str, Signal]) -> None:
        """Boutons alignés à droite ; s'ils ne tiennent pas sur une ligne, chacun passe
        sur la sienne, toujours à droite (le `flex-wrap` + `flex-end` de la maquette)."""
        boutons = []
        for libelle, style, signal in specs:
            bouton = QPushButton(libelle, self)
            bouton.setObjectName(style)
            bouton.setCursor(Qt.CursorShape.PointingHandCursor)
            bouton.setFixedHeight(36)
            bouton.clicked.connect(signal)
            bouton.ensurePolished()
            self.boutons[libelle] = bouton
            boutons.append(bouton)
        espacement = 8
        largeur = sum(b.sizeHint().width() for b in boutons) + espacement * (len(boutons) - 1)
        if largeur <= LARGEUR - 2 * MARGE - 2:
            lay = QHBoxLayout()
            lay.setSpacing(espacement)
            lay.addStretch(1)
            for bouton in boutons:
                lay.addWidget(bouton)
            self._lay.addLayout(lay)
            return
        colonne = QVBoxLayout()
        colonne.setSpacing(espacement)
        for bouton in boutons:
            colonne.addWidget(bouton, 0, Qt.AlignmentFlag.AlignRight)
        self._lay.addLayout(colonne)

    def _vider(self) -> None:
        self.boutons = {}
        self.jauge = None
        self.commande = None
        while self._lay.count():
            item = self._lay.takeAt(0)
            self._detruire(item)

    def _detruire(self, item) -> None:
        if item.widget() is not None:
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout() is not None:
            sous = item.layout()
            while sous.count():
                self._detruire(sous.takeAt(0))
            sous.deleteLater()

    def libelles_boutons(self) -> list[str]:
        """Boutons du bas, dans l'ordre (hors lien « notes »)."""
        return [b for b in self.boutons if b != NOTES]

    # ── Ouverture / fermeture ───────────────────────────────────────────────

    def ouvrir(self, ancre: QWidget) -> None:
        if self._ancre is not None and self._ancre is not ancre:
            self._ancre.removeEventFilter(self)
        self._ancre = ancre
        ancre.installEventFilter(self)
        fenetre = ancre.window()
        if self.parentWidget() is not fenetre:
            self.setParent(fenetre)
        fenetre.installEventFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._placer()
        self.show()
        self.raise_()

    def fermer(self) -> None:
        if self.isHidden():
            return
        self.hide()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.ferme.emit()

    def est_ouvert(self) -> bool:
        return not self.isHidden()

    def _placer(self) -> None:
        """Bord droit aligné sur celui du badge, 12 px sous lui (maquette)."""
        ancre = self._ancre
        parent = self.parentWidget()
        if ancre is None or parent is None:
            return
        bas_droite = ancre.mapTo(parent, QPoint(ancre.width(), ancre.height()))
        x = max(8, min(bas_droite.x() - self.width(), parent.width() - self.width() - 8))
        self.move(x, bas_droite.y() + ECART_BADGE)

    def eventFilter(self, objet: QObject, evenement: QEvent) -> bool:
        type_ = evenement.type()
        if objet is self.parentWidget() and type_ == QEvent.Type.Resize:
            self._placer()
        if self.isHidden():
            return False
        if objet is self._ancre and type_ == QEvent.Type.Hide:
            # Badge masqué (passage aux Préférences, plus de mise à jour) : une carte
            # ancrée sur rien ne doit pas rester en l'air.
            self.fermer()
            return False
        if type_ == QEvent.Type.MouseButtonPress and isinstance(objet, QWidget):
            pos = evenement.globalPosition().toPoint()
            if not self._contient(self, pos) and not (self._ancre and self._contient(self._ancre, pos)):
                # Le clic sur le badge lui-même est laissé au badge (bascule) ; tout
                # autre clic hors de la carte la referme.
                self.fermer()
        elif type_ == QEvent.Type.KeyPress and evenement.key() == Qt.Key.Key_Escape:
            self.fermer()
            return True
        return False

    @staticmethod
    def _contient(widget: QWidget, pos_globale: QPoint) -> bool:
        return widget.isVisible() and widget.rect().contains(widget.mapFromGlobal(pos_globale))
