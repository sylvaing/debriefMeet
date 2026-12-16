"""Import d'un fichier audio comme réunion (#22) : un fichier entre, un dossier de
réunion sort. Sans Qt — la feuille d'import appelle ces fonctions depuis un worker.

Un fichier (ou la bande-son d'une vidéo) devient une piste unique `import.opus`, au
même format que les réunions enregistrées : 16 kHz mono 24 kbit/s. La conversion est
systématique, et l'original n'est jamais modifié.

Le **nom du fichier** n'est écrit dans aucune ligne de journal d'ici : il peut contenir
un nom de client.
"""
from __future__ import annotations

import errno
import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from debrief_meet.core.ffmpeg import (
    Annulation,
    ErreurFfmpeg,
    OperationAnnulee,
    executer_suivi,
    lire_entete,
    masquer,
    resumer_stderr,
)
from debrief_meet.core.fichiers import (
    EcrivainReunion,
    ErreurFfmpegIntrouvable,
    chemin_audio_import,
    chemin_ffmpeg,
    chemin_reunion,
    formater_duree,
    horodatage_libre,
    identite_reunion,
)

logger = logging.getLogger(__name__)

#: **Seule** liste des extensions acceptées : le filtre du sélecteur de fichier, le
#: message « formats acceptés » et `tests/test_build.py` (qui convertit un échantillon
#: de chacune avec le ffmpeg réellement livré) la lisent tous. En ajouter une oblige à
#: revoir `IMPORT_DEMUXERS`/`IMPORT_DECODEURS` de `packaging/build_ffmpeg.sh` : le
#: ffmpeg embarqué macOS ne lit que ce qui y est listé (#23).
EXTENSIONS = ("m4a", "mp3", "wav", "ogg", "flac", "mp4", "mov", "webm",
              "aac", "opus", "3gp", "mkv")

FORMATS_LISIBLES = ", ".join(ext.upper() for ext in EXTENSIONS)

# Les appareils sans horloge datent du 1904-01-01 ou du 1970-01-01.
_ANNEE_PLAUSIBLE = 2000

_MOTIF_DUREE = re.compile(r"^\s*Duration: (\d+):(\d{2}):(\d{2}(?:\.\d+)?)", re.MULTILINE)
_MOTIF_FLUX_AUDIO = re.compile(r"^\s*Stream #\d+:\d+[^\s]*: Audio: ", re.MULTILINE)
_MOTIF_CREATION = re.compile(r"^\s*creation_time\s*: (\S+)\s*$", re.MULTILINE)


class ErreurImport(RuntimeError):
    """Le fichier ne peut pas devenir une réunion. Le message est destiné à l'utilisateur."""


class ErreurFichierIllisible(ErreurImport):
    def __init__(self) -> None:
        super().__init__(f"Ce fichier n’est pas lisible. Formats acceptés : {FORMATS_LISIBLES}.")


class ErreurSansAudio(ErreurImport):
    def __init__(self) -> None:
        super().__init__("Ce fichier ne contient pas de piste audio.")


@dataclass(frozen=True)
class AnalyseFichier:
    """Ce que le fichier dit de lui-même. `debut` n'est qu'une proposition : un transfert
    par messagerie réécrit la date, certains appareils datent la FIN de l'enregistrement."""
    debut: datetime
    duree_s: float | None


def titre_propose(source: Path) -> str:
    """Nom du fichier sans extension, `_` remplacés par des espaces."""
    return " ".join(source.stem.replace("_", " ").split())


def _ffmpeg() -> str:
    exe = chemin_ffmpeg()
    if exe is None:
        raise ErreurFfmpegIntrouvable()
    return exe


def _secrets(source: Path) -> tuple[str, ...]:
    return str(source), source.name


def _extension(source: Path) -> str:
    """Extension pour le journal — seulement si on la connaît : « .client-x » n'en est
    pas une."""
    ext = source.suffix.lower().lstrip(".")
    return ext if ext in EXTENSIONS else "autre"


def _date_proposee(entete: str, source: Path) -> datetime:
    """`creation_time` des métadonnées (UTC → heure locale), sinon date de modification."""
    maintenant = datetime.now()
    m = _MOTIF_CREATION.search(entete)
    if m:
        try:
            brute = datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
            locale = brute.astimezone().replace(tzinfo=None, microsecond=0)
            if locale.year >= _ANNEE_PLAUSIBLE and locale <= maintenant:
                return locale
        except (ValueError, OverflowError, OSError):
            pass
    modifie = datetime.fromtimestamp(source.stat().st_mtime).replace(microsecond=0)
    return min(modifie, maintenant)


