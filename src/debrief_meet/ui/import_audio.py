"""Import d'un fichier audio : choix du fichier, feuille, conversion (#26).

`demander_import` est le point d'entrée : il mène tout le parcours et rend la réunion
créée, ou None. Il ne sait rien de la liste ni des traitements — c'est `ReunionView` qui
sélectionne la réunion et lance la transcription.

ffmpeg tourne dans un `QThread` (analyse puis conversion, jamais en même temps). Fermer
la feuille, ou quitter l'application pendant qu'elle est ouverte, tue ffmpeg et ne laisse
rien derrière.
"""
from __future__ import annotations

import logging
import sys
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (
    QDate,
    QDateTime,
    QMimeData,
    QObject,
    QRect,
    Qt,
    QThread,
    QTime,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core.arret_threads import arreter_thread
from debrief_meet.core.ffmpeg import Annulation, OperationAnnulee
from debrief_meet.core.fichiers import ErreurFfmpegIntrouvable, formater_duree
from debrief_meet.core.import_audio import (
    EXTENSIONS,
    FORMATS_LISIBLES,
    AnalyseFichier,
    ErreurFichierIllisible,
    ErreurImport,
    ErreurSansAudio,
    analyser,
    importer,
    titre_propose,
)
from debrief_meet.ui import dialogues
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.textes_file import note_avant_ajout
from debrief_meet.ui.theme import C, MONO

logger = logging.getLogger(__name__)

AIDE_DATE = ("D’après le fichier, à vérifier. Elles servent à retrouver l’événement BlueMind "
             "et ne pourront plus être changées.")
ERREUR_DATE_FUTURE = "Cette date est dans le futur."
NOTE_MISTRAL = "L’audio est envoyé à Mistral."
NOTE_LOCAL = "Sur cet ordinateur, rien n’est envoyé."
NOTE_SANS_CLE = "Aucune clé Mistral configurée. L’import reste possible."


@dataclass(frozen=True)
class ReunionImportee:
    chemin: Path          # son `transcription.md`
    transcrire: bool


# ── Choix et dépôt du fichier ───────────────────────────────────────────────────

def filtre_fichiers() -> str:
    extensions = list(EXTENSIONS)
    if sys.platform.startswith("linux"):     # le sélecteur GTK distingue « .MP3 » de « .mp3 »
        extensions += [e.upper() for e in EXTENSIONS]
    return f"Audio et vidéo ({' '.join(f'*.{e}' for e in extensions)});;Tous les fichiers (*)"


def choisir_fichier(parent: QWidget | None) -> Path | None:
    chemin, _filtre = QFileDialog.getOpenFileName(
        parent, "Importer un enregistrement", "", filtre_fichiers())
    return Path(chemin) if chemin else None


def fichiers_deposes(mime: QMimeData) -> list[Path]:
    return [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]


def refuser_plusieurs_fichiers(parent: QWidget, nombre: int) -> None:
    dialogues.avertir(
        parent, titre="Importez un fichier à la fois",
        description=f"Vous avez déposé {nombre} fichiers. Aucun n’a été importé.",
        label_fermer="OK")


class VoileDepot(QWidget):
    """Retour visuel pendant qu'un fichier survole la page. Transparent à la souris :
    c'est la page qui reste la cible du dépôt."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addStretch(1)
        icone = QLabel(self)
        icone.setPixmap(icone_svg_teintee(
            icone_phosphor("download-simple"), C.ACCENT, 44).pixmap(44, 44))
        lay.addWidget(icone, 0, Qt.AlignmentFlag.AlignHCenter)
        for texte, style in (
                ("Déposez l’enregistrement ici",
                 f"color: {C.INK900}; font-size: 20px; font-weight: 700;"),
                ("Audio ou vidéo, un fichier à la fois.\nL’original n’est pas modifié.",
                 f"color: {C.INK700}; font-size: 14px;")):
            label = QLabel(texte, self)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet(f"{style} background: transparent;")
            lay.addWidget(label)
        lay.addStretch(1)
        self.hide()

    def montrer(self) -> None:
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()

    def paintEvent(self, _event) -> None:  # noqa: N802 — override Qt
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(238, 241, 254, 247))
        p.setPen(QPen(QColor(C.ACCENT), 2, Qt.PenStyle.DashLine))
        p.drawRoundedRect(QRect(self.rect()).adjusted(20, 20, -20, -20), 14, 14)


# ── Travail de fond ─────────────────────────────────────────────────────────────

class _Worker(QObject):
    """Exécute `tache(avancement)` dans son thread et en rend compte par signaux."""
    avancement = Signal(float)
    reussi = Signal(object)
    echoue = Signal(object)      # l'exception

    def __init__(self, tache: Callable[[Callable[[float], None]], object]) -> None:
        super().__init__()
        self._tache = tache

    @Slot()
    def executer(self) -> None:
        try:
            resultat = self._tache(self.avancement.emit)
        except OperationAnnulee:
            return
        except Exception as exc:  # noqa: BLE001 — remonté à l'UI, jamais de crash
            if not isinstance(exc, (ErreurImport, ErreurFfmpegIntrouvable, OSError)):
                # Trace sans le message, qui pourrait citer le fichier.
                logger.error("Import audio : erreur inattendue %s\n%s", type(exc).__name__,
                             "".join(traceback.format_tb(exc.__traceback__)))
            self.echoue.emit(exc)
        else:
            self.reussi.emit(resultat)


# ── Feuille ─────────────────────────────────────────────────────────────────────

class _ChampSansMolette:
    """La molette ne change pas la date : elle ne sera plus modifiable ensuite."""

    def wheelEvent(self, event) -> None:  # noqa: N802 — override Qt
        event.ignore()


class _ChampDate(_ChampSansMolette, QDateEdit):
    pass


class _ChampHeure(_ChampSansMolette, QTimeEdit):
    pass


def _style_champ(type_qt: str, erreur: bool = False, mono: bool = False) -> str:
    bord = C.REC_BOUTON if erreur else C.BORDER_CONTROL
    police = f" font-family: '{MONO}';" if mono else ""
    return (f"{type_qt} {{ background: {C.SURFACE}; border: 1px solid {bord}; border-radius: 8px;"
            f" padding: 0 12px; font-size: 14px; color: {C.INK900};{police} }}"
            f"{type_qt}:focus {{ border-color: {C.REC_BOUTON if erreur else C.ACCENT}; }}")


class FeuilleImport(dialogues.CarteFlottante):
    """Titre, date, « Transcrire dès l'import », puis la conversion dans la même carte.

    Acceptée : `reunion` porte le résultat. Rejetée : `erreur` dit pourquoi, ou None si
    l'utilisateur a renoncé."""

    def __init__(self, parent: QWidget | None, source: Path, dossier: Path, *, local: bool,
                 mistral_pret: Callable[[], bool],
                 configurer_mistral: Callable[[], object],
                 prochain_rang: int | None = None) -> None:
        super().__init__(parent, largeur_carte=520)
        self._note_file = (f" {note_avant_ajout(prochain_rang)}."
                           if prochain_rang is not None else "")
        self._source = source
        self._dossier = dossier
        self._local = local
        self._mistral_pret = mistral_pret
        self._configurer_mistral = configurer_mistral
        self._duree_s: float | None = None
        self._analyse_faite = False
        self._date_saisie = self._heure_saisie = False
        self._annulation = Annulation()
        self._thread: QThread | None = None
        self._worker: _Worker | None = None
        self.reunion: ReunionImportee | None = None
        self.erreur: Exception | None = None
        self._construire()
        self._valider_date()
        self._maj_transcrire()
        self._lancer(lambda _avancement: analyser(source, self._annulation),
                     self._sur_analyse)

    # ── Construction ──
    def _construire(self) -> None:
        titre = QLabel("Importer un enregistrement")
        titre.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {C.INK900};")
        self.corps.addWidget(titre)

        fichier = QFrame()
        fichier.setObjectName("fichierImport")
        fichier.setStyleSheet(
            f"QFrame#fichierImport {{ background: {C.SUNKEN}; border-radius: 10px; }}"
            "QFrame#fichierImport QLabel { background: transparent; }")
        lay = QHBoxLayout(fichier)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)
        icone = QLabel()
        icone.setPixmap(icone_svg_teintee(icone_phosphor("waveform"), C.ACCENT, 22).pixmap(22, 22))
        lay.addWidget(icone)
        colonne = QVBoxLayout()
        colonne.setSpacing(1)
        self.nom_fichier = QLabel()
        self.nom_fichier.setTextFormat(Qt.TextFormat.PlainText)
        self.nom_fichier.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {C.INK900};")
        self.nom_fichier.ensurePolished()
        self.nom_fichier.setText(self.nom_fichier.fontMetrics().elidedText(
            self._source.name, Qt.TextElideMode.ElideMiddle, 390))
        self.nom_fichier.setToolTip(self._source.name)
        colonne.addWidget(self.nom_fichier)
        self.duree = QLabel("Lecture du fichier…")
        self.duree.setStyleSheet(f"font-size: 13px; color: {C.INK600};")
        colonne.addWidget(self.duree)
        lay.addLayout(colonne, 1)
        self.corps.addWidget(fichier)

        self.zone_formulaire = self._construire_formulaire()
        self.corps.addWidget(self.zone_formulaire)
        self.zone_conversion = self._construire_conversion()
        self.zone_conversion.hide()
        self.corps.addWidget(self.zone_conversion)

        pied = QHBoxLayout()
        pied.setSpacing(8)
        pied.addStretch(1)
        self.bouton_annuler = QPushButton("Annuler")
        self.bouton_annuler.setObjectName("secondary")
        self.bouton_annuler.setAutoDefault(False)
        self.bouton_annuler.clicked.connect(self.reject)
        pied.addWidget(self.bouton_annuler)
        self.bouton_importer = QPushButton("Importer")
        self.bouton_importer.setObjectName("importerFichier")
        self.bouton_importer.setStyleSheet(
            f"QPushButton#importerFichier {{ background: {C.ACCENT}; color: #FFFFFF; border: none;"
            f" border-radius: 9px; padding: 10px 20px; font-weight: 600; }}"
            f"QPushButton#importerFichier:hover {{ background: {C.ACCENT_INK}; }}"
            f"QPushButton#importerFichier:disabled {{ background: {C.BORDER}; color: {C.INK500}; }}")
        self.bouton_importer.setDefault(True)
        self.bouton_importer.setEnabled(False)       # jusqu'à la fin de l'analyse
        self.bouton_importer.clicked.connect(self._importer)
        pied.addWidget(self.bouton_importer)
        self.corps.addLayout(pied)

    def _construire_formulaire(self) -> QWidget:
        zone = QWidget()
        lay = QVBoxLayout(zone)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        self.champ_titre = QLineEdit(titre_propose(self._source))
        self.champ_titre.setFixedHeight(40)
        self.champ_titre.setStyleSheet(_style_champ("QLineEdit"))
        lay.addLayout(self._etiquete("Titre", self.champ_titre))

        bloc_date = QVBoxLayout()
        bloc_date.setSpacing(6)
        ligne = QHBoxLayout()
        ligne.setSpacing(12)
        self.champ_date = _ChampDate()
        self.champ_date.setDisplayFormat("dd/MM/yyyy")
        self.champ_date.setMinimumDate(QDate(2000, 1, 1))
        self.champ_heure = _ChampHeure()
        self.champ_heure.setDisplayFormat("HH:mm")
        for libelle, champ in (("Date", self.champ_date), ("Heure de début", self.champ_heure)):
            champ.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            champ.setFixedHeight(40)
            ligne.addLayout(self._etiquete(libelle, champ), 1)
        self._poser_date(datetime.now())
        self.champ_date.dateChanged.connect(self._sur_date_saisie)
        self.champ_heure.timeChanged.connect(self._sur_heure_saisie)
        bloc_date.addLayout(ligne)
        self.erreur_date = QLabel(ERREUR_DATE_FUTURE)
        self.erreur_date.setStyleSheet(f"font-size: 13px; color: {C.DANGER};")
        bloc_date.addWidget(self.erreur_date)
        self.aide_date = QLabel(AIDE_DATE)
        self.aide_date.setWordWrap(True)
        self.aide_date.setStyleSheet(f"font-size: 13px; color: {C.INK600};")
        bloc_date.addWidget(self.aide_date)
        lay.addLayout(bloc_date)

        bloc = QVBoxLayout()
        bloc.setSpacing(2)
        self.case_transcrire = QCheckBox("Transcrire dès l’import")
        bloc.addWidget(self.case_transcrire)
        retrait = QVBoxLayout()
        retrait.setContentsMargins(31, 0, 0, 0)      # sous le texte de la case
        retrait.setSpacing(6)
        self.note_transcrire = QLabel()
        self.note_transcrire.setStyleSheet(f"font-size: 13px; color: {C.INK600};")
        retrait.addWidget(self.note_transcrire)
        self.lien_mistral = QPushButton("Configurer Mistral")
        self.lien_mistral.setObjectName("lienConfigurerMistral")
        self.lien_mistral.setAutoDefault(False)
        self.lien_mistral.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lien_mistral.setStyleSheet(
            f"QPushButton#lienConfigurerMistral {{ background: transparent; border: none;"
            f" color: {C.ACCENT_INK}; font-size: 13px; font-weight: 600; padding: 2px 0; }}"
            f"QPushButton#lienConfigurerMistral:hover {{ text-decoration: underline; }}")
        self.lien_mistral.clicked.connect(self._sur_configurer_mistral)
        retrait.addWidget(self.lien_mistral, 0, Qt.AlignmentFlag.AlignLeft)
        bloc.addLayout(retrait)
        lay.addLayout(bloc)
        return zone

    @staticmethod
    def _etiquete(libelle: str, champ: QWidget) -> QVBoxLayout:
        bloc = QVBoxLayout()
        bloc.setSpacing(6)
        label = QLabel(libelle)
        label.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {C.INK900};")
        label.setBuddy(champ)
        champ.setAccessibleName(libelle)
        bloc.addWidget(label)
        bloc.addWidget(champ)
        return bloc

    def _construire_conversion(self) -> QWidget:
        zone = QWidget()
        lay = QVBoxLayout(zone)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        ligne = QHBoxLayout()
        libelle = QLabel("Préparation de l’audio…")
        libelle.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {C.INK900};")
        ligne.addWidget(libelle, 1)
        self.pourcentage = QLabel("")
        self.pourcentage.setStyleSheet(
            f"font-family: '{MONO}'; font-size: 13px; color: {C.INK600};")
        ligne.addWidget(self.pourcentage)
        lay.addLayout(ligne)
        self.barre = QProgressBar()
        self.barre.setObjectName("barreImport")
        self.barre.setAccessibleName("Préparation de l’audio")
        self.barre.setTextVisible(False)
        self.barre.setFixedHeight(8)
        self.barre.setStyleSheet(
            f"QProgressBar#barreImport {{ background: {C.BORDER}; border: none; border-radius: 4px; }}"
            f"QProgressBar#barreImport::chunk {{ background: {C.ACCENT}; border-radius: 4px; }}")
        lay.addWidget(self.barre)
        aide = QLabel("Quelques secondes suffisent en général. Annuler ne laisse aucune trace "
                      "dans vos réunions.")
        aide.setWordWrap(True)
        aide.setStyleSheet(f"font-size: 13px; color: {C.INK600};")
        lay.addWidget(aide)
        return zone

    # ── Date ──
    def debut(self) -> datetime:
        return QDateTime(self.champ_date.date(), self.champ_heure.time()).toPython()

    def _poser_date(self, quand: datetime) -> None:
        """Propose une date — sans toucher à ce que l'utilisateur a déjà saisi."""
        for champ, saisi, valeur in (
                (self.champ_date, self._date_saisie, QDate(quand.year, quand.month, quand.day)),
                (self.champ_heure, self._heure_saisie, QTime(quand.hour, quand.minute))):
            if saisi:
                continue
            champ.blockSignals(True)
            (champ.setDate if champ is self.champ_date else champ.setTime)(valeur)
            champ.blockSignals(False)

    @Slot()
    def _sur_date_saisie(self) -> None:
        self._date_saisie = True
        self._valider_date()

    @Slot()
    def _sur_heure_saisie(self) -> None:
        self._heure_saisie = True
        self._valider_date()

    def _valider_date(self) -> None:
        future = self.debut() > datetime.now()
        self.erreur_date.setVisible(future)
        # Seul le champ fautif est entouré : l'heure quand le jour est bon.
        jour_futur = self.champ_date.date() > QDate.currentDate()
        self.champ_date.setStyleSheet(_style_champ("QDateEdit", future and jour_futur, mono=True))
        self.champ_heure.setStyleSheet(
            _style_champ("QTimeEdit", future and not jour_futur, mono=True))
        self.bouton_importer.setEnabled(not future and self._analyse_faite)

    # ── « Transcrire dès l'import » ──
    def _maj_transcrire(self) -> None:
        """Cochée à chaque import, jamais mémorisée ; impossible sans clé en distant."""
        possible = self._local or self._mistral_pret()
        self.case_transcrire.setEnabled(possible)
        self.case_transcrire.setChecked(possible)
        self.case_transcrire.setStyleSheet(
            f"QCheckBox {{ font-size: 14px; font-weight: 500; color: {C.INK900}; }}"
            f"QCheckBox:disabled {{ color: {C.INK500}; }}")
        self.note_transcrire.setText(
            NOTE_SANS_CLE if not possible
            else (NOTE_LOCAL if self._local else NOTE_MISTRAL) + self._note_file)
        self.lien_mistral.setVisible(not possible)

    @Slot()
    def _sur_configurer_mistral(self) -> None:
        self._configurer_mistral()
        self._maj_transcrire()

    # ── Analyse puis conversion ──
    def _lancer(self, tache, sur_reussite: Callable[[object], None]) -> None:
        self._arreter_thread()
        self._thread = QThread(self)
        self._worker = _Worker(tache)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.executer)
        self._worker.avancement.connect(self._sur_avancement)
        self._worker.reussi.connect(sur_reussite)
        self._worker.echoue.connect(self._sur_echec)
        self._thread.start()

    def _arreter_thread(self) -> None:
        thread, worker = self._thread, self._worker
        self._thread = self._worker = None
        if thread is not None:
            arreter_thread(thread, 5_000, garder=(worker,))

    @Slot(object)
    def _sur_analyse(self, analyse: AnalyseFichier) -> None:
        if self._thread is None:      # fermée entre-temps
            return
        self._duree_s = analyse.duree_s
        self._analyse_faite = True
        self.duree.setText(formater_duree(round(analyse.duree_s)) if analyse.duree_s
                           else "Durée inconnue")
        self._poser_date(analyse.debut)
        self._valider_date()

    @Slot()
    def _importer(self) -> None:
        self._valider_date()          # l'heure a pu tourner depuis la saisie
        if not self.bouton_importer.isEnabled():
            return
        debut, titre = self.debut(), self.champ_titre.text().strip()
        self.zone_formulaire.hide()
        self.bouton_importer.hide()
        self.zone_conversion.show()
        self.barre.setRange(0, 100 if self._duree_s else 0)      # 0-0 : durée inconnue
        self.barre.setValue(0)
        self.pourcentage.setText("0 %" if self._duree_s else "")
        self._lancer(
            lambda avancement: importer(self._source, self._dossier, debut, titre,
                                        annulation=self._annulation, sur_avancement=avancement),
            self._sur_importee)

    @Slot(float)
    def _sur_avancement(self, secondes: float) -> None:
        if self._duree_s:
            pct = min(100, int(100 * secondes / self._duree_s))
            self.barre.setValue(pct)
            self.pourcentage.setText(f"{pct} %")

    @Slot(object)
    def _sur_importee(self, chemin: Path) -> None:
        self.reunion = ReunionImportee(chemin, self.case_transcrire.isChecked())
        self.accept()

    @Slot(object)
    def _sur_echec(self, exc: Exception) -> None:
        if self._thread is None:
            return
        self.erreur = exc
        super().reject()

    # ── Fermeture ──
    def reject(self) -> None:
        """Annuler, Échap. Trop tard si la réunion vient d'être écrite : on laisse alors
        l'import se terminer, sinon elle apparaîtrait dans la liste après un « Annuler »."""
        if self._annulation.demander():
            super().reject()

    def done(self, code: int) -> None:
        self._arreter_thread()
        super().done(code)

    def exec(self) -> int:
        try:
            return super().exec()
        finally:
            # Quitter l'application sort de la boucle imbriquée sans passer par `done` :
            # ffmpeg continuerait seul, et un QThread vivant serait détruit.
            self._annulation.demander()
            self._arreter_thread()


