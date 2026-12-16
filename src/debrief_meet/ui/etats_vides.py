"""États vides de la fenêtre (docs/54 §4.10 ; maquettes `EtatsVides`, `RechercheVide`).

- `VoletAucuneReunion` : le volet liste quand il n'existe encore aucune réunion.
- `MessageListeVide` : le volet quand la recherche ou le filtre ne laisse rien
  (« Aucune réunion ne contient « … » » + Effacer la recherche ; « Tout a son
  compte-rendu » + Voir toutes les réunions).
- `PanneauPremiereReunion` : le panneau de droite « Votre première réunion » (3
  gestes, raccourci RÉEL de la config) + l'encart « Connectez votre agenda BlueMind »
  tant que BlueMind n'est pas configuré.

Ces widgets n'exécutent rien : ils émettent un signal que la vue câble.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.theme import C, MONO, SANS

# Message du filtre vide, par filtre (le message du filtre « À associer » n'est pas
# dans la maquette : décidé ici, docs/54 §10 chantier 9).
TEXTES_FILTRE_VIDE = {
    "sans_cr": ("Tout a son compte-rendu", "Aucune réunion ne reste à traiter."),
    "non_associees": ("Toutes les réunions sont associées",
                      "Chacune est reliée à son événement BlueMind."),
}


def _icone(nom: str, couleur: str, taille: int) -> QLabel:
    lab = QLabel()
    lab.setFixedSize(taille, taille)
    lab.setPixmap(icone_svg_teintee(icone_phosphor(nom), couleur, taille).pixmap(taille, taille))
    return lab


def _label(texte: str, style: str, centre: bool = True) -> QLabel:
    lab = QLabel(texte)
    lab.setWordWrap(True)
    if centre:
        lab.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    lab.setStyleSheet(style)
    return lab


class VoletAucuneReunion(QWidget):
    """« Aucune réunion pour l'instant » — remplace filtres, aide et liste."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("voletAucuneReunion")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 32, 32, 32)
        lay.setSpacing(8)
        lay.addStretch(1)
        lay.addWidget(_icone("users-three", C.INK300, 40), 0, Qt.AlignmentFlag.AlignHCenter)
        self.titre = _label("Aucune réunion pour l'instant",
                            f"color: {C.INK900}; font-size: 14px; font-weight: 600;")
        lay.addWidget(self.titre)
        # Pas d'alignement sur l'item : un QLabel à retour à la ligne aligné ne reçoit
        # que la hauteur de son `sizeHint` (texte rogné à la 2ᵉ ligne).
        texte = _label("Vos réunions apparaîtront ici dès la fin de leur enregistrement.",
                       f"color: {C.INK600}; font-size: 14px;")
        lay.addWidget(texte)
        lay.addStretch(1)


class MessageListeVide(QWidget):
    """Recherche ou filtre sans résultat : titre, explication, un bouton."""

    action = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("messageListeVide")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(6)
        lay.addStretch(1)
        self.icone = _icone("check-circle", C.SUCCESS_INK, 32)
        lay.addWidget(self.icone, 0, Qt.AlignmentFlag.AlignHCenter)
        self.titre = _label("", f"color: {C.INK900}; font-size: 14px; font-weight: 600;")
        lay.addWidget(self.titre)
        self.texte = _label("", f"color: {C.INK600}; font-size: 14px;")
        lay.addWidget(self.texte)
        lay.addSpacing(8)
        self.bouton = QPushButton("", self)
        self.bouton.setObjectName("secondary")
        self.bouton.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bouton.clicked.connect(self.action)
        lay.addWidget(self.bouton, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)

    def afficher_recherche(self, texte: str) -> None:
        self.icone.hide()
        self.titre.setText(f"Aucune réunion ne contient « {texte} »")
        self.texte.setText("La recherche porte sur les titres des réunions.")
        self.bouton.setText("Effacer la recherche")

    def afficher_filtre(self, filtre: str) -> None:
        titre, texte = TEXTES_FILTRE_VIDE.get(filtre, ("Aucune réunion", ""))
        self.icone.show()
        self.titre.setText(titre)
        self.texte.setText(texte)
        self.bouton.setText("Voir toutes les réunions")


