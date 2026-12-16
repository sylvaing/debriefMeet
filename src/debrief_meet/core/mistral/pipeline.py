"""Orchestration bout-en-bout (§4) : `.md` de réunion → `CR.md` (docs/43).

Point d'entrée **pur** (aucun Qt) appelé par le worker de fond (`ui/generateur_cr_mistral.py`).
Logique adaptative (décision 1, §1) :

1. par défaut, réutilise le **transcript local** déjà produit par l'app (rapide, pas
   d'upload audio) ;
2. repli automatique vers la **transcription Voxtral** des pistes retenues quand il
   n'y a pas de transcript local exploitable (mode enregistrement-seul) ;
3. forçable vers Voxtral via `mistral_source_transcription="voxtral"` (§8).

Dans tous les cas, la rédaction du CR (`cr.py`) est identique (source-agnostique).

Second point d'entrée : `transcrire_reunion` — l'étape Voxtral seule, sans CR
(action liée au raccourci de l'Historique).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from debrief_meet.core.fichiers import (
    NOTE_IMPORT,
    chemin_audio_import,
    chemin_cr_mistral,
    chemin_locuteurs,
    chemins_audio_reunion,
    date_heure_reunion,
    definir_duree,
    duree_reunion,
    est_importee,
    marquer_importee,
    paragraphes_import,
    resoudre_chemin_reunion,
    titre_reunion,
    transcription_en_attente,
)
from debrief_meet.core import lexique
from debrief_meet.core.erreurs_traitement import ErreurAucunAudio
from debrief_meet.core.mistral.client import ClientMistral, ErreurMistral
from debrief_meet.core.mistral.cr import generer_cr
from debrief_meet.core.mistral.fusion import fusionner
from debrief_meet.core.mistral.transcription import analyser_piste, transcrire_fichier
from debrief_meet.core.prompts import CR_SIMPLE_CONTENU, contenu_actif

if TYPE_CHECKING:
    from debrief_meet.core.config import Config

logger = logging.getLogger(__name__)


# Mention ajoutée au .md quand la transcription vient de Voxtral (et non du moteur local).
_NOTE_VOXTRAL = "> Transcription générée par Voxtral (Mistral) depuis l'audio retenu."


# Le prompt du CR explique que « Moi » est le porteur du micro et demande d'attribuer les
# propos. Sur un import rien ne le permet : risque d'attributions inventées (docs/46).
_CONSIGNE_IMPORT = (
    "Cette transcription vient d'un enregistrement unique : les locuteurs ne sont pas "
    "identifiés. N'attribue un propos à une personne que si le texte le dit clairement ; "
    "sinon, rapporte-le sans l'attribuer.")


@dataclass
class _ResultatVoxtral:
    transcript: str
    avec_moi: bool = False
    avec_systeme: bool = False
    importe: bool = False      # piste unique : ni « Moi » ni « Participants »


@dataclass
class _InfosEvenement:
    """Éléments d'association BlueMind exploités pour la transcription et le CR (§7.5)."""
    titre: str | None = None
    noms_invites: list[str] = None  # tous les invités (context_bias transcription)
    participants: list[str] = None  # invités cochés (injectés dans le prompt CR)
    debut_iso: str | None = None    # début de l'événement (iso) — date injectée dans le CR

    def __post_init__(self) -> None:
        self.noms_invites = self.noms_invites or []
        self.participants = self.participants or []


class ErreurAucunAudioMistral(ErreurMistral, ErreurAucunAudio):
    """Toutes les pistes sont absentes ou silencieuses. Reste une `ErreurMistral` (les
    appelants qui la rattrapent comme telle n'ont rien à changer) ET une
    `ErreurAucunAudio`, la catégorie que le panneau sait expliquer."""


def disponible(config: "Config") -> bool:
    """Vrai si une clé API Mistral est configurée (bouton visible, §9.2)."""
    return bool(config.get("mistral_cle_api"))


def _localiser_piste(base: Path) -> Path | None:
    """Piste retenue (.opus prioritaire, sinon .wav) à côté du `.md` ; None si absente."""
    for ext in (".opus", ".wav"):
        candidat = base.with_suffix(ext)
        if candidat.exists():
            return candidat
    return None


