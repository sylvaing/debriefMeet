"""Ce qu'une sélection multiple peut ajouter à la file de traitements (ticket #18).
Fonctions pures : les nombres des boutons sont ceux des réunions réellement ajoutées."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

NOTE_REFAIRE = "Les CR et transcriptions existants seront remplacés."


@dataclass(frozen=True)
class Candidat:
    md: Path
    titre: str
    duree_s: int | None = None
    audio: bool = False
    texte: bool = False
    cr: bool = False
    occupee: bool = False        # en cours de traitement ou déjà dans la file
    associee: bool = False       # à un événement BlueMind


@dataclass(frozen=True)
class Lot:
    cr: tuple[Candidat, ...] = ()
    transcription: tuple[Candidat, ...] = ()
    resume: str = ""
    note: str = ""


def _accord(n: int, un: str, plusieurs: str) -> str:
    return (un if n == 1 else plusieurs).format(n=n)


def composer(candidats: list[Candidat], *, refaire: bool, peut_rediger: bool,
             peut_transcrire: bool, agenda: bool) -> Lot:
    """`agenda` : BlueMind est connecté, une réunion non associée mérite d'être dite."""
    # De la plus ancienne à la plus récente, quel que soit l'ordre des clics : le nom du
    # dossier commence par la date.
    tries = sorted(candidats, key=lambda c: c.md.parent.name)
    libres = [c for c in tries if not c.occupee]
    traitables = [c for c in libres if c.texte or c.audio]
    cr = [c for c in traitables if refaire or not c.cr] if peut_rediger else []
    transcription = ([c for c in libres if c.audio and (refaire or not c.texte)]
                     if peut_transcrire else [])

    phrases = []
    a_transcrire = sum(not c.texte for c in cr)
    if a_transcrire:
        phrases.append(_accord(a_transcrire, "1 réunion sera transcrite avant son CR.",
                               "{n} réunions seront transcrites avant leur CR."))
    if peut_rediger and not refaire and (n := sum(c.cr for c in traitables)):
        phrases.append(_accord(n, "1 a déjà son CR, elle est ignorée.",
                               "{n} ont déjà leur CR, elles sont ignorées."))
    if n := len(tries) - len(libres):
        phrases.append(_accord(n, "1 est déjà dans la file, elle est ignorée.",
                               "{n} sont déjà dans la file, elles sont ignorées."))
    if n := len(libres) - len(traitables):
        phrases.append(_accord(n, "1 n'a plus d'audio, elle est ignorée.",
                               "{n} n'ont plus d'audio, elles sont ignorées."))

    notes = []
    if agenda and (n := sum(not c.associee for c in cr)):
        notes.append(_accord(
            n, "1 réunion n'est pas associée à un événement BlueMind : le CR ne connaîtra "
            "pas les participants.",
            "{n} réunions ne sont pas associées à un événement BlueMind : le CR ne connaîtra "
            "pas les participants.")
            + " Vous pouvez associer une réunion tant qu'elle attend.")
    if refaire and (any(c.cr for c in cr) or any(c.texte for c in transcription)):
        notes.append(NOTE_REFAIRE)
    return Lot(tuple(cr), tuple(transcription), " ".join(phrases), " ".join(notes))
