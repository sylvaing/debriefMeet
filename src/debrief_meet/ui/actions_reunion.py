"""Quel état → quelles actions : la barre d'actions et le menu ⋯ du panneau de détail
(docs/54 §4.3), en **fonction pure**.

Le panneau ne décide de rien : il peint la `BarreActions` rendue ici et renvoie la
clé de l'action cliquée à `ReunionView`, qui l'exécute. Tout le comportement « une
action principale par état » se teste donc sans widget, contre les tableaux de la
spec (`tests/test_actions_reunion.py`).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from debrief_meet.core.erreurs_traitement import Categorie, ErreurTraitement
from debrief_meet.ui.status_pill import HistoryState
from debrief_meet.ui.textes_file import (
    PAUSES,
    note_avant_ajout,
    ordinal,
    texte_pause_reunion,
)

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
SUPPRIMER = "supprimer"
# Échec d'un traitement (docs/54 §4.8)
REESSAYER = "reessayer"                      # relance le traitement qui a échoué
COPIER_DETAIL = "copier_detail"              # message complet, pour le support
OUVRIR_CONSOLE_MISTRAL = "ouvrir_console_mistral"
CORRIGER_CLE = "corriger_cle"                # assistant Mistral, directement à l'étape 3
VERIFIER_MICRO = "verifier_micro"            # Préférences (réglages audio)
RETIRER_DE_LA_FILE = "retirer_de_la_file"

# Traitement qui a échoué — décide de ce que « Réessayer » relance.
TACHE_CR = "cr"
TACHE_TRANSCRIPTION_MISTRAL = "transcription_mistral"
TACHE_TRANSCRIPTION_LOCALE = "transcription"
TACHE_LOCUTEURS = "diarization"

LIBELLE_EN_COURS_CR = "Génération du CR en cours…"
LIBELLE_EN_COURS_TRANSCRIPTION = "Transcription en cours…"
LIBELLE_EN_COURS_TRANSCRIPTION_LOCALE = "Transcription sur cet ordinateur…"
LIBELLE_IDENTIFICATION = "Identification des locuteurs…"
TOOLTIP_JOB_ICI = "Un traitement est en cours sur cette réunion"
TRANSCRIRE_PUIS_CR = "Transcrire puis générer le CR"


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
class EchecReunion:
    """Échec non résolu du dernier traitement d'une réunion : sa cause classée et ce
    qu'il faudrait relancer. `prompt` = prompt ponctuel du CR raté (None = actif)."""
    tache: str
    erreur: ErreurTraitement
    prompt: str | None = None
    puis_cr: bool = False       # le CR demandé ensuite n'a pas été tenté


@dataclass(frozen=True)
class Bandeau:
    """Bandeau d'échec du panneau : ton (`ambre`/`rouge`/`gris`), titre, texte."""
    ton: str
    titre: str
    texte: str


@dataclass(frozen=True)
class BoutonEchec:
    libelle: str
    cle: str
    style: str = "sec"      # « prim » (plein), « sec » (contour), « danger » (contour rouge)
    actif: bool = True
    tooltip: str = ""


TON_AMBRE, TON_ROUGE, TON_GRIS = "ambre", "rouge", "gris"

_TITRES_GENERIQUES = {
    TACHE_CR: "La génération du CR a échoué",
    TACHE_TRANSCRIPTION_MISTRAL: "La transcription a échoué",
    TACHE_TRANSCRIPTION_LOCALE: "La transcription a échoué",
    TACHE_LOCUTEURS: "L'identification des locuteurs a échoué",
}