def analyser(source: Path, annulation: Annulation | None = None) -> AnalyseFichier:
    """Durée et date proposée, sans rien convertir.

    Lève `ErreurFichierIllisible`, `ErreurSansAudio`, `OSError` (fichier disparu, accès
    refusé) ou `OperationAnnulee`."""
    source = Path(source).absolute()
    exe = _ffmpeg()
    if source.is_dir():
        raise ErreurFichierIllisible()
    with source.open("rb"):      # l'OS dit mieux que ffmpeg pourquoi il refuse l'accès
        pass
    entete = lire_entete(exe, str(source), annulation=annulation or Annulation())
    if not re.search(r"^Input #0", entete, re.MULTILINE):
        logger.warning("Import audio : fichier non reconnu (%s) — %s", _extension(source),
                       resumer_stderr(masquer(entete, _secrets(source))))
        raise ErreurFichierIllisible()
    if not _MOTIF_FLUX_AUDIO.search(entete):
        logger.warning("Import audio : aucune piste audio (%s)", _extension(source))
        raise ErreurSansAudio()
    m = _MOTIF_DUREE.search(entete)
    duree = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None
    return AnalyseFichier(debut=_date_proposee(entete, source), duree_s=duree or None)


def arguments_conversion(source: Path, sortie: Path) -> list[str]:
    """Arguments ffmpeg de la conversion : première piste son (`0:a:0`), vidéo ignorée.
    `-progress` écrit l'avancement sur stdout, puis la durée exacte à la fin."""
    return ["-v", "error", "-nostdin", "-progress", "pipe:1", "-y", "-i", str(source),
            "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "libopus", "-b:a", "24k", str(sortie)]


def convertir(source: Path, sortie: Path, *, annulation: Annulation,
              sur_avancement: Callable[[float], None] | None = None) -> float:
    """Convertit `source` en Opus 16 kHz mono et rend la durée obtenue (secondes).
    `sur_avancement` reçoit les secondes déjà converties."""
    duree = 0.0

    def _ligne(ligne: str) -> None:
        nonlocal duree
        cle, _, valeur = ligne.partition("=")
        if cle != "out_time_us" or not valeur.isdigit():    # « N/A » avant la 1ʳᵉ trame
            return
        duree = int(valeur) / 1_000_000
        if sur_avancement is not None:
            sur_avancement(duree)

    try:
        executer_suivi(_ffmpeg(), *arguments_conversion(source, sortie),
                       annulation=annulation, sur_ligne=_ligne, secrets=_secrets(source))
    except ErreurFfmpeg as exc:
        logger.warning("Import audio : conversion impossible (%s) — %s",
                       _extension(source), exc)
        if "No space left on device" in str(exc):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC)) from exc
        raise ErreurFichierIllisible() from exc
    if duree <= 0:
        logger.warning("Import audio : conversion sans aucun son décodé (%s)",
                       _extension(source))
        raise ErreurFichierIllisible()
    return duree


def importer(source: Path, dossier: Path, debut: datetime, titre: str = "", *,
             annulation: Annulation | None = None,
             sur_avancement: Callable[[float], None] | None = None) -> Path:
    """Crée la réunion dans `dossier` et rend le chemin de son `transcription.md`.

    `transcription.md` est écrit **en dernier** : c'est sa présence qui fait apparaître
    la réunion dans la liste. Échec ou annulation avant ⇒ rien ne reste."""
    source, dossier = Path(source).absolute(), Path(dossier)
    annulation = annulation or Annulation()
    depart = time.monotonic()
    taille = source.stat().st_size      # avant : la source peut disparaître ensuite
    with tempfile.TemporaryDirectory(prefix="debriefmeet_import_") as tmp:
        converti = Path(tmp) / "import.opus"
        duree = convertir(source, converti, annulation=annulation,
                          sur_avancement=sur_avancement)
        temps_conversion = time.monotonic() - depart

        md: Path | None = None
        try:
            debut = horodatage_libre(dossier, debut)
            dossier.mkdir(parents=True, exist_ok=True)
            cible = chemin_reunion(dossier, debut, titre)
            cible.parent.mkdir()
            md = cible                # à partir d'ici, le dossier est à nous
            shutil.move(converti, chemin_audio_import(md).with_suffix(".opus"))
            if not annulation.clore():
                raise OperationAnnulee
            EcrivainReunion(md, debut).creer_placeholder_import(titre, round(duree))
        except BaseException as exc:
            if md is not None:
                shutil.rmtree(md.parent, ignore_errors=True)
            if isinstance(exc, OSError):
                logger.warning("Import audio : écriture de la réunion impossible — %s",
                               exc.strerror)
            raise
    logger.info("Import audio réussi : %s, %.1f Mo, %s (%.0f s) converties en %.1f s — réunion %s",
                _extension(source), taille / 1e6, formater_duree(round(duree)),
                duree, temps_conversion, identite_reunion(md))
    return md