def _lire_transcript_local(chemin_md: Path) -> str | None:
    """Contenu du débrief locuteurs s'il existe, sinon du `.md` — None si aucun texte
    exploitable (placeholder « audio seul » ou fichier vide)."""
    if transcription_en_attente(chemin_md):
        return None
    cible = chemin_locuteurs(chemin_md)
    if not cible.exists():
        cible = chemin_md
    try:
        texte = cible.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return texte or None


def _infos_evenement(chemin_md: Path) -> _InfosEvenement:
    """Éléments d'association BlueMind (sidecar `bluemind.json`, docs/40/43) —
    titre de l'événement + invités. Vide si aucune association ou module absent."""
    try:
        from debrief_meet.core.bluemind import association
    except ImportError:
        return _InfosEvenement()
    asso = association.lire(chemin_md)
    if asso is None:
        return _InfosEvenement()
    return _InfosEvenement(
        titre=asso.titre or None,
        noms_invites=[i.nom for i in asso.invites if i.nom],
        participants=[i.nom for i in asso.invites if i.coche and i.nom],
        debut_iso=asso.debut or None,
    )


def _date_lisible(infos: _InfosEvenement, chemin_md: Path) -> str | None:
    """Date FR (« JJ/MM/AAAA HH:MM ») injectée dans le CR. Préfère la date de l'événement
    BlueMind associé (== cartouche invités) ; repli sur la date d'enregistrement (nom du
    dossier), toujours disponible même sans association."""
    if infos.debut_iso:
        try:
            return datetime.fromisoformat(infos.debut_iso).strftime("%d/%m/%Y %H:%M")
        except (ValueError, TypeError):
            pass
    dh = date_heure_reunion(chemin_md)
    return dh.strftime("%d/%m/%Y %H:%M") if dh else None


def _reinserer_bloc_invites(chemin_md: Path) -> None:
    """Après réécriture Voxtral du `.md`, ré-insère le cartouche invités BlueMind que la
    réécriture a effacé (si la réunion est associée). Le contexte CR vient du sidecar, pas
    du texte ; ce bloc est là pour la **cohérence** avec les réunions associées et la
    **portabilité** du `.md` (contexte lisible même hors sidecar). No-op si non associée.

    Logique partagée avec la transcription locale et la diarization (2026-08-24) : le
    correctif ne vivait que sur ce chemin, laissant les `.md` transcrits en local sans
    cartouche."""
    try:
        from debrief_meet.core.bluemind.participants import reinserer_depuis_sidecar
    except ImportError:
        return
    reinserer_depuis_sidecar(chemin_md)


def _transcrire_si_utile(client: ClientMistral, piste: Path | None, analyse,
                         modele: str, langue: str | None, context_bias: list[str],
                         precedente_entiere: bool | None = None):
    if piste is None or analyse is None or analyse.silencieuse:
        return None
    return transcrire_fichier(client, piste, modele, langue, context_bias,
                              precedente_entiere=precedente_entiere, plan=analyse.plan)


def _transcrire_via_voxtral(chemin_md: Path, client: ClientMistral, config: "Config",
                            context_bias: list[str]) -> _ResultatVoxtral:
    """Branche repli (§4 étapes 5-6) : transcrit les pistes retenues puis les fusionne."""
    piste_import = _localiser_piste(chemin_audio_import(chemin_md))
    if piste_import is not None:
        return _transcrire_import(piste_import, client, config, context_bias)
    base_moi, base_systeme = chemins_audio_reunion(chemin_md)
    piste_moi = _localiser_piste(base_moi)
    piste_systeme = _localiser_piste(base_systeme)
    if piste_moi is None and piste_systeme is None:
        raise FileNotFoundError(
            f"Aucune piste audio retenue à côté de {chemin_md.name} "
            "(rétention désactivée ou audio supprimé) — rien à transcrire.")

    analyse_moi = analyser_piste(piste_moi) if piste_moi else None
    analyse_systeme = analyser_piste(piste_systeme) if piste_systeme else None

    _verifier_duree((analyse_moi, analyse_systeme), config)
    langue = config.get("langue")
    modele = config.get("mistral_modele_transcription")

    res_moi = _transcrire_si_utile(client, piste_moi, analyse_moi, modele, langue, context_bias)
    # Le sort de la 1re piste renseigne la 2e sur le sens d'un éventuel 429 : passée
    # entière → fenêtre pleine (attendre puis retenter entier) ; découpée → inutile
    # de tenter l'envoi entier ; absente/silencieuse → aucune information.
    res_systeme = _transcrire_si_utile(
        client, piste_systeme, analyse_systeme, modele, langue, context_bias,
        precedente_entiere=None if res_moi is None else not res_moi.decoupee)
    if res_moi is None and res_systeme is None:
        # Les échecs d'envoi remontent d'eux-mêmes (`transcrire_fichier` lève) : arriver
        # ici veut dire que chaque piste était absente ou SILENCIEUSE — cas « aucun son
        # exploitable » du bandeau (docs/54 §4.8), qui se reconnaît à son type.
        raise ErreurAucunAudioMistral(
            "Transcription Mistral : aucune piste exploitable (silence ou échec).")
    return _ResultatVoxtral(
        transcript=fusionner(res_moi, res_systeme),
        avec_moi=res_moi is not None and bool(res_moi.texte.strip()),
        avec_systeme=res_systeme is not None and bool(res_systeme.texte.strip()),
    )


