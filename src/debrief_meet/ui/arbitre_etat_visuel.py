"""Arbitre de l'état visuel de l'icône (tray + toolbar) — 2026-08-21.

Historiquement seuls les orchestrateurs d'enregistrement (réunion — et dictée/journal
jusqu'à leur retrait, docs/54 §5)
pilotaient la couleur de l'icône : les jobs lancés depuis l'Historique
(transcription locale différée, génération des locuteurs, CR Mistral) tournaient
sans aucun retour visuel. Cet arbitre fusionne les deux sources :

* l'état des orchestrateurs **gagne toujours** (le rouge enregistrement prime sur
  l'orange d'un job) ;
* sinon, un flash bref à la fin de la file (vert TERMINE, 3 s) ;
* sinon, la file avance ⇒ orange TRANSCRIPTION, du premier au dernier traitement sans
  repasser par le vert entre deux — y compris au retour à IDLE d'un enregistrement
  pendant lequel un job tournait encore ;
* sinon, la file est en pause ⇒ ERREUR (pastille rouge) ;
* sinon, une réunion **en échec** non encore ouverte ⇒ ERREUR (pastille rouge) ;
* sinon, une réunion dont le **résultat attend** d'être vu ⇒ RESULTAT_A_VOIR
  (pastille bleue) ;
* sinon REPOS.

Priorité de docs/54 §4.12 : Enregistrement › Traitement › Erreur › Résultat à voir ›
Repos. Les deux ensembles de réunions sont indexés par `identite_reunion` (préfixe
horodaté du dossier) : un renommage pendant ou après le job (association BlueMind,
édition du titre) ne les désynchronise pas. Ils se vident quand la réunion est
**ouverte** — sélectionnée dans la liste (`reunion_ouverte`, câblé dans `__main__`) —
ou déjà affichée au moment où le job finit (`est_affichee`).

Les connexions directes `orchestrateur → tray/fenêtre` sont remplacées par
`orchestrateur → arbitre → tray/fenêtre` (câblage dans `__main__`). L'arbitre
n'émet que sur changement effectif — les repaints d'icône ne sont pas gratuits.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from debrief_meet.core.fichiers import identite_reunion
from debrief_meet.core.modes import EtatVisuel

# Paires (fin_ok, fin_échec) qu'un gestionnaire peut exposer — une par tâche qu'il sait
# exécuter. Ajouter une tâche à un gestionnaire OBLIGE à ajouter sa paire ici : sans
# elle, le job s'allume et ne s'éteint jamais (cf. `suivre_gestionnaire`).
PAIRES_FIN = (
    ("termine", "echoue"),                                    # diarization, transcription
                                                              # locale, CR Mistral
    ("transcription_terminee", "transcription_echouee"),      # transcription distante
)

_DELAI_FLASH_MS = 3000


class ArbitreEtatVisuel(QObject):
    etat_change = Signal(object)  # EtatVisuel

    def __init__(self, parent: QObject | None = None,
                 delai_flash_ms: int = _DELAI_FLASH_MS,
                 est_affichee: Callable[[Path], bool] | None = None) -> None:
        """`est_affichee(md)` : la réunion est-elle sous les yeux de l'utilisateur au
        moment où son job finit (fenêtre active, réunion affichée dans le panneau) ?
        Si oui, pas de pastille — il voit déjà le résultat ou le bandeau d'échec, et
        la pastille resterait jusqu'à ce qu'il re-sélectionne une réunion déjà
        sélectionnée."""
        super().__init__(parent)
        self._delai_flash_ms = delai_flash_ms
        self._est_affichee = est_affichee
        self._etat_orchestrateur = EtatVisuel.REPOS
        self._jobs: set[str] = set()
        self._flash: EtatVisuel | None = None
        self._a_voir: set[str] = set()
        self._en_echec: set[str] = set()
        self._dernier_emis: EtatVisuel | None = None
        self._file = None

    # ── Câblage ──────────────────────────────────────────────────────────────

    def suivre_orchestrateur(self, orchestrateur) -> None:
        orchestrateur.etat_visuel_change.connect(self._sur_orchestrateur)

    def suivre_file(self, file) -> None:
        """La file (`GestionnaireFile`) sait si un autre traitement va suivre : c'est
        elle qui décide de l'orange et du flash de fin, les gestionnaires ne donnant
        plus que les pastilles de chaque réunion."""
        self._file = file
        file.change.connect(self._emettre)
        file.terminee.connect(self._sur_file_terminee)
        file.refusee.connect(lambda md, _erreur: self._sur_job_fini("", md, succes=False))

    def suivre_gestionnaire(self, gestionnaire, cle: str) -> None:
        """`gestionnaire` expose demarre(md) puis une paire de fin par tâche qu'il sait
        exécuter (GestionnaireDiarization comme GestionnaireCRMistral). `cle` distingue
        les sources : deux jobs simultanés ne s'éteignent pas l'un l'autre.

        **Toutes** les paires de `PAIRES_FIN` sont câblées, sur la même clé : un
        gestionnaire n'exécute qu'un job à la fois, donc n'importe laquelle de ses fins
        éteint le job en cours. Câbler `demarre` sans la paire de fin correspondante
        laisserait la clé dans `_jobs` pour le reste de la session — icône bloquée sur
        l'orange, sans aucune erreur. D'où la boucle plutôt que trois `connect` en dur,
        et le test qui exige que chaque signal de fin du gestionnaire y figure."""
        gestionnaire.demarre.connect(lambda md, c=cle: self._sur_job_demarre(c, md))
        for nom_termine, nom_echoue in PAIRES_FIN:
            termine = getattr(gestionnaire, nom_termine, None)
            echoue = getattr(gestionnaire, nom_echoue, None)
            if termine is None or echoue is None:
                continue
            termine.connect(
                lambda md, _sortie, c=cle: self._sur_job_fini(c, md, succes=True))
            echoue.connect(
                lambda md, _msg, c=cle: self._sur_job_fini(c, md, succes=False))

    # ── Ouverture d'une réunion ──────────────────────────────────────────────

    @Slot(object)
    def reunion_ouverte(self, md) -> None:
        """La réunion `md` vient d'être ouverte (sélectionnée dans la liste) : ses
        pastilles « à voir » et « en échec » tombent. Le bandeau d'échec, lui, reste
        dans le panneau — la pastille ne sert qu'à attirer l'œil depuis la barre."""
        ident = _identite(md)
        if ident is None:
            return
        self._a_voir.discard(ident)
        self._en_echec.discard(ident)
        self._emettre()

    @Slot(object)
    def reconcilier(self, identites_presentes) -> None:
        """Oublie les pastilles des réunions qui n'existent plus (supprimées — même
        hors de l'app — sans avoir été ouvertes) : sans ça, une réunion en échec
        supprimée laissait la pastille rouge pour toute la session, sans aucun moyen
        de l'effacer. Câblé sur chaque rechargement de la liste."""
        presentes = set(identites_presentes)
        avant = (len(self._a_voir), len(self._en_echec))
        self._a_voir &= presentes
        self._en_echec &= presentes
        if (len(self._a_voir), len(self._en_echec)) != avant:
            self._emettre()

    def reunions_a_voir(self) -> frozenset[str]:
        return frozenset(self._a_voir)

    def reunions_en_echec(self) -> frozenset[str]:
        return frozenset(self._en_echec)

    # ── Événements ───────────────────────────────────────────────────────────

    @Slot(object)
    def _sur_orchestrateur(self, etat: EtatVisuel) -> None:
        self._etat_orchestrateur = etat
        self._emettre()

    def _sur_job_demarre(self, cle: str, md=None) -> None:
        self._jobs.add(cle)
        self._flash = None
        ident = _identite(md)
        if ident is not None:
            # Un nouveau lancement remplace l'échec précédent (même règle que le
            # bandeau du panneau, `CaptureModel.definir_echec`, docs/54 §4.8).
            self._en_echec.discard(ident)
        self._emettre()

    def _sur_job_fini(self, cle: str, md, succes: bool) -> None:
        self._jobs.discard(cle)
        ident = _identite(md)
        fin = self._file.derniere_fin() if self._file is not None else None
        if fin is not None and fin.identite == ident and not fin.finale:
            # Étape intermédiaire, ou réunion qui garde la tête d'une file en pause :
            # ni résultat à voir, ni échec définitif.
            self._emettre()
            return
        sous_les_yeux = ident is not None and self._affichee(md)
        if ident is not None:
            if succes:
                self._en_echec.discard(ident)
                if not sous_les_yeux:
                    self._a_voir.add(ident)
            elif not sous_les_yeux:
                self._en_echec.add(ident)
        if not succes:
            # Pas de flash sur un échec : la pastille rouge (persistante) le dit mieux
            # qu'un gris de 3 s qu'on rate si l'on ne regarde pas la barre.
            self._emettre()
            return
        if self._file is None:
            self._flasher()
        else:
            self._emettre()

    @Slot(object)
    def _sur_file_terminee(self, bilan) -> None:
        if bilan.total > len(bilan.echecs):
            self._flasher()
        else:
            self._emettre()

    def _flasher(self) -> None:
        self._flash = EtatVisuel.TERMINE
        self._emettre()
        # `self` en contexte : le timer meurt avec l'arbitre (piège QTimer en tests).
        QTimer.singleShot(self._delai_flash_ms, self, self._fin_flash)

    def _affichee(self, md) -> bool:
        if self._est_affichee is None:
            return False
        try:
            return bool(self._est_affichee(Path(str(md))))
        except Exception:      # un défaut d'UI ne doit pas faire perdre la pastille
            return False

    def _fin_flash(self) -> None:
        self._flash = None
        self._emettre()

    # ── Décision ─────────────────────────────────────────────────────────────

    def _etat_courant(self) -> EtatVisuel:
        if self._etat_orchestrateur != EtatVisuel.REPOS:
            return self._etat_orchestrateur
        if self._flash is not None:
            return self._flash
        if self._jobs or (self._file is not None and self._file.avance()):
            return EtatVisuel.TRANSCRIPTION
        if self._file is not None and self._file.pause() is not None:
            return EtatVisuel.ERREUR
        if self._en_echec:
            return EtatVisuel.ERREUR
        if self._a_voir:
            return EtatVisuel.RESULTAT_A_VOIR
        return EtatVisuel.REPOS

    def _emettre(self) -> None:
        etat = self._etat_courant()
        if etat != self._dernier_emis:
            self._dernier_emis = etat
            self.etat_change.emit(etat)


def _identite(md) -> str | None:
    """Identité horodatée d'une réunion, ou None pour un chemin vide/sentinelle
    (`Path()` de la ligne « en cours », docs/43)."""
    if md is None:
        return None
    chemin = Path(str(md))
    if not chemin.parent.name:
        return None
    return identite_reunion(chemin)