def bandeau_echec(echec: EchecReunion, importee: bool = False) -> Bandeau:
    """Libellés du bandeau (maquette `Erreurs`, tableau docs/54 §4.8)."""
    cat = echec.erreur.categorie
    if cat is Categorie.QUOTA:
        # « Le découpage automatique a aussi échoué » n'est vrai que pour l'audio : un
        # 429 sur la rédaction du CR n'a pas de repli découpage.
        prefixe = ("Le découpage automatique a aussi échoué. "
                   if echec.tache == TACHE_TRANSCRIPTION_MISTRAL else "")
        return Bandeau(TON_AMBRE, "Mistral est saturé pour le moment",
                       prefixe + "Rien n’est perdu : l’audio est intact, réessayez dans "
                       "quelques minutes.")
    if cat is Categorie.PAIEMENT:
        return Bandeau(TON_ROUGE, "Votre compte Mistral demande un paiement",
                       "Le crédit est épuisé ou l’abonnement a expiré. Réessayer ne servira "
                       "à rien tant que ce n’est pas réglé sur la console Mistral.")
    if cat is Categorie.CLE:
        return Bandeau(TON_ROUGE, "La clé Mistral a été refusée",
                       "Elle a peut-être été révoquée ou mal copiée. Corrigez-la puis "
                       "relancez : l’audio est intact.")
    if cat is Categorie.AUCUN_AUDIO and importee:
        # Ni micro ni sortie audio n'y sont pour rien : le fichier est arrivé muet.
        return Bandeau(TON_GRIS, "Aucun son exploitable dans ce fichier",
                       "L’enregistrement importé est silencieux. Vérifiez le fichier "
                       "d’origine, puis importez-le à nouveau.")
    if cat is Categorie.AUCUN_AUDIO:
        return Bandeau(TON_GRIS, "Aucun son exploitable dans cette réunion",
                       "Les deux pistes sont silencieuses. Vérifiez le micro et la sortie "
                       "audio choisis avant la prochaine réunion.")
    return Bandeau(TON_ROUGE, _TITRES_GENERIQUES.get(echec.tache, "Le traitement a échoué"),
                   echec.erreur.message)


def boutons_echec(echec: EchecReunion, importee: bool = False) -> tuple[BoutonEchec, ...]:
    cat = echec.erreur.categorie
    if cat is Categorie.QUOTA:
        return (BoutonEchec("Réessayer", REESSAYER, "prim"),
                BoutonEchec("Copier le détail", COPIER_DETAIL))
    if cat is Categorie.PAIEMENT:
        return (BoutonEchec("Ouvrir la console Mistral ↗", OUVRIR_CONSOLE_MISTRAL, "prim"),
                BoutonEchec("Réessayer", REESSAYER))
    if cat is Categorie.CLE:
        return (BoutonEchec("Corriger la clé", CORRIGER_CLE, "prim"),)
    if cat is Categorie.AUCUN_AUDIO:
        supprimer = BoutonEchec("Supprimer la réunion", SUPPRIMER, "danger")
        if importee:
            return (supprimer,)
        return (BoutonEchec("Vérifier le micro", VERIFIER_MICRO), supprimer)
    return (BoutonEchec("Réessayer", REESSAYER, "prim"),
            BoutonEchec("Copier le détail", COPIER_DETAIL))


@dataclass(frozen=True)
class BarreActions:
    principale: ActionPrincipale | None = None
    en_cours: str | None = None          # indicateur orange à la place du bouton
    copier_transcription: bool = False
    locuteurs: BoutonLocuteurs | None = None
    locuteurs_en_cours: bool = False
    # Plus de menu ⋯ (test réel du 2026-11-28, écart à la maquette noté docs/54 §10) :
    # « Supprimer » est la corbeille de l'en-tête, toujours là ; « Retranscrire » et
    # « Renommer les locuteurs » sont des liens de l'onglet Transcription.
    retranscrire: EntreeMenu | None = None
    renommer_locuteurs: bool = False
    raccourci_supprimer: str = ""        # infobulle de la corbeille
    # Échec non résolu : bandeau au-dessus de la barre, et ses boutons EN TÊTE de la
    # barre, à la place de l'action principale (« Réessayer » devient le geste
    # principal) — sauf quand la réunion a déjà son CR : « Copier le CR » reste alors
    # principal et les boutons d'échec passent en contour, juste après.
    bandeau: Bandeau | None = None
    echec: tuple[BoutonEchec, ...] = ()
    # File de traitements : indicateur en contour et « Retirer de la file » à la place du
    # bouton ou, avant le clic, la place qu'aura la réunion.
    attente: str | None = None
    retirer: bool = False
    note: str = ""