def _verifier_duree(analyses: tuple, config: "Config") -> None:
    """Lève si la réunion dépasse la limite réglée, avant tout envoi."""
    # Durée de la RÉUNION = la plus longue des pistes, jamais leur somme : les deux
    # sont enregistrées simultanément, donc les additionner double le compte et divise
    # par deux la limite réelle. Vécu le 2026-08-18 : une réunion de 98 min refusée
    # comme « 197 min », et le chiffre affiché ne correspondait à rien que
    # l'utilisatrice pouvait reconnaître.
    duree_max = config.get("mistral_duree_max_min")
    duree_reunion_min = max(
        (a.duree_s / 60 for a in analyses if a is not None), default=0.0)
    if duree_max is not None and duree_reunion_min > duree_max:
        raise ErreurMistral(
            f"Réunion trop longue pour la transcription cloud "
            f"({duree_reunion_min:.0f} min > limite {duree_max} min réglée dans "
            "Préférences › Transcription › Réglages avancés).")


def _transcrire_import(piste: Path, client: ClientMistral, config: "Config",
                       context_bias: list[str]) -> _ResultatVoxtral:
    """Réunion importée (#25) : une piste où tout le monde parle, donc aucune fusion ni
    étiquette. Compaction, découpage et limite de durée s'appliquent comme aux autres."""
    analyse = analyser_piste(piste)
    _verifier_duree((analyse,), config)
    res = _transcrire_si_utile(client, piste, analyse, config.get("mistral_modele_transcription"),
                               config.get("langue"), context_bias)
    corps = "" if res is None else paragraphes_import(
        res.texte, [(s.debut, s.fin, s.texte) for s in res.segments])
    if not corps:
        raise ErreurAucunAudioMistral(
            "Transcription Mistral : aucun son exploitable dans le fichier importé.")
    return _ResultatVoxtral(transcript=corps, importe=True)


def _ecrire_transcript_local(chemin_md: Path, res: _ResultatVoxtral) -> None:
    """Réécrit le `.md` local avec la transcription Voxtral (remplace le placeholder
    « audio seul »), en mentionnant que la transcription vient de Voxtral. Préserve le
    titre et la durée. Miroir de `core.transcription_differee._ecrire_md`."""
    dh = date_heure_reunion(chemin_md)
    titre = titre_reunion(chemin_md) or (
        f"Réunion — {dh.strftime('%Y-%m-%d %H:%M')}" if dh else chemin_md.parent.name)
    duree = duree_reunion(chemin_md)              # lus AVANT réécriture (les commentaires
    importee = est_importee(chemin_md)            # sont perdus)
    lignes = [f"# {titre}", "", f"> {NOTE_IMPORT}" if res.importe else _NOTE_VOXTRAL]
    if not res.avec_systeme and not res.importe:
        lignes.append("> ⚠️ Audio système non disponible — transcription micro uniquement.")
    if not res.avec_moi and not res.importe:
        lignes.append("> ⚠️ Microphone non disponible — transcription audio système uniquement.")
    lignes += ["", "---", "", res.transcript]
    chemin_md.write_text("\n".join(lignes).rstrip() + "\n", encoding="utf-8")
    if importee:
        marquer_importee(chemin_md)
    if duree is not None:
        definir_duree(chemin_md, duree)


