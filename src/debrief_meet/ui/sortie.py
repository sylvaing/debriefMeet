"""Garde unique de la sortie de l'application (docs/54 §4.9, ticket #17).

Tout chemin de l'interface qui QUITTE l'app (« Quitter » du tray, « Redémarrer
maintenant » des Préférences ou d'une mise à jour) passe par ici : quitter arrêterait
la réunion et abandonnerait la file sans prévenir. « Arrêter et quitter » passe par
l'arrêt NORMAL de la réunion (durée écrite, audio finalisé) avant de rendre la main.

Non couvert : ⌘Q de macOS, qui ne passe par aucun code de l'app (menu application
créé par Qt, `applicationShouldTerminate`) — cf. docs/54 §10, corrections après revue.
"""
from __future__ import annotations

from debrief_meet.core.file_traitements import Etape
from debrief_meet.ui import dialogues

_CONSERVES = "L’audio et les textes existants sont conservés."
_EN_COURS = {
    Etape.TRANSCRIPTION_LOCALE: "La transcription",
    Etape.TRANSCRIPTION_MISTRAL: "La transcription",
    Etape.LOCUTEURS: "L’identification des locuteurs",
    Etape.CR: "Le CR",
}


def _pluriel(n: int, un: str, plusieurs: str) -> str:
    return un if n == 1 else plusieurs.format(n=n)


def _question_file(file, titre_de) -> tuple[int, str]:
    """Nombre de traitements abandonnés par la sortie, et ce qu'ils sont."""
    attente, courant = file.en_attente(), file.en_cours()
    n = len(attente)
    attend = _pluriel(n, "1 réunion attend", "{n} réunions attendent")
    if courant is not None:
        etat = f"{_EN_COURS[courant.etape]} de « {titre_de(courant)} » est en cours"
        if n:
            etat += f" et {attend}"
    elif file.pause() is not None:
        etat = f"La file est en pause et {attend}"
    else:
        etat = attend
    return n + (courant is not None), etat


def confirmer_sortie(machine, fenetre, file=None, titre_de=None) -> bool:
    """Rend True si l'app peut quitter. Rien en cours : oui, sans question. Sinon UNE
    question, qui cite l'enregistrement et la file ; la sortie abandonne la file.

    `fenetre` porte l'overlay du dialogue (docs/50) : elle est montrée d'abord, y
    compris quand on quitte depuis le tray."""
    n, etat = _question_file(file, titre_de) if file is not None else (0, "")
    if not machine.est_actif and not n:
        return True
    fenetre.show()
    fenetre.raise_()
    fenetre.activateWindow()
    if machine.est_actif:
        abandon = (" et abandonne " + _pluriel(n, "1 traitement", "{n} traitements")) if n else ""
        textes = dict(
            titre="Une réunion est en cours d’enregistrement",
            description=f"Quitter debriefMeet arrête l’enregistrement{abandon}. L’audio déjà "
            "capté est conservé.",
            label_action="Arrêter et quitter", icone="record-fill")
    else:
        textes = dict(
            titre=_pluriel(n, "1 traitement n’est pas terminé",
                           "{n} traitements ne sont pas terminés"),
            description=f"{etat}. Si vous quittez, la file est abandonnée. {_CONSERVES}",
            label_action="Quitter quand même", icone="arrows-clockwise")
    if not dialogues.confirmer(fenetre, label_annuler="Continuer",
                               intention=dialogues.Intention.DESTRUCTIF, **textes):
        return False
    if machine.est_actif:          # l'enregistrement a pu finir pendant la question
        machine.toggle_reunion()
    return True
