"""Quel état → quelles actions : la barre d'actions et le menu ⋯ du panneau de détail
(docs/54 §4.3), en **fonction pure**.

Le panneau ne décide de rien : il peint la `BarreActions` rendue ici et renvoie la
clé de l'action cliquée à `ReunionView`, qui l'exécute. Tout le comportement « une
action principale par état » se teste donc sans widget, contre les tableaux de la
spec (`tests/test_actions_reunion.py`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto

from debrief_meet.ui.status_pill import HistoryState

# Clés d'action — l'unique vocabulaire partagé entre ce module, le panneau et la vue.
TRANSCRIRE = "transcrire"                    # transcription (locale en mode local)
TRANSCRIRE_MISTRAL = "transcrire_mistral"    # Retranscrire / transcription distante
GENERER_CR = "generer_cr"                    # argument : contenu du prompt, ou None
ASSISTANT_MISTRAL = "assistant_mistral"      # pas de clé : ouvrir l'assistant
COPIER_CR_RICHE = "copier_cr_riche"
COPIER_CR_TEXTE = "copier_cr_texte"
COPIER_CR_MARKDOWN = "copier_cr_markdown"
COPIER_TRANSCRIPTION = "copier_transcription"
COPIER_FICHIER = "copier_fichier"
IDENTIFIER_LOCUTEURS = "identifier_locuteurs"
ASSISTANT_LOCUTEURS = "assistant_locuteurs"  # modèle de diarization absent
NOMMER_LOCUTEURS = "nommer_locuteurs"
OUVRIR_DOSSIER = "ouvrir_dossier"
SUPPRIMER_AUDIO = "supprimer_audio"
SUPPRIMER = "supprimer"

LIBELLE_EN_COURS_CR = "Génération du CR en cours…"
LIBELLE_EN_COURS_TRANSCRIPTION = "Transcription en cours…"
LIBELLE_EN_COURS_TRANSCRIPTION_LOCALE = "Transcription sur cet ordinateur…"
LIBELLE_IDENTIFICATION = "Identification des locuteurs…"
TOOLTIP_JOB_ACTIF = "Une tâche est déjà en cours"


class EtatLocuteurs(Enum):
    AUCUN = auto()        # pas de `locuteurs.md`
    EN_COURS = auto()     # diarization en cours sur cette réunion
    DETECTES = auto()     # étiquettes génériques (Présent 1, Distant 2…) à nommer
    NOMMES = auto()


@dataclass(frozen=True)
class Variante:
    """Entrée du menu d'une flèche (split button)."""
    libelle: str
    cle: str
    note: str = ""
    argument: object = None


@dataclass(frozen=True)
class ActionPrincipale:
    libelle: str
    cle: str
    actif: bool = True
    tooltip: str = ""
    variantes: tuple[Variante, ...] = ()
    argument: object = None


@dataclass(frozen=True)
class EntreeMenu:
    libelle: str
    cle: str
    raccourci: str = ""
    danger: bool = False
    actif: bool = True
    separateur_avant: bool = False


@dataclass(frozen=True)
class BoutonLocuteurs:
    libelle: str
    cle: str


