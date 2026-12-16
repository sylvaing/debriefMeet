"""Exécute la file de traitements (ticket #15) — SEUL appelant des `lancer*()`.

`core/file_traitements.py` décide, ce module traduit : il lance l'étape voulue par l'un
des deux gestionnaires de jobs, écoute sa fin, et passe à la suite quand le thread est
réellement terminé (`libre`), jamais avant. Aucune question à l'utilisateur ne part
d'ici : elles sont posées à l'ajout (F3). Vit dans `__main__`, comme les gestionnaires.

Le journal cite les réunions par leur identité horodatée, jamais par leur titre.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable

from PySide6.QtCore import QObject, Signal, Slot

from debrief_meet.core import mode_transcription
from debrief_meet.core.erreurs_traitement import (
    Categorie,
    ErreurTraitement,
    depuis_message,
)
from debrief_meet.core.fichiers import (
    identite_reunion,
    pistes_audio_existantes,
    resoudre_chemin_reunion,
    transcription_en_attente,
)
from debrief_meet.core.file_traitements import (
    TRANSCRIPTIONS,
    Ajout,
    Bilan,
    Element,
    Etape,
    FileTraitements,
    Fin,
    Pause,
)
from debrief_meet.core.prompts import contenu_actif

if TYPE_CHECKING:
    from debrief_meet.core.config import Config
    from debrief_meet.ui.generateur_cr_mistral import GestionnaireCRMistral
    from debrief_meet.ui.gestionnaire_diarization import GestionnaireDiarization

logger = logging.getLogger(__name__)


class GestionnaireFile(QObject):
    change = Signal()               # rangs, élément en cours ou pause : à repeindre
    terminee = Signal(object)       # Bilan — plus rien à faire
    en_pause = Signal(object)       # ErreurTraitement qui a arrêté la file
    refusee = Signal(object, object)   # Path, ErreurTraitement : échec avant tout job

    def __init__(self, config: "Config",
                 local: "GestionnaireDiarization | None" = None,
                 mistral: "GestionnaireCRMistral | None" = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._local = local
        self._mistral = mistral
        self._file = FileTraitements()
        self._lance = False              # un thread lancé par la file n'est pas fini
        self._abandonnee = False
        self._fin: Fin | None = None
        self._pause_a_dire: ErreurTraitement | None = None
        self._moteur_reserve: Callable[[], bool] = lambda: False
        if local is not None:
            local.termine.connect(self._sur_succes)
            local.echoue.connect(self._sur_echec_local)
            local.libre.connect(self._sur_libre)
        if mistral is not None:
            mistral.termine.connect(self._sur_succes)
            mistral.transcription_terminee.connect(self._sur_succes)
            mistral.echoue.connect(self._sur_echec_mistral)
            mistral.transcription_echouee.connect(self._sur_echec_mistral)
            mistral.libre.connect(self._sur_libre)

    # ── État (lu par les écrans) ───────────────────────────────────────────────

    def en_cours(self) -> Element | None:
        """Élément dont une étape tourne (ou va tourner, entre deux étapes)."""
        element = self._file.en_cours
        return element if element is not None and element.etapes else None

    def en_attente(self) -> list[Element]:
        return self._file.en_attente()

    def pause(self) -> Pause | None:
        return self._file.pause

    def rang(self, md: Path) -> int | None:
        return self._file.rang(identite_reunion(md))

    def element(self, md: Path) -> Element | None:
        return self._file.element(identite_reunion(md))

    def vide(self) -> bool:
        return self._file.vide() and not self._lance

    def avance(self) -> bool:
        """Un traitement tourne ou doit encore partir. Une file en pause n'avance pas."""
        return (self._lance or self._job_actif()
                or (bool(self._file.en_attente()) and self._file.pause is None))

    def prochain_rang(self, locale: bool = False) -> int | None:
        """Rang qu'aurait une réunion ajoutée maintenant ; None si elle partirait
        tout de suite. `locale` : son traitement commencerait par cet ordinateur."""
        if (not self._lance and not self._job_actif() and self._file.vide()
                and not (locale and self._moteur_reserve())):
            return None
        return len(self._file.en_attente()) + 1

    def taille_lot(self) -> int:
        return self._file.taille_lot()

    def travail_local(self) -> bool:
        return self._file.travail_local()

    def attend_la_reunion(self, element: Element) -> bool:
        """Étape locale retenue par une réunion transcrite en direct (#19)."""
        return element.locale and self._moteur_reserve()

    def derniere_fin(self) -> Fin | None:
        """Étape qui vient de s'achever. Posée avant que les écrans ne reçoivent la fin
        du job : la file est construite, donc branchée, avant eux."""
        return self._fin

    def definir_moteur_reserve(self, predicat: Callable[[], bool]) -> None:
        self._moteur_reserve = predicat

    # ── Demandes ───────────────────────────────────────────────────────────────

    def transcrire(self, reunions: Iterable[Path], *, mistral: bool = False) -> list[Ajout]:
        etapes = [Etape.TRANSCRIPTION_MISTRAL if mistral else Etape.TRANSCRIPTION_LOCALE]
        return self._demander([(md, etapes, None, False) for md in reunions])

    def identifier_locuteurs(self, md: Path) -> Ajout:
        return self._demander([(md, [Etape.LOCUTEURS], None, False)])[0]

    def generer_cr(self, reunions: Iterable[Path], prompt: str | None = None) -> list[Ajout]:
        """Transcrit d'abord les réunions qui n'ont pas de texte. `prompt` None = le
        modèle actif, figé maintenant."""
        prompt = self._prompt_fige(prompt)
        return self._demander([(md, *self._plan_cr(md, prompt)) for md in reunions])

    def _plan_cr(self, md: Path, prompt: str | None) -> tuple[list[Etape], str | None, bool]:
        """Étapes d'un CR. En mode local, l'audio ne part chez Mistral que si le réglage
        le demande : une réunion sans texte passe d'abord par Whisper."""
        if self._cr_transcrit():
            return [Etape.CR], prompt, transcription_en_attente(md) or self._source_voxtral()
        if transcription_en_attente(md):
            return [Etape.TRANSCRIPTION_LOCALE, Etape.CR], prompt, False
        return [Etape.CR], prompt, False

    def _cr_transcrit(self) -> bool:
        """Le pipeline du CR peut-il transcrire lui-même, donc envoyer l'audio ?"""
        # Sans moteur local, la vue propose déjà « Transcrire » chez Mistral.
        return (not mode_transcription.avec_transcription_locale() or self._source_voxtral()
                or self._local is None or not self._local.disponible())

    def cr_envoie_l_audio(self, md: Path) -> bool:
        """Ce CR, demandé maintenant, ferait-il partir l'audio chez Mistral ?"""
        return self._plan_cr(md, None)[2]

    def _source_voxtral(self) -> bool:
        return self._config.get("mistral_source_transcription") == "voxtral"

    def _prompt_fige(self, prompt: str | None) -> str | None:
        if prompt is not None:
            return prompt
        return contenu_actif(self._config.get("prompts"), self._config.get("prompt_actif"))

    def _demander(self, demandes: list[tuple]) -> list[Ajout]:
        resultats = []
        for md, etapes, prompt, cr_transcrit in demandes:
            ajout = self._file.demander(md, etapes, prompt=prompt, cr_transcrit=cr_transcrit)
            if ajout is not Ajout.DEJA:
                logger.info("File : réunion %s ajoutée (%s, %s), %d en attente",
                            identite_reunion(md), ajout.value,
                            "+".join(e.value for e in etapes), len(self._file.en_attente()))
            resultats.append(ajout)
        if not self._avancer():
            self.change.emit()
        return resultats

    def retirer(self, md: Path) -> bool:
        identite = identite_reunion(md)
        if not self._file.retirer(identite):
            return False
        logger.info("File : réunion %s retirée, %d en attente", identite,
                    len(self._file.en_attente()))
        self.change.emit()
        return True

    def vider(self) -> None:
        n = self._file.vider()
        if n:
            logger.info("File : vidée, %d réunion(s) retirée(s)", n)
            self.change.emit()

    def reprendre(self) -> None:
        if self._file.pause is None:
            return
        self._file.reprendre()
        logger.info("File : reprise, %d en attente", len(self._file.en_attente()))
        if not self._avancer():
            self.change.emit()

    def abandonner(self) -> None:
        """À la fermeture, AVANT le `terminer()` des gestionnaires : la fin du job
        qu'ils attendent ne doit rien relancer."""
        self._abandonnee = True
        n = self._file.vider()
        if n:
            logger.info("File : abandonnée à la fermeture, %d réunion(s) en attente", n)

    @Slot()
    def poursuivre(self) -> None:
        """Relance ce qui attendait une condition extérieure (fin d'enregistrement)."""
        self._avancer()

    # ── Déroulement ────────────────────────────────────────────────────────────

    def _job_actif(self) -> bool:
        return any(g is not None and g.job_en_cours() is not None
                   for g in (self._local, self._mistral))

    def _avancer(self) -> bool:
        """Lance le prochain traitement possible, ou constate qu'il n'y en a plus. Faux
        (et rien n'est émis) si un job tourne encore."""
        if self._abandonnee or self._lance or self._job_actif():
            return False
        while (element := self._file.suivant(self.attend_la_reunion)) is not None:
            element.md = resoudre_chemin_reunion(element.md)
            if not element.md.exists():
                logger.info("File : réunion %s introuvable, retirée", element.identite)
                self._file.oublier_en_cours()
                continue
            erreur = self._preparer(element)
            if erreur is None and self._lancer(element):
                self.change.emit()
                return True
            erreur = erreur or depuis_message("Le traitement n'a pas pu démarrer.")
            self._echec(erreur)
            self.refusee.emit(element.md, erreur)
        bilan = self._file.clore()
        if bilan is not None:
            self._journaliser_bilan(bilan)
            # Avant `change` : l'icône passe de l'orange au vert sans repasser au repos.
            self.terminee.emit(bilan)
        self.change.emit()
        erreur, self._pause_a_dire = self._pause_a_dire, None
        if erreur is not None and self._file.pause is not None:
            self.en_pause.emit(erreur)
        return True

    def _preparer(self, element: Element) -> ErreurTraitement | None:
        """Revérifie au lancement ce qui était vrai à l'ajout ; l'attente peut avoir
        duré des heures."""
        etape = element.etape
        sans_texte = transcription_en_attente(element.md)
        if etape is Etape.CR and sans_texte and not element.cr_transcrit:
            # Ajoutée pendant que sa transcription tournait, qui a échoué depuis. Le
            # pipeline enverrait l'audio : on repasse par Whisper, une fois.
            if TRANSCRIPTIONS & set(element.faites) or self._local is None:
                return depuis_message("La réunion n'a pas été transcrite.")
            self._file.inserer_etape(Etape.TRANSCRIPTION_LOCALE)
            etape = element.etape
        exige_audio = etape is not Etape.CR or sans_texte
        if exige_audio and not pistes_audio_existantes(element.md):
            return ErreurTraitement(Categorie.AUTRE, "L'audio de la réunion n'est plus là.")
        if etape in (Etape.TRANSCRIPTION_MISTRAL, Etape.CR):
            if self._mistral is None or not self._mistral.disponible():
                return ErreurTraitement(Categorie.CLE, "Aucune clé API Mistral configurée.")
        elif self._local is None or not (
                self._local.disponible() if etape is Etape.TRANSCRIPTION_LOCALE
                else self._local.diarization_prete()):
            return depuis_message("Le moteur de transcription local n'est pas disponible.")
        return None

    def _lancer(self, element: Element) -> bool:
        etape = element.etape
        self._lance = True
        if etape is Etape.TRANSCRIPTION_LOCALE:
            parti = self._local.lancer_transcription(element.md)
        elif etape is Etape.LOCUTEURS:
            parti = self._local.lancer(element.md)
        elif etape is Etape.TRANSCRIPTION_MISTRAL:
            parti = self._mistral.lancer_transcription(element.md)
        else:
            parti = self._mistral.lancer(element.md, prompt=element.prompt)
        self._lance = bool(parti)
        return self._lance

    @Slot(object, object)
    def _sur_succes(self, *_args) -> None:
        self._fin = self._file.etape_reussie() if self._lance else None

    @Slot(object, str)
    def _sur_echec_local(self, _md: object, message: str) -> None:
        self._sur_echec(self._local, message)

    @Slot(object, str)
    def _sur_echec_mistral(self, _md: object, message: str) -> None:
        self._sur_echec(self._mistral, message)

    def _sur_echec(self, gestionnaire, message: str) -> None:
        self._fin = None
        if not self._lance:
            return
        erreur = gestionnaire.derniere_erreur()
        if not isinstance(erreur, ErreurTraitement) or erreur.message != message:
            erreur = depuis_message(message)
        self._echec(erreur)

    def _echec(self, erreur: ErreurTraitement) -> None:
        self._fin = self._file.etape_echouee(erreur)
        if self._fin is not None and self._fin.pause:
            self._pause_a_dire = erreur
            logger.warning("File : en pause (%s), %d en attente", erreur.categorie.value,
                           len(self._file.en_attente()))

    @Slot()
    def _sur_libre(self) -> None:
        self._lance = False
        self._avancer()

    def _journaliser_bilan(self, bilan: Bilan) -> None:
        logger.info("File : terminée, %d réunion(s) traitée(s), %d en échec",
                    bilan.total, len(bilan.echecs))
