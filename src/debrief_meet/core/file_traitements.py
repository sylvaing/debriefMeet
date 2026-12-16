"""File de traitements : qui attend, à quel rang, et quoi faire d'un échec (ticket #15).

Une seule file, un traitement à la fois, tous types mêlés, dans l'ordre d'ajout. Ce
module ne lance rien : il tient l'état et décide. `ui/gestionnaire_file.py` traduit ses
décisions en appels aux gestionnaires de jobs.

Un **élément** est une réunion et ce qu'on veut en obtenir, donc une ou deux étapes
qui s'enchaînent sans rien entre elles. Clé = préfixe horodaté (`identite_reunion`),
jamais le chemin : le dossier peut être renommé pendant l'attente (docs/43 §16).

Pur Python : ni Qt, ni module d'OS.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

from debrief_meet.core.erreurs_traitement import Categorie, ErreurTraitement
from debrief_meet.core.fichiers import identite_reunion


class Etape(str, Enum):
    TRANSCRIPTION_LOCALE = "transcription_locale"
    TRANSCRIPTION_MISTRAL = "transcription_mistral"
    LOCUTEURS = "locuteurs"
    CR = "cr"


# Ordre d'exécution à l'intérieur d'un élément, quel que soit l'ordre des demandes.
_ORDRE = (Etape.TRANSCRIPTION_LOCALE, Etape.TRANSCRIPTION_MISTRAL, Etape.LOCUTEURS, Etape.CR)
TRANSCRIPTIONS = frozenset({Etape.TRANSCRIPTION_LOCALE, Etape.TRANSCRIPTION_MISTRAL})
# Étapes qui occupent l'ordinateur (moteur local) ; les autres n'occupent que le réseau.
ETAPES_LOCALES = frozenset({Etape.TRANSCRIPTION_LOCALE, Etape.LOCUTEURS})


class Suite(Enum):
    """Ce que la file fait après un échec."""
    CONTINUER = "continuer"
    PAUSE = "pause"                      # la suite échouerait pour la même raison
    PAUSE_SI_REPETE = "pause_si_repete"  # au deuxième échec de suite


SUITES: dict[Categorie, Suite] = {
    Categorie.CLE: Suite.PAUSE,
    Categorie.PAIEMENT: Suite.PAUSE,
    Categorie.MODELE: Suite.PAUSE,
    Categorie.RESEAU: Suite.PAUSE,
    Categorie.QUOTA: Suite.PAUSE_SI_REPETE,
    Categorie.SERVEUR: Suite.PAUSE_SI_REPETE,
    Categorie.AUCUN_AUDIO: Suite.CONTINUER,
    Categorie.AUTRE: Suite.CONTINUER,
}


class Ajout(Enum):
    AJOUTE = "ajoute"
    COMPLETE = "complete"    # la réunion attendait déjà : étape ajoutée, rang gardé
    DEJA = "deja"            # même demande qu'avant : rien à faire


@dataclass
class Element:
    md: Path
    etapes: list[Etape]               # restantes, la première est la prochaine
    prompt: str | None = None         # contenu figé à l'ajout (modèle de CR)
    # L'étape CR a le droit d'envoyer l'audio à Mistral (un seul job : transcrire puis
    # rédiger). Faux ⇒ elle exige une transcription déjà écrite.
    cr_transcrit: bool = False
    faites: list[Etape] = field(default_factory=list)

    @property
    def identite(self) -> str:
        return identite_reunion(self.md)

    @property
    def etape(self) -> Etape | None:
        return self.etapes[0] if self.etapes else None

    @property
    def locale(self) -> bool:
        """La prochaine étape occupe l'ordinateur."""
        return self.etape in ETAPES_LOCALES


@dataclass(frozen=True)
class Pause:
    erreur: ErreurTraitement

    @property
    def saturation(self) -> bool:
        return SUITES[self.erreur.categorie] is Suite.PAUSE_SI_REPETE


@dataclass(frozen=True)
class Bilan:
    """Ce qu'a fait la file depuis qu'elle était vide. `total` compte les échecs."""
    total: int
    echecs: tuple[Path, ...] = ()