@dataclass(frozen=True)
class AttenteFile:
    """La réunion attend son tour : son rang, et la cause de l'arrêt de la file quand
    c'est elle qui est en tête."""
    rang: int
    pause: Categorie | None = None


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
    # File de traitements (ticket #15). Un traitement qui tourne ailleurs ne grise plus
    # rien : il donne une place dans la file, annoncée avant le clic.
    job_ici: bool = False                       # un traitement tourne sur CETTE réunion
    prochain_rang: int | None = None            # place d'un ajout ; None = part tout de suite
    attente: AttenteFile | None = None
    a_transcription: bool = False               # transcription réelle (pas le marqueur)
    importee: bool = False                      # piste unique : locuteurs non identifiables
    raccourci_transcrire: str = "⌘T"
    raccourci_supprimer: str = "⌫"
    # Échec non résolu ; `etat` est alors l'état des FICHIERS (jamais `ECHEC`), pour que
    # le reste de la barre suive « l'état précédent » (tableau §4.3, ligne Échec).
    echec: EchecReunion | None = None


def _variantes_prompts(ctx: ContexteActions) -> tuple[Variante, ...]:
    """Choix **ponctuel** du prompt — seulement s'il y a une alternative (≥ 2)."""
    if len(ctx.prompts) < 2:
        return ()
    return tuple(
        Variante(titre or "Sans titre", GENERER_CR,
                 note="par défaut" if i == ctx.prompt_actif else "",
                 argument=None if i == ctx.prompt_actif else contenu)
        for i, (titre, contenu) in enumerate(ctx.prompts))


def _variantes_transcrire(ctx: ContexteActions, cle: str) -> tuple[Variante, ...]:
    if not ctx.mistral:
        return ()
    return (Variante("Transcrire", cle), Variante(TRANSCRIRE_PUIS_CR, GENERER_CR))


VARIANTES_COPIE_CR = (
    Variante("Mis en forme", COPIER_CR_RICHE, note="Pipedrive, webmail"),
    Variante("Texte brut", COPIER_CR_TEXTE),
    Variante("Markdown", COPIER_CR_MARKDOWN),
)


def _principale(ctx: ContexteActions) -> ActionPrincipale | None:
    if ctx.etat is HistoryState.AUDIO_SEUL:
        if not ctx.audio:
            return ActionPrincipale("Transcrire", TRANSCRIRE, actif=False,
                                    tooltip="Aucun audio à transcrire")
        if ctx.local and ctx.moteur_local:
            return ActionPrincipale("Transcrire", TRANSCRIRE, tooltip="Transcrire sur cet ordinateur",
                                    variantes=_variantes_transcrire(ctx, TRANSCRIRE))
        if ctx.mistral is None:
            return ActionPrincipale("Transcrire", TRANSCRIRE, actif=False,
                                    tooltip="Moteur de transcription indisponible")
        if ctx.mistral is False:
            return ActionPrincipale("Transcrire", ASSISTANT_MISTRAL,
                                    tooltip="Configurer la clé Mistral pour transcrire")
        return ActionPrincipale("Transcrire", TRANSCRIRE_MISTRAL, tooltip="Transcrire avec Mistral",
                                variantes=_variantes_transcrire(ctx, TRANSCRIRE_MISTRAL))
    if ctx.etat is HistoryState.TRANSCRIT:
        if ctx.mistral is None:
            return None
        if ctx.mistral is False:
            # Jamais un bouton grisé : sans clé, le geste mène à l'assistant (§4.3).
            return ActionPrincipale("Générer le CR", ASSISTANT_MISTRAL,
                                    tooltip="Configurer la clé Mistral pour générer le CR")
        return ActionPrincipale("Générer le CR", GENERER_CR, tooltip="Générer le CR (Mistral)",
                                variantes=_variantes_prompts(ctx))
    if ctx.etat is HistoryState.CR_DISPONIBLE:
        return ActionPrincipale("Copier le CR", COPIER_CR_RICHE,
                                tooltip="Copier le CR mis en forme",
                                variantes=VARIANTES_COPIE_CR)
    return None