def _message_ecriture_impossible(chemin_md: Path, exc: PermissionError) -> str:
    """Ce que l'utilisateur peut faire quand `transcription.md` refuse l'écriture.

    Terrain 2026-11-23 (Windows) : `[Errno 13] Permission denied` sur un fichier qui se
    lisait encore — verrou d'une autre application, attribut lecture seule ou accès
    contrôlé aux dossiers. Le message brut ne disait rien de tout ça (docs/42 §10.9).

    `PermissionError` seulement : un dossier supprimé pendant le job (`FileNotFoundError`)
    doit continuer d'échouer tel quel, et ce message le décrirait à tort (docs/43 §16)."""
    return (f"Impossible d'écrire {chemin_md.name} ({exc.strerror or exc}) — le fichier "
            "est sans doute ouvert dans une autre application ou en lecture seule. "
            "Fermez-le (ou redémarrez l'ordinateur), puis relancez.")


def transcrire_reunion(chemin_md: Path, config: "Config") -> Path:
    """Transcription distante **seule** — réécrit `transcription.md`, ne produit aucun CR.

    Même étape Voxtral que le repli de `generer_cr_reunion` (mêmes limites de durée,
    mêmes replis réseau, même biais de contexte), mais la chaîne s'arrête après
    l'écriture du transcript : c'est l'action liée au raccourci de l'Historique, pour
    récupérer le texte d'une réunion sans dépenser un appel de rédaction.

    Retourne le `.md` réécrit. Lève `ErreurMistral` (ou une sous-classe) sur tout
    échec — jamais de fichier partiel écrit.
    """
    # Le dossier a pu être renommé entre le geste et le démarrage effectif du worker,
    # et il pourra l'être encore pendant l'upload (docs/43 §16).
    chemin_md = resoudre_chemin_reunion(chemin_md)
    cle_api = config.get("mistral_cle_api")
    if not cle_api:
        raise ErreurMistral("Aucune clé API Mistral configurée (Préférences › Transcription).")

    infos = _infos_evenement(chemin_md)
    # Biais identique au pipeline CR : invités BlueMind d'abord, puis les termes
    # « à écrire » du lexique sous le même interrupteur (docs/46 §5.3).
    context_bias = list(infos.noms_invites)
    if config.get("lexique_actif"):
        context_bias += lexique.termes_biais(config.get("lexique_corrections"))

    with ClientMistral(config.get("mistral_base_url"), cle_api) as client:
        res = _transcrire_via_voxtral(chemin_md, client, config, context_bias)

    chemin_md = resoudre_chemin_reunion(chemin_md)   # l'upload a duré des minutes
    try:
        _ecrire_transcript_local(chemin_md, res)
    except PermissionError as exc:
        # Ici l'écriture EST la tâche : on ne peut qu'échouer, mais en disant quoi faire.
        raise ErreurMistral(_message_ecriture_impossible(chemin_md, exc)) from exc
    _reinserer_bloc_invites(chemin_md)               # la réécriture a effacé le cartouche
    # `locuteurs.md` décrit la transcription qu'on vient de REMPLACER. Le garder serait
    # pire que le supprimer : `_lire_transcript_local` lui donne la priorité, donc le
    # prochain CR serait rédigé sur l'ancien texte sans que rien ne le signale. L'UI
    # annonce cette suppression dans sa confirmation de remplacement.
    perime = chemin_locuteurs(chemin_md)
    if perime.exists():
        perime.unlink()
        logger.info("Débrief locuteurs supprimé (périmé par la transcription Voxtral) : %s", perime)
    logger.info("Transcription Voxtral écrite : %s", chemin_md)
    return chemin_md


