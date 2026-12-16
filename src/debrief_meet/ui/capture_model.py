"""Modèle des réunions (liste de la refonte docs/54 §4.2).

Les valeurs affichées sont précalculées à `recharger()` (une passe disque par
ligne), pas recalculées à chaque `data()` — cf. l'ancienne `FenetreHistorique`
qui construisait déjà les lignes une seule fois par rechargement.

Le modèle garde des colonnes (type, titre, date, durée, état) : la liste n'en peint
qu'une (`liste_reunions.DelegueLigneReunion` lit `ROLE_LIGNE`), mais le filtre de
recherche vise la colonne titre et les tests lisent chaque valeur par sa colonne.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QFont

from debrief_meet.core.bluemind import association as bluemind_association
from debrief_meet.core.fichiers import (
    chemin_cr_mistral,
    chemin_locuteurs,
    date_heure_reunion,
    definir_titre,
    duree_reunion,
    formater_duree,
    identite_reunion,
    lister_reunions,
    pistes_audio_existantes,
    renommer_dossier_reunion,
    titre_reunion,
    transcription_en_attente,
)
from debrief_meet.ui.chrono import formater_chrono
from debrief_meet.ui.dates_fr import GROUPE_EN_COURS, date_courte, groupe_periode, titre_par_defaut
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.status_pill import HistoryState
from debrief_meet.ui.theme import C, SANS

_FONT_TITRE = QFont(SANS, 13.5, QFont.Weight.Bold)

# Rôle custom : chemin du fichier associé à la ligne (toutes colonnes). `Qt.UserRole`
# reste réservé à `HistoryState` sur la colonne état.
ROLE_CHEMIN = Qt.ItemDataRole.UserRole + 1
# La ligne complète (`_LigneReunion`) — ce que peint le délégué de la liste.
ROLE_LIGNE = Qt.ItemDataRole.UserRole + 2
# Groupe par période (« Cette semaine »…) — calculé au rechargement.
ROLE_GROUPE = Qt.ItemDataRole.UserRole + 3

COLS_REUNIONS = ("type", "titre", "date", "durée", "état")

_ENTETES_REUNIONS = ("", "TITRE", "DATE", "DURÉE", "ÉTAT")

# Icône de la ligne pendant un traitement **a posteriori** sur la réunion (≠ ligne
# « en cours », qui est l'enregistrement live) : l'icône « réunion » cède la place à
# celle de l'opération qui tourne, teintée `C.JOB` (comportement du 2026-08-24). Une
# entrée par valeur de `GestionnaireDiarization.type_job_en_cours()`, plus
# `JOB_CR_MISTRAL` que la vue passe pour le gestionnaire Mistral.
JOB_CR_MISTRAL = "cr_mistral"
JOB_AUTRE = "autre"  # un job tourne mais son type n'est pas connu ici
_ICONES_JOB = {
    "transcription": "file-text",
    "diarization": "users",
    JOB_CR_MISTRAL: "notebook",
}
# Type inconnu (un job ajouté sans passer par ici) : l'orange et le mouvement de sens
# général valent mieux que l'icône « réunion » qui mentirait sur l'inactivité.
_ICONE_JOB_AUTRE = "arrows-clockwise"
_TOOLTIPS_JOB = {
    "transcription": "Transcription en cours…",
    "diarization": "Identification des locuteurs en cours…",
    JOB_CR_MISTRAL: "Génération du CR en cours…",
}
# L'état affiché (pastille) suit le job quand il change le livrable de la réunion. Les
# locuteurs, eux, ne changent pas l'état : seule l'icône le dit (maquette).
_ETATS_JOB = {
    "transcription": HistoryState.TRANSCRIPTION_EN_COURS,
    JOB_CR_MISTRAL: HistoryState.CR_EN_COURS,
}
ICONE_REUNION = "users-three"

COL_TITRE_REUNION = 1
COL_ETAT_REUNION = 4


@dataclass
class _LigneReunion:
    chemin: Path
    titre_affiche: str
    titre_brut: str
    date_texte: str
    duree_texte: str
    etat: HistoryState
    audio: list[Path]
    locuteurs: bool
    en_attente: bool
    cr_disponible: bool = False  # CR généré par Mistral — `CR.md`
    en_cours: bool = False  # ligne live insérée en tête pendant l'enregistrement (pas de fichier réel)
    debut: datetime | None = None
    duree_s: int | None = None
    associe: bool = False    # `bluemind.json` présent (filtre « Non associées »)
    groupe: str = ""
    type_job: str | None = None  # job a posteriori sur CETTE réunion (posé par le modèle)
    rang_file: int | None = None  # place dans la file d'attente (1 = la prochaine)
    en_pause: bool = False        # en tête d'une file arrêtée
    echec: object | None = None  # échec non résolu (`actions_reunion.EchecReunion`), posé par le modèle


def _construire_ligne_reunion(chemin: Path, aujourdhui: date | None = None) -> _LigneReunion:
    dh = date_heure_reunion(chemin)
    titre = titre_reunion(chemin)
    duree_secondes = duree_reunion(chemin)
    audio = pistes_audio_existantes(chemin)
    locuteurs = chemin_locuteurs(chemin).exists()
    en_attente = transcription_en_attente(chemin)
    cr_disponible = chemin_cr_mistral(chemin).exists()

    # Le CR (livrable final) prime ; une transcription locale identifiée par locuteurs
    # reste « Transcrit » (les locuteurs se lisent dans le panneau, pas dans la pastille).
    if cr_disponible:
        etat = HistoryState.CR_DISPONIBLE
    elif en_attente:
        etat = HistoryState.AUDIO_SEUL
    else:
        etat = HistoryState.TRANSCRIT

    return _LigneReunion(
        chemin=chemin,
        titre_affiche=titre or (titre_par_defaut(dh) if dh else chemin.parent.name),
        titre_brut=titre or "",
        date_texte=date_courte(dh),
        duree_texte=formater_duree(duree_secondes),
        etat=etat,
        audio=audio,
        locuteurs=locuteurs,
        en_attente=en_attente,
        cr_disponible=cr_disponible,
        debut=dh,
        duree_s=duree_secondes,
        associe=bluemind_association.existe(chemin),
        groupe=groupe_periode(dh, aujourdhui or date.today()),
    )


def _construire_ligne_en_cours(secondes: int, titre: str | None = None) -> _LigneReunion:
    """Ligne « Réunion en cours » — pas de fichier réel, chemin sentinelle `Path()`
    jamais déréférencé (aucune action, docs/43). Sélectionnable depuis docs/54 §4.5 :
    la sélectionner affiche le panneau d'enregistrement. `titre` = titre explicite de
    la réunion (démarrage pré-associé à un événement BlueMind), sinon « Réunion en
    cours »."""
    debut = datetime.now() - timedelta(seconds=max(0, secondes))
    return _LigneReunion(
        chemin=Path(),
        titre_affiche=titre or "Réunion en cours",
        titre_brut="",
        date_texte=f"{date_courte(debut)} · depuis {debut:%H:%M}",
        duree_texte=formater_chrono(secondes),
        etat=HistoryState.EN_COURS,
        audio=[],
        locuteurs=False,
        en_attente=False,
        en_cours=True,
        debut=debut,
        duree_s=secondes,
        groupe=GROUPE_EN_COURS,
    )


class CaptureModel(QAbstractTableModel):
    """Réunions d'un dossier (+ la ligne « en cours » pendant un enregistrement)."""

    def __init__(self, dossier: Path, parent=None) -> None:
        super().__init__(parent)
        self._dossier = dossier
        self._lignes: list[_LigneReunion] = []
        self._ligne_en_cours: _LigneReunion | None = None
        self._chemin_actif: Path | None = None  # exclu du listing pendant l'enregistrement
        self._job_chemin: Path | None = None    # réunion sous traitement a posteriori
        self._job_type: str | None = None
        # Échecs non résolus, par identité de réunion (préfixe horodaté : survit au
        # renommage). Mémoire de SESSION seulement (docs/54 §8, décision à revoir).
        self._echecs: dict[str, object] = {}
        self._rangs: dict[str, int] = {}
        self._file_en_pause = False
        self._aujourdhui: date | None = None    # None → date du jour (injectable : rendus)

    # ── API Qt ───────────────────────────────────────────────────────────────

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._lignes) + (1 if self._ligne_en_cours is not None else 0)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLS_REUNIONS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or role != Qt.ItemDataRole.DisplayRole:
            return None
        return _ENTETES_REUNIONS[section]

    def _ligne_a_index(self, row: int) -> _LigneReunion | None:
        if self._ligne_en_cours is not None:
            if row == 0:
                return self._ligne_en_cours
            row -= 1
        if 0 <= row < len(self._lignes):
            return self._lignes[row]
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        ligne = self._ligne_a_index(index.row()) if index.isValid() else None
        if ligne is not None and ligne.en_cours:
            # Sélectionnable (panneau d'enregistrement, docs/54 §4.5), jamais éditable ;
            # `chemin_a_la_ligne` la tient hors de toute action sur les réunions.
            return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        # Pas d'`ItemIsEditable` : le renommage se fait dans le panneau (docs/54 §4.7),
        # jamais par un éditeur de cellule dans la liste.
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        ligne = self._ligne_a_index(index.row())
        if ligne is None:
            return None
        if role == ROLE_CHEMIN:
            return ligne.chemin
        if role == ROLE_LIGNE:
            self._completer(ligne)
            return ligne
        if role == ROLE_GROUPE:
            return ligne.groupe
        return self._data_reunion(ligne, index.column(), role)

    def _data_reunion(self, ligne: _LigneReunion, col: int, role: int):
        if col == 0 and role in (Qt.ItemDataRole.DecorationRole, Qt.ItemDataRole.ToolTipRole):
            job = self._type_job_de(ligne)
            if job is not None:
                if role == Qt.ItemDataRole.ToolTipRole:
                    return _TOOLTIPS_JOB.get(job, "Traitement en cours…")
                return icone_svg_teintee(icone_phosphor(nom_icone_job(job)), C.JOB, 16)
            if role == Qt.ItemDataRole.ToolTipRole:
                return None
            icone = "microphone" if ligne.en_cours else ICONE_REUNION
            return icone_svg_teintee(icone_phosphor(icone), C.INK400, 16)
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if col == COL_TITRE_REUNION:
                return ligne.titre_brut if role == Qt.ItemDataRole.EditRole else ligne.titre_affiche
            if col == 2:
                return ligne.date_texte
            if col == 3:
                return ligne.duree_texte
        if role == Qt.ItemDataRole.FontRole and col == COL_TITRE_REUNION:
            return _FONT_TITRE
        if role == Qt.ItemDataRole.UserRole and col == COL_ETAT_REUNION:
            return self.etat_affiche(ligne)
        return None

    def _type_job_de(self, ligne: _LigneReunion) -> str | None:
        """Type du job qui tourne sur CETTE ligne, ou None. La ligne « en cours » est
        exclue : son chemin est une sentinelle vide (`Path()`), qui vaudrait `==` avec
        un `_job_chemin` lui aussi vide — et c'est l'enregistrement live, pas un
        traitement a posteriori."""
        if ligne.en_cours or self._job_chemin is None:
            return None
        if ligne.chemin != self._job_chemin:
            return None
        return self._job_type or JOB_AUTRE

    def _completer(self, ligne: _LigneReunion) -> _LigneReunion:
        """Pose sur la ligne ce qui ne vient pas du disque : job en cours et échec."""
        ligne.type_job = self._type_job_de(ligne)
        ligne.rang_file = (None if ligne.en_cours
                           else self._rangs.get(identite_reunion(ligne.chemin)))
        ligne.en_pause = self._file_en_pause and ligne.rang_file == 1
        ligne.echec = None if ligne.en_cours else self._echecs.get(identite_reunion(ligne.chemin))
        return ligne

    def etat_affiche(self, ligne: _LigneReunion) -> HistoryState:
        """État de la pastille : celui des fichiers, sauf pendant un job qui produit
        un livrable (transcription → « Transcription… », CR → « CR en cours ») ou
        quand le dernier traitement a échoué (« Échec », docs/54 §4.8)."""
        return etat_affiche_ligne(self._completer(ligne))

    def setData(self, index: QModelIndex, value, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if index.column() != COL_TITRE_REUNION or role != Qt.ItemDataRole.EditRole:
            return False
        ligne = self._ligne_a_index(index.row())
        if ligne is None or ligne.en_cours:
            return False
        return self.renommer(ligne.chemin, str(value)) is not None

    def renommer(self, chemin: Path, titre: str) -> Path | None:
        """Change le titre de la réunion ET renomme son dossier (docs/43 §6) ; rend le
        nouveau chemin de `transcription.md`, ou None si rien n'a changé. Jamais sur
        la réunion en cours d'enregistrement (handles audio ouverts, docs/43 §6.3) :
        elle est exclue du listing, l'appelant ne peut pas la viser."""
        row = self.ligne_pour_chemin(chemin)
        if row is None:
            return None
        ligne = self._ligne_a_index(row)
        nouveau = titre.strip()
        if ligne is None or ligne.en_cours or nouveau == ligne.titre_brut:
            return None
        definir_titre(ligne.chemin, nouveau)
        nouveau_chemin = renommer_dossier_reunion(ligne.chemin, nouveau)
        offset = 1 if self._ligne_en_cours is not None else 0
        self._lignes[row - offset] = _construire_ligne_reunion(nouveau_chemin, self._aujourdhui)
        self.dataChanged.emit(self.index(row, 0), self.index(row, self.columnCount() - 1))
        return nouveau_chemin

    # ── Ligne « en cours » ───────────────────────────────────────────────────

    def definir_ligne_en_cours(self, active: bool, secondes: int = 0,
                               titre: str | None = None) -> None:
        """Insère/retire/actualise la ligne « Réunion en cours » en tête de liste."""
        if not active:
            if self._ligne_en_cours is not None:
                self.beginRemoveRows(QModelIndex(), 0, 0)
                self._ligne_en_cours = None
                self.endRemoveRows()
            return
        if self._ligne_en_cours is None:
            self.beginInsertRows(QModelIndex(), 0, 0)
            self._ligne_en_cours = _construire_ligne_en_cours(secondes, titre)
            self.endInsertRows()
        else:
            self._ligne_en_cours = _construire_ligne_en_cours(secondes, titre)
            self.dataChanged.emit(self.index(0, 0), self.index(0, self.columnCount() - 1))

    # ── Chargement ───────────────────────────────────────────────────────────

    def chemin_a_la_ligne(self, row: int) -> Path | None:
        ligne = self._ligne_a_index(row)
        if ligne is None or ligne.en_cours:
            return None
        return ligne.chemin

    def info_ligne(self, row: int) -> _LigneReunion | None:
        ligne = self._ligne_a_index(row)
        if ligne is not None:
            self._completer(ligne)
        return ligne

    def ligne_pour_chemin(self, chemin: Path) -> int | None:
        offset = 1 if self._ligne_en_cours is not None else 0
        for i, ligne in enumerate(self._lignes):
            if ligne.chemin == chemin:
                return i + offset
        return None

    def lignes(self) -> list[_LigneReunion]:
        """Réunions listées (sans la ligne « en cours ») — compteurs des filtres."""
        return [self._completer(ligne) for ligne in self._lignes]

    def definir_chemin_actif(self, chemin: Path | None) -> None:
        """Réunion en cours d'enregistrement, à **exclure du listing** : son
        `transcription.md` existe déjà sur disque (créé au démarrage) mais elle est
        déjà représentée par la ligne « en cours » — sans cette exclusion, la même
        réunion apparaît deux fois. Ne recharge pas (l'appelant le fait)."""
        self._chemin_actif = chemin

    def definir_job_en_cours(self, chemin: Path | None, type_job: str | None) -> None:
        """Réunion sur laquelle un traitement a posteriori tourne (transcription,
        locuteurs, CR) et de quel type : la ligne montre l'icône de l'opération et la
        pastille suit. Ne recharge pas (l'appelant le fait — cf.
        `ReunionView.recharger`, qui est l'unique point d'appel)."""
        self._job_chemin = chemin
        self._job_type = type_job

    def definir_file(self, rangs: dict[str, int], en_pause: bool) -> None:
        """Rang de chaque réunion qui attend, par identité horodatée. Comme
        `definir_job_en_cours` : ne recharge pas, `ReunionView.recharger` l'appelle."""
        self._rangs = dict(rangs)
        self._file_en_pause = en_pause

    def definir_echec(self, chemin: Path, echec: object | None) -> None:
        """Mémorise (ou efface, `None`) l'échec du dernier traitement de la réunion.
        Effacé par un succès ou un nouveau lancement (`ReunionView`). Ne recharge pas :
        l'appelant passe par `ReunionView.recharger()`, point unique."""
        cle = identite_reunion(chemin)
        if echec is None:
            self._echecs.pop(cle, None)
        else:
            self._echecs[cle] = echec

    def echec_de(self, chemin: Path) -> object | None:
        return self._echecs.get(identite_reunion(chemin))

    def definir_aujourdhui(self, jour: date | None) -> None:
        """Date de référence des groupes par période (None = date du jour). Sert aux
        tests et aux rendus de la maquette ; ne recharge pas."""
        self._aujourdhui = jour

    def recharger(self) -> None:
        fichiers = lister_reunions(self._dossier)
        if self._chemin_actif is not None:
            fichiers = [f for f in fichiers if f != self._chemin_actif]
        self.beginResetModel()
        self._lignes = [_construire_ligne_reunion(f, self._aujourdhui) for f in fichiers]
        self.endResetModel()


def etat_affiche_ligne(ligne: _LigneReunion) -> HistoryState:
    """État de la pastille d'une ligne lue par `ROLE_LIGNE` (dont `type_job` et
    `echec` sont à jour). Un job en cours prime : relancer efface l'échec de toute
    façon, mais la pastille ne doit jamais dire « Échec » pendant qu'on réessaie."""
    if ligne.type_job:
        return _ETATS_JOB.get(ligne.type_job, ligne.etat)
    if ligne.rang_file is not None:
        # Prime sur l'échec précédent, gardé en mémoire : retirée de la file sans avoir
        # été retentée, la réunion le montre à nouveau.
        return HistoryState.EN_PAUSE if ligne.en_pause else HistoryState.EN_ATTENTE
    if ligne.echec is not None:
        return HistoryState.ECHEC
    return ligne.etat


def nom_icone_job(type_job: str) -> str:
    return _ICONES_JOB.get(type_job, _ICONE_JOB_AUTRE)