@dataclass(frozen=True)
class Fin:
    """Étape qui vient de s'achever — ce que les écrans doivent en savoir."""
    identite: str
    etape: Etape
    prompt: str | None
    reussie: bool
    finale: bool                 # plus rien à faire pour cette réunion
    lot: int                     # réunions passées par la file depuis qu'elle était vide
    non_faites: tuple[Etape, ...] = ()   # étapes abandonnées par l'échec
    pause: bool = False          # la file s'est arrêtée sur cet échec


def _ordonnees(etapes) -> list[Etape]:
    return [e for e in _ORDRE if e in etapes]


class FileTraitements:
    def __init__(self) -> None:
        self._attente: list[Element] = []
        self._en_cours: Element | None = None
        self._pause: Pause | None = None
        self._satures = 0                        # échecs de saturation consécutifs
        self._resultats: dict[str, tuple[Path, bool]] = {}

    # ── Lecture ────────────────────────────────────────────────────────────────

    @property
    def en_cours(self) -> Element | None:
        return self._en_cours

    @property
    def pause(self) -> Pause | None:
        return self._pause

    def en_attente(self) -> list[Element]:
        return list(self._attente)

    def vide(self) -> bool:
        return self._en_cours is None and not self._attente

    def rang(self, identite: str) -> int | None:
        """1 = la prochaine ; l'élément en cours ne compte pas."""
        return next((i for i, e in enumerate(self._attente, 1) if e.identite == identite), None)

    def element(self, identite: str) -> Element | None:
        return next((e for e in self._attente if e.identite == identite), None)

    def taille_lot(self) -> int:
        identites = set(self._resultats) | {e.identite for e in self._attente}
        if self._en_cours is not None:
            identites.add(self._en_cours.identite)
        return len(identites)

    def travail_local(self) -> bool:
        """Une étape locale tourne ou attend (#19)."""
        elements = self._attente + ([self._en_cours] if self._en_cours else [])
        return any(e in ETAPES_LOCALES for el in elements for e in el.etapes)

    # ── Ajout et retrait ───────────────────────────────────────────────────────

    def demander(self, md: Path, etapes: list[Etape], *, prompt: str | None = None,
                 cr_transcrit: bool = False) -> Ajout:
        """Ajoute en fin de file, ou complète l'élément qui attend déjà, sans changer
        son rang. Le prompt d'une nouvelle demande de CR remplace l'ancien."""
        identite = identite_reunion(md)
        voulues = set(etapes)
        courant = self._en_cours
        if courant is not None and courant.identite == identite:
            # Sa transcription tourne : ne pas la refaire, seul le reste s'ajoute.
            if TRANSCRIPTIONS & set(courant.etapes):
                voulues -= TRANSCRIPTIONS
            if voulues <= set(courant.etapes) and (
                    Etape.CR not in voulues or prompt == courant.prompt):
                return Ajout.DEJA
        attendu = self.element(identite)
        if attendu is None:
            self._attente.append(Element(Path(md), _ordonnees(voulues), prompt, cr_transcrit))
            return Ajout.AJOUTE

        avant = (list(attendu.etapes), attendu.prompt)
        if TRANSCRIPTIONS & set(attendu.etapes):
            if Etape.CR in voulues and cr_transcrit:
                # Le job CR transcrit lui-même : garder l'étape Voxtral ferait
                # transcrire (et payer) deux fois.
                attendu.etapes = [e for e in attendu.etapes if e not in TRANSCRIPTIONS]
            else:
                voulues -= TRANSCRIPTIONS
        elif Etape.CR in attendu.etapes and attendu.cr_transcrit:
            voulues -= TRANSCRIPTIONS
        attendu.etapes = _ordonnees(set(attendu.etapes) | voulues)
        if Etape.CR in voulues:
            attendu.prompt = prompt
            attendu.cr_transcrit = cr_transcrit
        return Ajout.DEJA if (attendu.etapes, attendu.prompt) == avant else Ajout.COMPLETE

    def retirer(self, identite: str) -> bool:
        element = self.element(identite)
        if element is None:
            return False
        self._attente.remove(element)
        self._oublier_si_vide()
        return True

    def vider(self) -> int:
        """Retire tout ce qui attend ; le traitement en cours se termine."""
        n = len(self._attente)
        self._attente.clear()
        self._oublier_si_vide()
        return n

    def _oublier_si_vide(self) -> None:
        if not self._attente:
            self._pause = None
            if self._en_cours is None:
                self._satures = 0
                self._resultats.clear()

    # ── Avancement ─────────────────────────────────────────────────────────────

    def suivant(self, bloque: Callable[[Element], bool] = lambda _e: False) -> Element | None:
        """Élément dont l'étape doit partir maintenant ; il devient l'élément en cours.
        `bloque` : éléments à laisser attendre, les suivants passent devant."""
        if self._en_cours is not None and self._en_cours.etapes:
            if not bloque(self._en_cours):
                return self._en_cours
            self._attente.insert(0, self._en_cours)
        self._en_cours = None
        if self._pause is not None:
            return None
        for element in self._attente:
            if not bloque(element):
                self._attente.remove(element)
                self._en_cours = element
                return element
        return None

    def inserer_etape(self, etape: Etape) -> None:
        """Étape préalable découverte au lancement de l'élément en cours."""
        assert self._en_cours is not None
        self._en_cours.etapes.insert(0, etape)

    def oublier_en_cours(self) -> None:
        """Réunion supprimée pendant l'attente : ni succès, ni échec."""
        self._en_cours = None

    def etape_reussie(self) -> Fin | None:
        element = self._en_cours
        if element is None or not element.etapes:
            return None
        etape = element.etapes.pop(0)
        element.faites.append(etape)
        if etape not in ETAPES_LOCALES:
            self._satures = 0            # Mistral répond : la saturation est passée
        finale = not element.etapes
        if finale:
            self._resultats[element.identite] = (element.md, True)
        return Fin(element.identite, etape, element.prompt, True, finale, self.taille_lot())

    def etape_echouee(self, erreur: ErreurTraitement) -> Fin | None:
        element = self._en_cours
        if element is None or not element.etapes:
            return None
        etape = element.etapes[0]
        reste = tuple(element.etapes[1:])
        suite = SUITES[erreur.categorie]
        self._en_cours = None
        if suite is Suite.PAUSE:
            self._attente.insert(0, self._fusionne(element))
            self._pause = Pause(erreur)
        else:
            self._resultats[element.identite] = (element.md, False)
            if suite is Suite.PAUSE_SI_REPETE:
                self._satures += 1
                # Rien derrière : rien à protéger, la file se termine normalement.
                if self._satures >= 2 and self._attente:
                    self._pause = Pause(erreur)
        return Fin(element.identite, etape, element.prompt, False,
                   suite is not Suite.PAUSE, self.taille_lot(), reste,
                   self._pause is not None)

    def _fusionne(self, element: Element) -> Element:
        """La réunion a pu être redemandée pendant son traitement : une seule ligne."""
        double = self.element(element.identite)
        if double is not None:
            self._attente.remove(double)
            element.etapes = _ordonnees(set(element.etapes) | set(double.etapes))
            if Etape.CR in double.etapes:
                element.prompt = double.prompt
                element.cr_transcrit = double.cr_transcrit
        return element

    def reprendre(self) -> None:
        # Après une saturation, un seul nouvel échec suffit à remettre en pause.
        self._satures = 1 if self._pause is not None and self._pause.saturation else 0
        self._pause = None

    def clore(self) -> Bilan | None:
        """Bilan quand il ne reste rien ; None tant que la file a du travail."""
        if not self.vide() or not self._resultats:
            return None
        bilan = Bilan(len(self._resultats),
                      tuple(md for md, ok in self._resultats.values() if not ok))
        self._resultats.clear()
        self._satures = 0
        return bilan


_NOMS = {
    Etape.TRANSCRIPTION_LOCALE: "Transcription",
    Etape.TRANSCRIPTION_MISTRAL: "Transcription",
    Etape.LOCUTEURS: "Locuteurs",
    Etape.CR: "Compte-rendu",
}


def nom_etape(etape: Etape) -> str:
    return _NOMS[etape]


def objectif(element: Element) -> str:
    """« Transcription, puis compte-rendu » — ce qui reste à obtenir."""
    noms = [_NOMS[e] for e in element.etapes]
    if element.cr_transcrit and Etape.CR in element.etapes:
        noms.insert(0, "Transcription")
    if len(noms) < 2:
        return "".join(noms)
    milieu = "".join(f", {n.lower()}" for n in noms[1:-1])
    return f"{noms[0]}{milieu}, puis {noms[-1].lower()}"