@dataclass(frozen=True)
class BarreActions:
    principale: ActionPrincipale | None = None
    en_cours: str | None = None          # indicateur orange à la place du bouton
    copier_transcription: bool = False
    locuteurs: BoutonLocuteurs | None = None
    locuteurs_en_cours: bool = False
    menu: tuple[EntreeMenu, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ContexteActions:
    """Tout ce dont la décision dépend, et rien d'autre (pas de widget, pas de disque)."""
    etat: HistoryState
    local: bool = False
    # None = interco Mistral absente (pas de gestionnaire) ; False = pas de clé.
    mistral: bool | None = True
    prompts: tuple[tuple[str, str], ...] = ()   # (titre, contenu) exploitables
    prompt_actif: int = 0
    audio: bool = True
    locuteurs: EtatLocuteurs = EtatLocuteurs.AUCUN
    nb_locuteurs: int = 0
    diarization_prete: bool = False
    moteur_local: bool = False                  # transcription locale lançable
    job_actif: bool = False                     # un traitement tourne (une seule file)
    a_transcription: bool = False               # transcription réelle (pas le marqueur)
    raccourci_transcrire: str = "⌘T"
    raccourci_supprimer: str = "⌫"


def _variantes_prompts(ctx: ContexteActions) -> tuple[Variante, ...]:
    """Choix **ponctuel** du prompt — seulement s'il y a une alternative (≥ 2)."""
    if len(ctx.prompts) < 2:
        return ()
    return tuple(
        Variante(titre or "Sans titre", GENERER_CR,
                 note="par défaut" if i == ctx.prompt_actif else "",
                 argument=None if i == ctx.prompt_actif else contenu)
        for i, (titre, contenu) in enumerate(ctx.prompts))


VARIANTES_COPIE_CR = (
    Variante("Mis en forme", COPIER_CR_RICHE, note="Pipedrive, webmail"),
    Variante("Texte brut", COPIER_CR_TEXTE),
    Variante("Markdown", COPIER_CR_MARKDOWN),
)


def _principale(ctx: ContexteActions) -> ActionPrincipale | None:
    occupe = ctx.job_actif
    tooltip_occupe = TOOLTIP_JOB_ACTIF if occupe else ""
    if ctx.etat is HistoryState.AUDIO_SEUL:
        if not ctx.audio:
            return ActionPrincipale("Transcrire", TRANSCRIRE, actif=False,
                                    tooltip="Aucun audio à transcrire")
        if ctx.local and ctx.moteur_local:
            return ActionPrincipale("Transcrire", TRANSCRIRE, actif=not occupe,
                                    tooltip=tooltip_occupe or "Transcrire sur cet ordinateur")
        if ctx.mistral is None:
            return ActionPrincipale("Transcrire", TRANSCRIRE, actif=False,
                                    tooltip="Moteur de transcription indisponible")
        if ctx.mistral is False:
            return ActionPrincipale("Transcrire", ASSISTANT_MISTRAL,
                                    tooltip="Configurer la clé Mistral pour transcrire")
        return ActionPrincipale("Transcrire", TRANSCRIRE_MISTRAL, actif=not occupe,
                                tooltip=tooltip_occupe or "Transcrire avec Mistral")
    if ctx.etat is HistoryState.TRANSCRIT:
        if ctx.mistral is None:
            return None
        if ctx.mistral is False:
            # Jamais un bouton grisé : sans clé, le geste mène à l'assistant (§4.3).
            return ActionPrincipale("Générer le CR", ASSISTANT_MISTRAL,
                                    tooltip="Configurer la clé Mistral pour générer le CR")
        return ActionPrincipale("Générer le CR", GENERER_CR, actif=not occupe,
                                tooltip=tooltip_occupe or "Générer le CR (Mistral)",
                                variantes=_variantes_prompts(ctx) if not occupe else ())
    if ctx.etat is HistoryState.CR_DISPONIBLE:
        return ActionPrincipale("Copier le CR", COPIER_CR_RICHE,
                                tooltip="Copier le CR mis en forme",
                                variantes=VARIANTES_COPIE_CR)
    return None


def _menu(ctx: ContexteActions) -> tuple[EntreeMenu, ...]:
    supprimer = EntreeMenu("Supprimer la réunion", SUPPRIMER,
                           raccourci=ctx.raccourci_supprimer, danger=True)
    if ctx.etat not in (HistoryState.TRANSCRIT, HistoryState.CR_DISPONIBLE):
        return (supprimer,)
    entrees: list[EntreeMenu] = []
    if ctx.mistral is not None:
        entrees.append(EntreeMenu(
            "Retranscrire avec Mistral" if ctx.local else "Retranscrire",
            TRANSCRIRE_MISTRAL if ctx.mistral else ASSISTANT_MISTRAL,
            raccourci=ctx.raccourci_transcrire,
            actif=ctx.audio and not ctx.job_actif))
    if ctx.local and ctx.locuteurs is EtatLocuteurs.NOMMES:
        entrees.append(EntreeMenu("Renommer les locuteurs", NOMMER_LOCUTEURS))
    entrees.append(EntreeMenu("Supprimer l'audio (garde le texte)", SUPPRIMER_AUDIO,
                              danger=True, actif=ctx.audio, separateur_avant=bool(entrees)))
    entrees.append(supprimer)
    return tuple(entrees)


def _locuteurs(ctx: ContexteActions) -> tuple[BoutonLocuteurs | None, bool]:
    """Mode local seulement : Identifier → « Identification… » → Nommer (N) → rien."""
    if not ctx.local or ctx.etat not in (HistoryState.TRANSCRIT, HistoryState.CR_DISPONIBLE):
        return None, False
    if ctx.locuteurs is EtatLocuteurs.EN_COURS:
        return None, True
    if ctx.locuteurs is EtatLocuteurs.AUCUN:
        if not ctx.audio or ctx.job_actif:
            return None, False
        cle = IDENTIFIER_LOCUTEURS if ctx.diarization_prete else ASSISTANT_LOCUTEURS
        return BoutonLocuteurs("Identifier les locuteurs", cle), False
    if ctx.locuteurs is EtatLocuteurs.DETECTES:
        return BoutonLocuteurs(f"Nommer les locuteurs ({ctx.nb_locuteurs})", NOMMER_LOCUTEURS), False
    return None, False


def barre_actions(ctx: ContexteActions) -> BarreActions:
    """La barre d'actions du panneau pour une réunion (tableau docs/54 §4.3)."""
    if ctx.etat is HistoryState.EN_COURS:
        return BarreActions()
    en_cours = None
    if ctx.etat is HistoryState.CR_EN_COURS:
        en_cours = LIBELLE_EN_COURS_CR
    elif ctx.etat is HistoryState.TRANSCRIPTION_EN_COURS:
        en_cours = (LIBELLE_EN_COURS_TRANSCRIPTION_LOCALE if ctx.local
                    else LIBELLE_EN_COURS_TRANSCRIPTION)
    locuteurs, locuteurs_en_cours = _locuteurs(ctx)
    return BarreActions(
        principale=None if en_cours else _principale(ctx),
        en_cours=en_cours,
        # Comme la maquette : la transcription reste copiable pendant que le CR se
        # rédige (elle existe), pas pendant qu'elle se fait.
        copier_transcription=(ctx.etat in (HistoryState.TRANSCRIT, HistoryState.CR_DISPONIBLE)
                              or (ctx.etat is HistoryState.CR_EN_COURS and ctx.a_transcription)),
        locuteurs=locuteurs,
        locuteurs_en_cours=locuteurs_en_cours,
        menu=_menu(ctx),
    )