class _Etape(QWidget):
    def __init__(self, numero: int, titre: str, texte: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        rond = QLabel(str(numero))
        rond.setFixedSize(28, 28)
        rond.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rond.setStyleSheet(f"background: {C.ACCENT_SOFT}; color: {C.ACCENT_INK};"
                           f" border-radius: 14px; font-size: 14px; font-weight: 700;")
        lay.addWidget(rond, 0, Qt.AlignmentFlag.AlignTop)
        colonne = QVBoxLayout()
        colonne.setSpacing(2)
        self.titre = QLabel(titre)
        self.titre.setStyleSheet(f"color: {C.INK900}; font-size: 14px; font-weight: 600;")
        colonne.addWidget(self.titre)
        self.texte = QLabel(texte)
        self.texte.setWordWrap(True)
        self.texte.setTextFormat(Qt.TextFormat.RichText)
        self.texte.setStyleSheet(f"color: {C.INK600}; font-size: 14px;")
        colonne.addWidget(self.texte)
        lay.addLayout(colonne, 1)


def texte_etape_demarrer(raccourci: str, icone: str) -> str:
    """Étape 1 : « Bouton ci-dessus, icône de la barre de menus, ou ⌃⌥⌘R. » — le
    raccourci est celui de la config ; désactivé (vide), il n'est pas cité."""
    if raccourci:
        moyens = (f"Bouton ci-dessus, {icone}, ou <span style=\"font-family: '{MONO}';"
                  f" color: {C.INK900};\">{raccourci}</span>.")
    else:
        moyens = f"Bouton ci-dessus, ou {icone}."
    return f"{moyens} Votre micro et le son de la visio sont captés séparément."


class PanneauPremiereReunion(QWidget):
    """« Votre première réunion » — panneau de droite tant qu'aucune réunion n'existe."""

    connecter_agenda = Signal()
    importer_demande = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("panneauPremiereReunion")
        externe = QVBoxLayout(self)
        externe.setContentsMargins(56, 48, 56, 48)
        externe.addStretch(1)
        bloc = QWidget(self)
        bloc.setMaximumWidth(560)
        lay = QVBoxLayout(bloc)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(28)

        tete = QVBoxLayout()
        tete.setSpacing(6)
        titre = QLabel("Votre première réunion")
        titre.setFont(QFont(SANS, 24, QFont.Weight.Bold))
        titre.setStyleSheet(f"color: {C.INK900}; font-size: 24px; font-weight: 700;")
        tete.addWidget(titre)
        sous = QLabel("Trois gestes, et le compte-rendu est prêt à coller.")
        sous.setStyleSheet(f"color: {C.INK600}; font-size: 14px;")
        tete.addWidget(sous)
        lay.addLayout(tete)

        etapes = QVBoxLayout()
        etapes.setSpacing(18)
        self.etape_demarrer = _Etape(1, "Démarrez au début de la visio", "", bloc)
        etapes.addWidget(self.etape_demarrer)
        etapes.addWidget(_Etape(2, "Arrêtez à la fin",
                                "La réunion apparaît dans la liste, avec son audio.", bloc))
        etapes.addWidget(_Etape(3, "Générez le compte-rendu",
                                "Un clic, puis « Copier le CR » pour le coller dans "
                                "Pipedrive ou un mail.", bloc))
        lay.addLayout(etapes)

        self.lien_import = QLabel(
            "Déjà un enregistrement, sur un téléphone par exemple ? "
            f'<a href="#importer" style="color: {C.ACCENT_INK}; font-weight: 600;'
            ' text-decoration: none;">Importer un enregistrement</a>')
        self.lien_import.setWordWrap(True)
        self.lien_import.setStyleSheet(f"color: {C.INK600}; font-size: 14px;")
        # Atteignable au clavier, comme un bouton (les liens d'un QLabel ne le sont pas
        # avec les seuls drapeaux par défaut).
        self.lien_import.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                                 | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.lien_import.linkActivated.connect(lambda _lien: self.importer_demande.emit())
        lay.addWidget(self.lien_import)

        self.encart_agenda = QFrame(bloc)
        self.encart_agenda.setObjectName("encartAgenda")
        self.encart_agenda.setStyleSheet(
            f"QFrame#encartAgenda {{ border: 1px solid {C.BORDER}; border-radius: 10px;"
            f" background: {C.HEADER}; }}")
        lay_encart = QHBoxLayout(self.encart_agenda)
        lay_encart.setContentsMargins(16, 14, 16, 14)
        lay_encart.setSpacing(14)
        lay_encart.addWidget(_icone("calendar-check", C.ACCENT, 20))
        texte = QLabel("Connectez votre agenda BlueMind : rappel avant chaque réunion, "
                       "titre et participants repris dans le CR.")
        texte.setWordWrap(True)
        texte.setStyleSheet(f"color: {C.INK700}; font-size: 14px; border: none;"
                            " background: transparent;")
        lay_encart.addWidget(texte, 1)
        self.bouton_connecter = QPushButton("Connecter", self.encart_agenda)
        self.bouton_connecter.setObjectName("lienConnecterAgenda")
        self.bouton_connecter.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bouton_connecter.setStyleSheet(
            f"QPushButton#lienConnecterAgenda {{ background: transparent; border: none;"
            f" color: {C.ACCENT_INK}; font-size: 14px; font-weight: 600; padding: 4px; }}"
            f"QPushButton#lienConnecterAgenda:hover {{ color: {C.ACCENT};"
            f" text-decoration: underline; }}")
        self.bouton_connecter.clicked.connect(self.connecter_agenda)
        lay_encart.addWidget(self.bouton_connecter)
        lay.addWidget(self.encart_agenda)

        externe.addWidget(bloc)
        externe.addStretch(1)

    def afficher(self, *, raccourci: str, icone: str, agenda_connecte: bool) -> None:
        self.etape_demarrer.texte.setText(texte_etape_demarrer(raccourci, icone))
        self.encart_agenda.setVisible(not agenda_connecte)