def generer_cr_reunion(chemin_md: Path, config: "Config", prompt: str | None = None) -> Path:
    """Point d'entrée unique du pipeline — produit `CR.md` et retourne son chemin.

    `prompt` : contenu de prompt ponctuel pour ce CR (choisi dans l'UI) ; None ou
    vide → prompt actif de la config, repli sur le CR simple.

    Lève `ErreurMistral` (ou une sous-classe de `core.mistral.client`) sur tout échec
    — jamais de fichier partiel écrit."""
    # Le dossier a pu être renommé entre le clic et le démarrage effectif du worker
    # (association BlueMind, édition du titre) — et il pourra l'être encore pendant les
    # minutes qui suivent : chaque écriture re-résout le chemin (docs/43 §6).
    chemin_md = resoudre_chemin_reunion(chemin_md)
    cle_api = config.get("mistral_cle_api")
    if not cle_api:
        raise ErreurMistral("Aucune clé API Mistral configurée (Préférences › Transcription).")

    if prompt is None or not prompt.strip():
        prompt = contenu_actif(config.get("prompts"), config.get("prompt_actif")) or CR_SIMPLE_CONTENU
    # Bloc de corrections ajouté ici, APRÈS la résolution (ponctuel > actif > CR simple) :
    # un seul site couvre tous les chemins d'entrée (docs/46 §5.1).
    prompt = lexique.completer_prompt(prompt, config)
    if est_importee(chemin_md):
        prompt = lexique.inserer_consigne(prompt, _CONSIGNE_IMPORT)
    infos = _infos_evenement(chemin_md)                       # éléments d'association (§7.5)
    sujet = infos.titre or titre_reunion(chemin_md)
    forcer_voxtral = config.get("mistral_source_transcription") == "voxtral"
    # « transcription pas encore réalisée » = placeholder audio-seul : dans ce cas la
    # transcription Voxtral est réécrite dans le .md local (avec mention Voxtral).
    en_attente = transcription_en_attente(chemin_md)
    transcript = None if forcer_voxtral else _lire_transcript_local(chemin_md)
    source = "local"

    # Biais Voxtral : invités BlueMind d'abord (prioritaires dans la coupe à 100 jetons
    # de `_construire_donnees`), puis les termes « à écrire » du lexique — même
    # interrupteur `lexique_actif` que l'injection prompt (docs/46 §5.3).
    context_bias = list(infos.noms_invites)
    if config.get("lexique_actif"):
        context_bias += lexique.termes_biais(config.get("lexique_corrections"))

    with ClientMistral(config.get("mistral_base_url"), cle_api) as client:
        if transcript is None:
            res = _transcrire_via_voxtral(chemin_md, client, config, context_bias)
            transcript = res.transcript
            source = "voxtral"
            if en_attente:
                # La transcription Voxtral a duré : le dossier a pu être renommé depuis
                # les lectures ci-dessus (cas réel du 2026-08-26 16:19, échec à 347 ms
                # de la fin de l'upload).
                chemin_md = resoudre_chemin_reunion(chemin_md)
                try:
                    _ecrire_transcript_local(chemin_md, res)  # récupère la transcription en local
                    _reinserer_bloc_invites(chemin_md)        # la réécriture a effacé le cartouche
                except PermissionError as exc:
                    # Le transcript est en mémoire et déjà facturé : le CR n'en a pas
                    # besoin sur disque. Terrain 2026-11-23 : 4 transcriptions de 102 min
                    # payées puis jetées, CR jamais rédigé, faute de pouvoir réécrire un
                    # transcription.md verrouillé (docs/42 §10.9).
                    logger.warning("Transcription Voxtral non enregistrée, CR rédigé quand "
                                   "même — %s", _message_ecriture_impossible(chemin_md, exc))
        cr_markdown, _usage_cr = generer_cr(
            client, transcript, prompt, config.get("mistral_modele_cr"),
            sujet=sujet, participants=infos.participants, date=_date_lisible(infos, chemin_md))

    # Idem après la rédaction du CR, la plus longue étape (cas réel du 2026-08-26 16:26 :
    # lecture passée, écriture du CR.md dans un dossier déjà renommé).
    chemin_md = resoudre_chemin_reunion(chemin_md)
    chemin_cr = chemin_cr_mistral(chemin_md)
    try:
        chemin_cr.write_text(cr_markdown.strip() + "\n", encoding="utf-8")
    except PermissionError as exc:
        raise ErreurMistral(_message_ecriture_impossible(chemin_cr, exc)) from exc
    logger.info("CR Mistral généré (source=%s, %d invité(s)) : %s",
                source, len(infos.participants), chemin_cr)
    return chemin_cr