# ── Parcours complet ────────────────────────────────────────────────────────────

def _textes_echec(source: Path, exc: Exception) -> tuple[str, str]:
    if isinstance(exc, ErreurFichierIllisible):
        return ("Ce fichier n’est pas lisible",
                f"« {source.name} » est abîmé ou dans un format non pris en charge. "
                f"Formats acceptés : {FORMATS_LISIBLES}.")
    if isinstance(exc, ErreurSansAudio):
        return ("Ce fichier ne contient pas de son",
                f"« {source.name} » n’a pas de piste audio : il n’y a rien à transcrire.")
    detail = (exc.strerror or type(exc).__name__) if isinstance(exc, OSError) else str(exc)
    return "L’import a échoué", f"{detail}\nAucune réunion n’a été créée."


def demander_import(parent: QWidget, dossier: Path, *, source: Path | None, local: bool,
                    mistral_pret: Callable[[], bool],
                    configurer_mistral: Callable[[], object],
                    prochain_rang: int | None = None) -> ReunionImportee | None:
    """Choix du fichier (si `source` est None), feuille, conversion. None si abandon."""
    while True:
        source = source or choisir_fichier(parent)
        if source is None:
            return None
        feuille = FeuilleImport(parent, source, dossier, local=local, mistral_pret=mistral_pret,
                                configurer_mistral=configurer_mistral,
                                prochain_rang=prochain_rang)
        accepte = feuille.exec() == QDialog.DialogCode.Accepted
        reunion, erreur = feuille.reunion, feuille.erreur
        feuille.deleteLater()
        if accepte or erreur is None:
            return reunion
        titre, description = _textes_echec(source, erreur)
        if isinstance(erreur, ErreurImport):
            if not dialogues.confirmer(
                    parent, titre=titre, description=description,
                    label_action="Choisir un autre fichier", icone="warning-circle",
                    intention=dialogues.Intention.ACCENT):
                return None
            source = None
        else:
            dialogues.avertir(parent, titre=titre, description=description)
            return None
