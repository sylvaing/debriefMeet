#!/bin/bash
# Régénère les échantillons de ce dossier — 100 % synthétiques : un sinus de 2 s
# (440 Hz), et pour l'AMR (qu'aucun encodeur courant ne sait produire) des trames
# remplies de bits pseudo-aléatoires. JAMAIS d'enregistrement réel ici (dépôt public).
# Prérequis : un ffmpeg complet (Homebrew), pas celui du dépôt qui n'encode que l'Opus.
set -euo pipefail
cd "$(dirname "$0")"
S=(-f lavfi -i "sine=frequency=440:duration=2:sample_rate=44100")
V=(-f lavfi -i "testsrc=size=64x64:rate=5:duration=2")
F=(ffmpeg -y -v error)
BITEXACT=(-map_metadata -1 -fflags +bitexact)
DATE=(-metadata creation_time=2026-11-19T13:30:00Z)

"${F[@]}" "${S[@]}" "${BITEXACT[@]}" "${DATE[@]}" -c:a aac -b:a 32k sinus.m4a
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -ar 16000 -c:a alac sinus_alac.m4a
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -c:a aac -b:a 32k sinus.aac
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -c:a libmp3lame -b:a 32k sinus.mp3
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -ar 16000 -c:a flac sinus.flac
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -ac 2 -strict -2 -c:a vorbis sinus.ogg
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -c:a libopus -b:a 24k sinus.opus
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -ar 8000 -c:a pcm_s16le sinus.wav
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -ar 8000 -c:a pcm_s24le sinus_s24.wav
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -ar 8000 -c:a pcm_s32le sinus_s32.wav
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -ar 8000 -c:a pcm_u8 sinus_u8.wav
"${F[@]}" "${S[@]}" "${BITEXACT[@]}" -c:a libopus -b:a 24k sinus.webm
# Vidéos : la piste vidéo passe en premier, l'import doit l'ignorer.
"${F[@]}" "${V[@]}" "${S[@]}" "${BITEXACT[@]}" "${DATE[@]}" -c:v libx264 -c:a aac -b:a 32k sinus.mp4
"${F[@]}" "${V[@]}" "${S[@]}" "${BITEXACT[@]}" -c:v libx264 -c:a aac -b:a 32k sinus.mov
"${F[@]}" "${V[@]}" "${S[@]}" "${BITEXACT[@]}" -c:v libx264 -c:a aac -b:a 32k sinus.mkv
"${F[@]}" "${V[@]}" "${BITEXACT[@]}" -c:v libx264 sans_son.mp4

# AMR : trames de 20 ms au débit maximal (en-tête de trame + charge aléatoire).
TMPD="$(mktemp -d)"; trap 'rm -rf "$TMPD"' EXIT
python3 - "$TMPD" <<'PY'
import pathlib, random, sys
rnd = random.Random(0)
d = pathlib.Path(sys.argv[1])
for nom, magie, entete, charge in (("nb", b"#!AMR\n", 0x3C, 31), ("wb", b"#!AMR-WB\n", 0x44, 60)):
    (d / f"{nom}.amr").write_bytes(magie + b"".join(
        bytes([entete]) + rnd.randbytes(charge) for _ in range(100)))
PY
"${F[@]}" -i "$TMPD/nb.amr" "${BITEXACT[@]}" -c copy sinus_amrnb.3gp
"${F[@]}" -i "$TMPD/wb.amr" "${BITEXACT[@]}" -c copy sinus_amrwb.3gp
