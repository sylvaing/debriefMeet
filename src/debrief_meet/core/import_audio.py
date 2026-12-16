"""Import d'un fichier audio comme réunion (#22) — formats acceptés et conversion.

Un fichier (ou la bande-son d'une vidéo) devient une piste unique `import.opus`, au
même format que les réunions enregistrées : 16 kHz mono 24 kbit/s.
"""
from __future__ import annotations

from pathlib import Path

#: **Seule** liste des extensions acceptées : le filtre du sélecteur de fichier, le
#: message « formats acceptés » et `tests/test_build.py` (qui convertit un échantillon
#: de chacune avec le ffmpeg réellement livré) la lisent tous. En ajouter une oblige à
#: revoir `IMPORT_DEMUXERS`/`IMPORT_DECODEURS` de `packaging/build_ffmpeg.sh` : le
#: ffmpeg embarqué macOS ne lit que ce qui y est listé (#23).
EXTENSIONS = ("m4a", "mp3", "wav", "ogg", "flac", "mp4", "mov", "webm",
              "aac", "opus", "3gp", "mkv")


def arguments_conversion(source: Path, sortie: Path) -> list[str]:
    """Arguments ffmpeg de la conversion : première piste son (`0:a:0`), vidéo ignorée.
    `-progress` écrit l'avancement sur stdout, puis la durée exacte à la fin."""
    return ["-v", "error", "-nostdin", "-progress", "pipe:1", "-y", "-i", str(source),
            "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "libopus", "-b:a", "24k", str(sortie)]