def _retranscrire(ctx: ContexteActions) -> EntreeMenu | None:
    """Lien « Retranscrire » de l'onglet Transcription : réunion transcrite, interco
    Mistral présente (sans clé, il ouvre l'assistant)."""
    if ctx.etat not in (HistoryState.TRANSCRIT, HistoryState.CR_DISPONIBLE) or ctx.mistral is None:
        return None
    return EntreeMenu(
        "Retranscrire avec Mistral" if ctx.local else "Retranscrire",
        TRANSCRIRE_MISTRAL if ctx.mistral else ASSISTANT_MISTRAL,
        raccourci=ctx.raccourci_transcrire,
        actif=ctx.audio and not ctx.job_ici)


def _locuteurs(ctx: ContexteActions) -> tuple[BoutonLocuteurs | None, bool]:
    """Mode local seulement : Identifier → « Identification… » → Nommer (N) → rien.
    Jamais sur un import : la diarization attend les pistes séparées (#22)."""
    if ctx.importee or not ctx.local or ctx.etat not in (HistoryState.TRANSCRIT, HistoryState.CR_DISPONIBLE):
        return None, False
    if ctx.locuteurs is EtatLocuteurs.EN_COURS:
        return None, True
    if ctx.locuteurs is EtatLocuteurs.AUCUN:
        if not ctx.audio or ctx.job_ici or ctx.attente is not None:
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
    principale = None if en_cours else _principale(ctx)
    bandeau, echec = None, ()
    if ctx.echec is not None and not en_cours:
        bandeau, echec = (bandeau_echec(ctx.echec, ctx.importee),
                          boutons_echec(ctx.echec, ctx.importee))
        avec_cr = ctx.etat is HistoryState.CR_DISPONIBLE
        echec = tuple(
            BoutonEchec(b.libelle, b.cle,
                        b.style if not avec_cr or b.style == "danger" else "sec")
            for b in echec)
        if not avec_cr:
            principale = None
    attente, note = None, ""
    if ctx.attente is not None and not en_cours:
        # Copier un CR existant reste possible ; le reste attend son tour.
        if ctx.etat is not HistoryState.CR_DISPONIBLE:
            principale = None
        echec = ()
        if ctx.attente.pause is None:
            bandeau = None
            attente = f"En attente · {ordinal(ctx.attente.rang)} dans la file"
        else:
            bandeau = Bandeau(TON_AMBRE if PAUSES[ctx.attente.pause].ambre else TON_ROUGE,
                              *texte_pause_reunion(ctx.attente.pause))
    elif ctx.prochain_rang is not None and (
            (principale is not None and principale.actif
             and principale.cle in (TRANSCRIRE, TRANSCRIRE_MISTRAL, GENERER_CR))
            or any(b.cle == REESSAYER for b in echec)):
        note = note_avant_ajout(ctx.prochain_rang)
    return BarreActions(
        attente=attente,
        retirer=ctx.attente is not None and not en_cours,
        note=note,
        principale=principale,
        en_cours=en_cours,
        # Comme la maquette : la transcription reste copiable pendant que le CR se
        # rédige (elle existe), pas pendant qu'elle se fait.
        copier_transcription=(ctx.etat in (HistoryState.TRANSCRIT, HistoryState.CR_DISPONIBLE)
                              or (ctx.etat is HistoryState.CR_EN_COURS and ctx.a_transcription)),
        locuteurs=locuteurs,
        locuteurs_en_cours=locuteurs_en_cours,
        retranscrire=_retranscrire(ctx),
        raccourci_supprimer=ctx.raccourci_supprimer,
        renommer_locuteurs=(ctx.local and ctx.locuteurs is EtatLocuteurs.NOMMES
                            and ctx.etat in (HistoryState.TRANSCRIT, HistoryState.CR_DISPONIBLE)),
        bandeau=bandeau,
        echec=echec,
    )
