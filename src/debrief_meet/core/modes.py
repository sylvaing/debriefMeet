from __future__ import annotations

import logging
import time
from enum import Enum, auto

from PySide6.QtCore import QObject, Signal

logger = logging.getLogger(__name__)


class Mode(Enum):
    IDLE = auto()
    REUNION = auto()


class EtatVisuel(Enum):
    """État d'activité reflété par la couleur de l'icône (indépendant du mode).

    REPOS          : aucune activité — icône template monochrome (s'adapte à la barre).
    ENREGISTREMENT : capture audio en cours — rouge.
    TRANSCRIPTION  : traitement en cours (job a posteriori de l'Historique) — orange.
    TERMINE        : traitement terminé — vert, bref (puis RESULTAT_A_VOIR ou REPOS).
    ERREUR         : un traitement a échoué — icône de repos + pastille rouge, jusqu'à
                     l'ouverture de la réunion en échec (docs/54 §4.12).
    RESULTAT_A_VOIR: un résultat attend — icône de repos + pastille bleue, jusqu'à
                     l'ouverture de la réunion concernée (docs/54 §4.12).
    """

    REPOS = auto()
    ENREGISTREMENT = auto()
    TRANSCRIPTION = auto()
    TERMINE = auto()
    ERREUR = auto()
    RESULTAT_A_VOIR = auto()


class MachineEtats(QObject):
    """Machine à états des modes d'enregistrement.

    Un seul mode peut être actif à la fois. toggle_*() démarre ou arrête le mode ;
    démarrer un mode pendant qu'un autre est actif émet le signal `erreur`.
    """

    mode_change = Signal(object)   # Mode
    erreur = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._mode = Mode.IDLE
        self._debut: float | None = None  # time.monotonic() — pas de QTimer ici (cf. elapsed_seconds)

    @property
    def mode(self) -> Mode:
        return self._mode

    @property
    def est_actif(self) -> bool:
        return self._mode != Mode.IDLE

    def elapsed_seconds(self) -> int:
        """Secondes écoulées depuis le début du mode actif (0 si IDLE).

        Calculé à la demande (horloge monotone), sans QTimer : la mise à jour
        périodique d'un affichage (chrono) est une responsabilité UI (Étape 7,
        `RecordingController`/`BoutonEnregistrement`), pas de la machine à états —
        un QTimer répétitif ici survivrait à une instance de test non
        référencée et peut planter en tirant sur un objet déjà détruit."""
        if self._debut is None:
            return 0
        return int(time.monotonic() - self._debut)

    def toggle_reunion(self) -> bool:
        return self._transition(Mode.REUNION)

    def _transition(self, cible: Mode) -> bool:
        if self._mode == cible:
            logger.info("Mode %s → IDLE", cible.name)
            self._mode = Mode.IDLE
            self._debut = None
            self.mode_change.emit(Mode.IDLE)
            return True

        if self._mode != Mode.IDLE:
            msg = f"Mode {self._mode.name} actif — impossible de démarrer {cible.name}"
            logger.warning(msg)
            self.erreur.emit(msg)
            return False

        logger.info("IDLE → %s", cible.name)
        self._mode = cible
        self._debut = time.monotonic()
        self.mode_change.emit(cible)
        return True
