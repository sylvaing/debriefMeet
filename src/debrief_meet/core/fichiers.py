from __future__ import annotations

import difflib
import logging
import re
import threading
import wave
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

logger = logging.getLogger(__name__)


def lister_reunions(dossier: Path) -> list[Path]:
    """`transcription.md` de chaque sous-dossier de réunion (docs/43), triés du plus
    récent au plus ancien (tri lexical sur le nom de dossier = chronologique, le
    format horodaté étant zéro-paddé ISO)."""
    if not dossier.exists():
        return []
    out = [sous / "transcription.md" for sous in dossier.iterdir()
           if sous.is_dir() and (sous / "transcription.md").exists()]
    return sorted(out, key=lambda p: p.parent.name, reverse=True)


def chemin_cr_mistral(md: Path) -> Path:
    """Chemin du CR Mistral (`CR.md`, docs/42) associé à une transcription."""
    return md.with_name("CR.md")


def chemin_locuteurs(md: Path) -> Path:
    """Chemin du débrief locuteurs (`locuteurs.md`) associé à une transcription."""
    return md.with_name("locuteurs.md")


# Marqueur d'une réunion enregistrée en « audio seul » dont la transcription
# n'a pas encore été générée (mode transcription différée). Cf. docs/10.
MARQUEUR_EN_ATTENTE = "⏳ Enregistrement audio seul — transcription non générée."


def transcription_en_attente(md: Path) -> bool:
    """Vrai si le `.md` est un placeholder « audio seul » non encore transcrit."""
    try:
        return MARQUEUR_EN_ATTENTE in md.read_text(encoding="utf-8")
    except OSError:
        return False


def chemins_audio_reunion(md: Path) -> tuple[Path, Path]:
    """Chemins **sans extension** des 2 pistes retenues (Moi + Système), dans le même
    dossier que `transcription.md` (docs/43 — noms génériques fixes).

    L'extension (.opus ou .wav) est choisie par `EnregistreurAudioReunion` selon la
    présence de ffmpeg."""
    return md.with_name("moi"), md.with_name("systeme")


# Réunion importée d'un fichier (#24). La piste seule ne suffit pas à la reconnaître :
# « Supprimer l'audio » l'efface, et le CR doit encore savoir que personne n'est
# identifié. D'où ce commentaire, que tout réécrivain de `transcription.md` conserve.
MARQUEUR_IMPORT = "<!-- source: import -->"
_MOTIF_IMPORT = re.compile(rf"^{re.escape(MARQUEUR_IMPORT)}\s*$", re.MULTILINE)


def chemin_audio_import(md: Path) -> Path:
    """Chemin **sans extension** de la piste unique d'une réunion importée. Ni « moi » ni
    « systeme » : tous les participants y sont mélangés, la ranger dans `moi` attribuerait
    tous les propos à l'utilisateur."""
    return md.with_name("import")


def est_importee(md: Path) -> bool:
    """La réunion vient-elle d'un fichier importé ? Reste vrai une fois l'audio supprimé."""
    base = chemin_audio_import(md)
    if any(base.with_suffix(ext).exists() for ext in (".opus", ".wav")):
        return True
    try:
        return _MOTIF_IMPORT.search(md.read_text(encoding="utf-8")) is not None
    except OSError:
        return False


def marquer_importee(md: Path) -> None:
    """Pose le marqueur d'import sous le H1 (sans effet s'il y est déjà)."""
    try:
        texte = md.read_text(encoding="utf-8")
    except OSError:
        return
    if not _MOTIF_IMPORT.search(texte):
        md.write_text(_inserer_sous_h1(texte, MARQUEUR_IMPORT), encoding="utf-8")


def pistes_audio_existantes(md: Path) -> list[Path]:
    """Fichiers audio retenus (`.opus`/`.wav`) présents à côté du `.md` (Moi + Système,
    ou la piste unique d'une réunion importée)."""
    out: list[Path] = []
    for base in (*chemins_audio_reunion(md), chemin_audio_import(md)):
        for ext in (".opus", ".wav"):
            p = base.with_suffix(ext)
            if p.exists():
                out.append(p)
    return out


# ── Métadonnées d'une réunion (titre éditable + durée) ─────────────────────────
#
# Le **dossier** de la réunion (AAAA-MM-JJ_HH-MM-SS[_slug-titre], docs/43) est
# l'identité stable : il porte la date/heure (et le titre, en miroir) et contient
# tous les fichiers génériques (transcription.md, moi/systeme, locuteurs.md, CR.md,
# bluemind.json). Le **titre** vit dans le H1 de `transcription.md` (source de
# vérité ; le nom du dossier n'est qu'un miroir maintenu par `renommer_dossier_reunion`
# à chaque changement) ; la **durée** dans un commentaire HTML invisible à la
# lecture. Cf. docs/14, docs/43.

_MOTIF_HORODATAGE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})")
_MOTIF_DATE_HEURE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
_MOTIF_DUREE = re.compile(r"<!-- duree_s: (\d+) -->")
_MOTIF_TRANCHE = re.compile(r"^## \d{2}:\d{2} \((\d{2}):(\d{2})\)", re.MULTILINE)
_PREFIXE_DEFAUT = "Réunion — "

# Caractères interdits par les systèmes de fichiers (Windows/macOS) + caractères de
# contrôle — retirés du slug. Accents CONSERVÉS (§3, docs/43) : le but est un nom de
# dossier lisible, pas un slug ASCII pur.
_CARACTERES_INTERDITS_SLUG = re.compile(r'[/\\:*?"<>|\x00-\x1f]')
# Espaces + tirets (ASCII et unicode : en/em dash…) consécutifs → un seul séparateur.
_SEPARATEURS_SLUG = re.compile(r"[\s\-‐-―]+")


def slugifier_titre(titre: str, longueur_max: int = 60) -> str:
    """Convertit un titre en segment de nom de dossier (docs/43 §3).

    - espaces (et tirets, y compris unicode) → un seul tiret ;
    - caractères interdits par les systèmes de fichiers retirés : / \\ : * ? " < > |
      + caractères de contrôle et sauts de ligne ;
    - accents CONSERVÉS (é, à, ç… : macOS/Windows gèrent l'UTF-8) ;
    - tirets/points/espaces en tête et fin supprimés ;
    - tronqué à `longueur_max` caractères.

    Retourne "" si le titre est vide ou ne contient aucun caractère utile après
    nettoyage (dans ce cas le dossier reste horodaté seul)."""
    if not titre:
        return ""
    nettoye = _CARACTERES_INTERDITS_SLUG.sub("", titre)
    nettoye = _SEPARATEURS_SLUG.sub("-", nettoye)
    nettoye = nettoye.strip("-. \t")
    if not nettoye:
        return ""
    if len(nettoye) > longueur_max:
        nettoye = nettoye[:longueur_max].rstrip("-. ")
    return nettoye


def nom_dossier_reunion(debut: datetime, titre: str | None = None) -> str:
    """Nom du dossier d'une réunion : horodatage à la seconde + slug du titre si
    présent (docs/43 §2.1)."""
    base = debut.strftime("%Y-%m-%d_%H-%M-%S")
    slug = slugifier_titre(titre or "")
    return f"{base}_{slug}" if slug else base


def date_heure_reunion(md: Path) -> datetime | None:
    """Date+heure de début déduites du **nom du dossier parent**
    (`AAAA-MM-JJ_HH-MM-SS[_slug]`) ; None si le nom ne suit pas ce schéma (ex. un
    fichier `.md` à plat, sans dossier de réunion dédié).

    Le motif n'est pas ancré en fin : un éventuel compteur de collision (`-2`, `-3`…
    ajouté en toute fin de nom, §2.2) est simplement ignoré."""
    tokens = md.parent.name.split("_")
    if len(tokens) < 2:
        return None
    m = _MOTIF_HORODATAGE.match(f"{tokens[0]}_{tokens[1]}")
    if not m:
        return None
    a, mo, j, h, mi, ss = m.groups()
    try:
        return datetime(int(a), int(mo), int(j), int(h), int(mi), int(ss))
    except ValueError:
        return None


def _prefixe_horodatage(nom_dossier: str) -> str:
    """Bloc horodaté du nom, slug exclu — conserve un éventuel compteur de collision
    pour ne pas fusionner deux réunions distinctes lors d'un renommage.
    `'2026-07-27_20-12-45_Ancien-titre'` -> `'2026-07-27_20-12-45'`."""
    tokens = nom_dossier.split("_")
    return "_".join(tokens[:2]) if len(tokens) >= 2 else nom_dossier


def identite_reunion(md: Path) -> str:
    """Identité **stable** d'une réunion : le préfixe horodaté de son dossier, que le
    renommage (titre, association BlueMind) ne touche jamais — docs/43 §6.4. Sert de
    clé à ce que l'interface mémorise par réunion le temps d'une session (l'échec d'un
    traitement, docs/54 §4.8), pour que cela survive à un renommage."""
    return _prefixe_horodatage(Path(md).parent.name)


def resoudre_chemin_reunion(md: Path) -> Path:
    """Ré-résout un chemin de réunion dont le **dossier a pu être renommé** entre-temps.

    Les jobs de fond (CR Mistral, transcription différée, diarization) durent des
    minutes et travaillent sur le chemin capturé à leur lancement. Pendant ce temps
    l'utilisateur peut associer la réunion à un événement BlueMind ou éditer son titre :
    les deux **renomment le dossier** (docs/43 §6, `renommer_dossier_reunion`), et le
    job écrit alors dans un dossier disparu — `FileNotFoundError`, 5 échecs constatés
    sur le poste de Sylvain entre le 2026-07-29 et le 2026-08-26 (CR perdu, à relancer
    à la main). Aucune garde d'UI ne suffirait : le renommage est légitime et souhaitable
    à ce moment précis (c'est même le geste que le flux pré-CR encourage).

    L'identité stable d'une réunion est son **horodatage** — le renommage ne touche que
    le slug du titre. On retrouve donc le dossier par son préfixe horodaté.

    Retourne `md` inchangé si son dossier existe toujours (cas courant : un seul stat),
    si aucun dossier ne correspond (réunion supprimée — l'appelant échoue comme avant),
    ou si **plusieurs** correspondent : le compteur de collision (`-2`, posé après le
    slug) ne survit pas au préfixe, et écrire dans la mauvaise réunion serait pire que
    l'échec qu'on répare."""
    md = Path(md)
    dossier = md.parent
    if dossier.is_dir():
        return md
    prefixe = _prefixe_horodatage(dossier.name)
    parent = dossier.parent
    if not _MOTIF_HORODATAGE.match(prefixe) or not parent.is_dir():
        return md
    candidats = [d for d in parent.iterdir()
                 if d.is_dir() and _prefixe_horodatage(d.name) == prefixe]
    if len(candidats) != 1:
        return md
    return candidats[0] / md.name


def renommer_dossier_reunion(md: Path, titre: str | None) -> Path:
    """Renomme le dossier pour refléter `titre` (ou horodatage seul si vide/None) et
    retourne le nouveau chemin de `transcription.md`. No-op (retourne `md`) si le nom
    ne change pas.

    ⚠️ Ne jamais appeler pendant un enregistrement actif (handles audio ouverts →
    échec du rename de dossier sous Windows, WinError 32). Cf. docs/43 §6.3 — le seul
    déclencheur en cours d'enregistrement (pré-association F3) crée le dossier déjà
    titré, donc cet appel y est toujours un no-op."""
    dossier = md.parent
    prefixe = _prefixe_horodatage(dossier.name)
    slug = slugifier_titre(titre or "")
    nouveau_nom = f"{prefixe}_{slug}" if slug else prefixe
    if nouveau_nom == dossier.name:
        return md
    cible = dossier.with_name(nouveau_nom)
    i = 2
    while cible.exists():
        cible = dossier.with_name(f"{nouveau_nom}-{i}")
        i += 1
    dossier.rename(cible)
    return cible / md.name


def _h1(texte: str) -> tuple[int, str] | None:
    """(index de ligne, contenu sans « # ») du premier titre H1, ou None."""
    for i, ligne in enumerate(texte.splitlines()):
        if ligne.startswith("# "):
            return i, ligne[2:].strip()
    return None


def titre_reunion(md: Path) -> str | None:
    """Titre **custom** de la réunion (H1 du .md), ou None si c'est le titre par défaut
    « Réunion — <date> » (= aucun titre saisi par l'utilisateur)."""
    try:
        texte = md.read_text(encoding="utf-8")
    except OSError:
        return None
    h1 = _h1(texte)
    if h1 is None:
        return None
    contenu = h1[1]
    if contenu.startswith(_PREFIXE_DEFAUT):
        reste = contenu[len(_PREFIXE_DEFAUT):]
        if _MOTIF_DATE_HEURE.match(reste):
            return None
    return contenu or None


def definir_titre(md: Path, titre: str) -> None:
    """Réécrit le H1 du .md avec `titre`. Un titre vide **restaure** le titre par défaut
    « Réunion — <date> ». N'altère pas le reste du fichier (transcription, durée…)."""
    try:
        texte = md.read_text(encoding="utf-8")
    except OSError:
        return
    titre = titre.strip()
    if not titre:
        dh = date_heure_reunion(md)
        titre = _PREFIXE_DEFAUT + (dh.strftime("%Y-%m-%d %H:%M") if dh else md.parent.name)
    lignes = texte.splitlines(keepends=True)
    for i, ligne in enumerate(lignes):
        if ligne.startswith("# "):
            fin = "\n" if ligne.endswith("\n") else ""
            lignes[i] = f"# {titre}{fin}"
            md.write_text("".join(lignes), encoding="utf-8")
            return
    md.write_text(f"# {titre}\n\n{texte}", encoding="utf-8")


def _inserer_sous_h1(texte: str, commentaire: str) -> str:
    """`texte` avec `commentaire` sur sa propre ligne juste après le H1 (en tête sans H1)."""
    lignes = texte.splitlines(keepends=True)
    for i, ligne in enumerate(lignes):
        if ligne.startswith("# "):
            if not ligne.endswith("\n"):
                lignes[i] = ligne + "\n"
            lignes.insert(i + 1, commentaire + "\n")
            return "".join(lignes)
    return f"{commentaire}\n{texte}"


def definir_duree(md: Path, secondes: int) -> None:
    """Écrit (ou met à jour) la durée en secondes dans un commentaire HTML, juste après
    le H1. Invisible au rendu Markdown ; lu ensuite par `duree_reunion`."""
    try:
        texte = md.read_text(encoding="utf-8")
    except OSError:
        return
    marqueur = f"<!-- duree_s: {max(0, int(secondes))} -->"
    if _MOTIF_DUREE.search(texte):
        md.write_text(_MOTIF_DUREE.sub(marqueur, texte, count=1), encoding="utf-8")
        return
    md.write_text(_inserer_sous_h1(texte, marqueur), encoding="utf-8")


def duree_reunion(md: Path) -> int | None:
    """Durée d'une réunion en secondes. Priorité : commentaire stocké → longueur de
    l'audio retenu (WAV) → offset de la dernière tranche transcrite → None."""
    try:
        texte = md.read_text(encoding="utf-8")
    except OSError:
        return None
    m = _MOTIF_DUREE.search(texte)
    if m:
        return int(m.group(1))
    audio = _duree_audio_wav(md)
    if audio is not None:
        return audio
    tranches = _MOTIF_TRANCHE.findall(texte)
    if tranches:
        mm, ss = tranches[-1]
        return int(mm) * 60 + int(ss)
    return None


def _duree_audio_wav(md: Path) -> int | None:
    """Durée (s) de la plus longue piste WAV retenue ; None si aucune (les .opus
    sont ignorés ici : repli léger sans sous-processus, pour les réunions héritées)."""
    durees: list[float] = []
    for p in pistes_audio_existantes(md):
        if p.suffix != ".wav":
            continue
        try:
            with wave.open(str(p), "rb") as w:
                if w.getframerate():
                    durees.append(w.getnframes() / w.getframerate())
        except (OSError, wave.Error):
            continue
    return int(max(durees)) if durees else None


def formater_duree(secondes: int | None) -> str:
    """Durée lisible : « 32 min » sous l'heure, « 1 h 05 » au-delà, « — » si inconnue."""
    if secondes is None:
        return "—"
    minutes = int(secondes) // 60
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d}"


_SR_AUDIO = 16_000


class ErreurFfmpegIntrouvable(RuntimeError):
    """ffmpeg requis (embarqué ou système) mais introuvable."""

    def __init__(self) -> None:
        super().__init__("ffmpeg requis pour relire l'audio Opus.")


def chemin_ffmpeg() -> str | None:
    """Chemin de l'exécutable ffmpeg à utiliser, ou None si introuvable.

    En app figée (bundle), le binaire LGPL embarqué est résolu via
    `ressources.chemin_ressource` — une app lancée depuis le Finder (macOS) ou en
    `console=False` (Windows) hérite d'un PATH minimal, donc `shutil.which`
    échouerait même si ffmpeg est installé sur la machine. Emplacement embarqué
    selon l'OS : `vendor/ffmpeg` (macOS, docs/16 §5.5) ou `ffmpeg/ffmpeg.exe`
    (Windows, docs/41).

    **Linux : rien n'est embarqué** (docs/49 L3) — le `.deb` déclare `Depends: ffmpeg`,
    donc le binaire est garanti présent dans `/usr/bin`, et une app lancée depuis le
    menu GNOME hérite d'un PATH standard : le piège « PATH minimal » de macOS/Windows
    ne s'applique pas. Même chemin de résolution qu'en dev.

    En dev (tous OS), repli sur le PATH courant."""
    import shutil
    import sys

    from debrief_meet.core.ressources import chemin_ressource, est_figee

    if est_figee() and not sys.platform.startswith("linux"):
        if sys.platform == "win32":
            embarque = chemin_ressource("ffmpeg", "ffmpeg.exe")
        else:
            embarque = chemin_ressource("vendor", "ffmpeg")
        return str(embarque) if embarque.exists() else None
    return shutil.which("ffmpeg")


def _ffmpeg_present() -> bool:
    return chemin_ffmpeg() is not None


def prechauffer_ffmpeg() -> threading.Thread | None:
    """Exécute `ffmpeg -version` en arrière-plan, une fois, au lancement de l'app.

    Le premier spawn de ffmpeg après le lancement paie le scan antivirus du binaire
    embarqué (mesuré 4 à 7 s sur poste Windows, au moment de la création des écrivains
    Opus — soit en plein démarrage d'enregistrement, thread UI bloqué). Le payer ici,
    hors du chemin critique, rend le premier enregistrement aussi rapide que les
    suivants. Sans effet si ffmpeg est introuvable (le repli WAV ne passe pas par
    ffmpeg). Renvoie le thread de préchauffage (None si rien à faire) — les appelants
    l'ignorent, les tests peuvent le joindre."""
    exe = chemin_ffmpeg()
    if exe is None:
        logger.debug("Préchauffage ffmpeg : binaire introuvable — ignoré")
        return None

    def _chauffer() -> None:
        import subprocess
        try:
            subprocess.run(
                [exe, "-version"], timeout=60,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            logger.debug("Préchauffage ffmpeg terminé (%s)", exe)
        except Exception:
            logger.debug("Préchauffage ffmpeg échoué (sans gravité)", exc_info=True)

    thread = threading.Thread(target=_chauffer, name="prechauffe-ffmpeg", daemon=True)
    thread.start()
    return thread


class _PisteWriter:
    """Une piste : encode Opus en streaming via ffmpeg, ou WAV (repli sans ffmpeg)."""

    def __init__(self, base: Path, mode: str, debit_kbps: int) -> None:
        base.parent.mkdir(parents=True, exist_ok=True)
        self._mode = mode
        if mode == "opus":
            self.chemin = base.with_name(base.name + ".opus")
            import subprocess
            exe = chemin_ffmpeg()
            if exe is None:
                raise ErreurFfmpegIntrouvable()
            self._proc = subprocess.Popen(
                [exe, "-y", "-loglevel", "error",
                 "-f", "f32le", "-ar", str(_SR_AUDIO), "-ac", "1", "-i", "pipe:0",
                 "-c:a", "libopus", "-b:a", f"{debit_kbps}k", str(self.chemin)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._wav = None
        else:
            self.chemin = base.with_name(base.name + ".wav")
            self._proc = None
            self._wav = wave.open(str(self.chemin), "wb")
            self._wav.setnchannels(1)
            self._wav.setsampwidth(2)
            self._wav.setframerate(_SR_AUDIO)

    def ecrire(self, audio_16k: "np.ndarray | None") -> None:
        if audio_16k is None or len(audio_16k) == 0:
            return
        import numpy as np
        a = np.clip(audio_16k, -1.0, 1.0)
        if self._mode == "opus":
            try:
                self._proc.stdin.write(a.astype(np.float32).tobytes())
            except (BrokenPipeError, OSError):
                pass
        else:
            self._wav.writeframes((a * 32767).astype(np.int16).tobytes())

    def fermer(self) -> None:
        if self._mode == "opus" and self._proc is not None:
            try:
                self._proc.stdin.close()
                self._proc.wait(timeout=15)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        elif self._wav is not None:
            try:
                self._wav.close()
            except Exception:
                pass


class EnregistreurAudioReunion:
    """Écrit en continu (streaming, faible mémoire) les pistes Moi + Système, en
    **Opus 16 kHz mono** (via ffmpeg) ou **WAV** en repli si ffmpeg est absent.

    Pour la passe finale de diarization (cf. docs/07). Chaque piste est optionnelle.
    `format` : "auto" (Opus si ffmpeg, sinon WAV), "opus" ou "wav"."""

    SR = _SR_AUDIO

    def __init__(self, base_moi: Path | None, base_systeme: Path | None,
                 format: str = "auto", debit_kbps: int = 24) -> None:
        self.format = "opus" if (format == "opus" or (format == "auto" and _ffmpeg_present())) else "wav"
        self._debit_kbps = debit_kbps
        logger.debug("Rétention audio réunion : format=%s, ffmpeg=%s",
                     self.format, chemin_ffmpeg() or "absent → WAV")
        self._moi = _PisteWriter(base_moi, self.format, debit_kbps) if base_moi else None
        self._systeme = _PisteWriter(base_systeme, self.format, debit_kbps) if base_systeme else None
        # Chemins conservés même après terminer() (utiles à la passe finale).
        self.chemin_moi: Path | None = self._moi.chemin if self._moi else None
        self.chemin_systeme: Path | None = self._systeme.chemin if self._systeme else None

    def activer_moi(self, base: Path) -> None:
        """Attache la piste Moi en cours de session (récupération tardive du micro,
        cf. docs/25). No-op si la piste existe déjà."""
        if self._moi is None:
            self._moi = _PisteWriter(base, self.format, self._debit_kbps)
            self.chemin_moi = self._moi.chemin

    def ajouter_moi(self, audio_16k: "np.ndarray") -> None:
        if self._moi is not None:
            self._moi.ecrire(audio_16k)

    def ajouter_systeme(self, audio_16k: "np.ndarray") -> None:
        if self._systeme is not None:
            self._systeme.ecrire(audio_16k)

    def terminer(self) -> None:
        for p in (self._moi, self._systeme):
            if p is not None:
                p.fermer()
        self._moi = self._systeme = None


def chemin_reunion(dossier: Path, debut: datetime, titre: str | None = None) -> Path:
    """Chemin `<dossier>/<nom[-N]>/transcription.md` **unique** pour une nouvelle
    réunion (docs/43 — 1 dossier/réunion). Le nom du sous-dossier est horodaté à la
    seconde, et porte un slug du titre si `titre` est fourni (démarrage pré-associé,
    docs/40 §8). Si le dossier cible existe déjà (collision quasi impossible à la
    seconde), suffixe `-2`, `-3`, … à la toute fin du nom.

    Ne crée pas le dossier ici : `EcrivainReunion.creer()`/`creer_placeholder()` le
    fait via `parent.mkdir(parents=True, exist_ok=True)`."""
    nom = nom_dossier_reunion(debut, titre)
    cible = dossier / nom
    i = 2
    while cible.exists():
        cible = dossier / f"{nom}-{i}"
        i += 1
    return cible / "transcription.md"


def horodatage_libre(dossier: Path, debut: datetime) -> datetime:
    """`debut`, avancé d'une seconde tant qu'une réunion de `dossier` porte déjà ce préfixe.

    Le préfixe horodaté est l'**identité** d'une réunion (`resoudre_chemin_reunion`,
    `identite_reunion`). Deux enregistrements ne commencent pas à la même seconde ; deux
    imports saisis à « 14:30 », si — et le compteur `-2` de `chemin_reunion` n'y peut
    rien : il suit le slug, deux titres différents ne le déclenchent même pas. Un
    renommage pendant la transcription ferait alors échouer le job (#24)."""
    noms = [d.name for d in dossier.iterdir()] if dossier.is_dir() else []
    debut = debut.replace(microsecond=0)
    while any(nom.startswith(nom_dossier_reunion(debut)) for nom in noms):
        debut += timedelta(seconds=1)
    return debut


class EcrivainReunion:
    def __init__(self, chemin: Path, debut: datetime) -> None:
        self._chemin = chemin
        self._debut = debut

    def creer(self, avec_systeme: bool = True, avec_micro: bool = True) -> None:
        self._chemin.parent.mkdir(parents=True, exist_ok=True)
        with self._chemin.open("w", encoding="utf-8") as f:
            f.write(f"# Réunion — {self._debut.strftime('%Y-%m-%d %H:%M')}\n\n")
            if not avec_systeme:
                f.write("> ⚠️ Audio système non disponible — transcription micro uniquement.\n")
            if not avec_micro:
                f.write("> ⚠️ Microphone non disponible — transcription audio système uniquement.\n")
            f.write("\n")

    def creer_placeholder(self) -> None:
        """Crée un `.md` « audio seul » : en-tête + marqueur de transcription à générer.

        Mode enregistrement seul (docs/10) : l'audio est retenu à côté, la transcription
        sera lancée plus tard depuis l'Historique."""
        self._chemin.parent.mkdir(parents=True, exist_ok=True)
        with self._chemin.open("w", encoding="utf-8") as f:
            f.write(f"# Réunion — {self._debut.strftime('%Y-%m-%d %H:%M')}\n\n")
            f.write(f"> {MARQUEUR_EN_ATTENTE}\n\n")

    def creer_placeholder_import(self, titre: str, duree_s: int) -> None:
        """`.md` « audio seul » d'un fichier importé, écrit en **une** fois : le watcher
        liste la réunion dès que ce fichier existe, il doit naître complet. Le dossier
        existe déjà, avec sa piste."""
        titre = titre.strip() or f"{_PREFIXE_DEFAUT}{self._debut.strftime('%Y-%m-%d %H:%M')}"
        self._chemin.write_text(
            f"# {titre}\n<!-- duree_s: {max(0, int(duree_s))} -->\n{MARQUEUR_IMPORT}\n\n"
            f"> {MARQUEUR_EN_ATTENTE}\n\n", encoding="utf-8")

    def ajouter_tranche(
        self,
        texte_moi: str,
        texte_participants: str,
        offset_s: float,
        segments_moi: "list[tuple[float, str]] | None" = None,
        segments_participants: "list[tuple[float, str]] | None" = None,
    ) -> None:
        if not texte_moi.strip() and not texte_participants.strip():
            return
        heure_tranche = self._debut + timedelta(seconds=offset_s)
        hh_mm = heure_tranche.strftime("%H:%M")
        total_s = int(offset_s)
        mm = total_s // 60
        ss = total_s % 60
        elapsed = f"{mm:02d}:{ss:02d}"
        blocs = _entrelaces(
            texte_moi.strip(), texte_participants.strip(),
            segments_moi or [], segments_participants or [],
        )
        with self._chemin.open("a", encoding="utf-8") as f:
            f.write(f"---\n\n## {hh_mm} ({elapsed})\n\n")
            for locuteur, texte in blocs:
                f.write(f"**{locuteur} :** {texte}\n\n")

    @property
    def chemin(self) -> Path:
        return self._chemin


# Dédoublonnage inter-pistes (docs/48 §4.1) : quand l'écho HP→micro n'est pas annulé
# par l'AEC, la voix distante est transcrite sur les DEUX pistes — le segment micro
# quasi identique à un segment système proche est un doublon, pas une prise de parole.
_DEDUP_FENETRE_S = 3.0       # décalage inter-pistes mesuré ≤ 0,7 s + découpage des segments
_DEDUP_SIMILARITE = 0.8
_DEDUP_LONGUEUR_MIN = 25     # caractères normalisés — protège les « Oui. » légitimes
# Second critère (terrain 2026-08-18) : Voxtral ne découpe pas l'écho aux mêmes frontières
# que l'original, donc un segment est souvent un FRAGMENT de l'autre — cas où le ratio
# global s'écroule alors que le texte est identique (0,74 et 0,38 mesurés sur des doublons
# manifestes). On regarde donc aussi l'inclusion — mais dans UN SEUL SENS : le segment
# micro doit être couvert par le segment système, jamais l'inverse. C'est toujours la copie
# MICRO qu'on écarte : mesurer la couverture du plus court des deux ferait jeter 34 mots de
# l'utilisateur parce que 7 d'entre eux sont revenus en écho par le poste d'en face
# (mesuré sur les réunions de juillet 2026).
# Seuil calibré sur les 73 réunions du poste : à 0,75 il écarte 14 des 16 doublons de la
# fenêtre d'écho du 2026-08-18 sans toucher un seul tour légitime. Ne pas descendre plus
# bas : un doublon manqué plafonne à 0,70 et un tour parfaitement légitime de la même
# réunion en fait 0,71 — les deux sont indiscernables, et seul le second est irremplaçable.
_DEDUP_INCLUSION = 0.75
_DEDUP_INCLUSION_MOTS_MIN = 6   # sous ce compte, une simple relance suffirait à déclencher

_MOTIF_NON_MOT = re.compile(r"[\W_]+", re.UNICODE)


def _normalise_dedup(texte: str) -> str:
    return _MOTIF_NON_MOT.sub(" ", texte.lower()).strip()


def _inclusion_dedup(mots_micro: "list[str]", mots_systeme: "list[str]") -> float:
    """Part des mots du segment MICRO retrouvée, dans l'ordre, dans le segment système.

    Sens unique et assumé (cf. commentaire des seuils) : 1,0 signifie « le micro ne dit
    rien de plus que le système », le seul cas où écarter la copie micro ne perd rien.

    Comparaison en MOTS et `autojunk=False` : sur des chaînes de caractères de plus de
    200 signes, l'heuristique « junk » de difflib écarte les caractères fréquents et
    effondre le score — c'est une des raisons du 0,38 mesuré sur un doublon manifeste."""
    if len(mots_micro) < _DEDUP_INCLUSION_MOTS_MIN:
        return 0.0
    matcher = difflib.SequenceMatcher(None, mots_micro, mots_systeme, autojunk=False)
    communs = sum(bloc.size for bloc in matcher.get_matching_blocks())
    return communs / len(mots_micro)


def _sans_doublons_inter_pistes(
    segments_moi: "list[tuple[float, str]]",
    segments_participants: "list[tuple[float, str]]",
) -> "list[tuple[float, str]]":
    """Segments micro sans ceux qui doublonnent un segment système (docs/48 §4.1).

    On écarte la copie MICRO (la piste système est la source dédiée de la voix
    distante) ; dans le cas symétrique — écho renvoyé par le poste d'en face — les deux
    copies sont quasi identiques, en garder une seule donne le même texte. C'est pourquoi
    le critère d'inclusion, lui, ne joue que dans un sens : si le micro dit *plus* que le
    système, ce surplus est de la parole de l'utilisateur et il doit rester."""
    systeme = [(debut, norme, norme.split())
               for debut, norme in ((d, _normalise_dedup(t)) for d, t in segments_participants)]
    retenus: list[tuple[float, str]] = []
    for debut, texte in segments_moi:
        norme = _normalise_dedup(texte)
        mots = norme.split()
        doublon = False
        if len(norme) >= _DEDUP_LONGUEUR_MIN:
            for debut_sys, norme_sys, mots_sys in systeme:
                if abs(debut_sys - debut) > _DEDUP_FENETRE_S:
                    continue
                if len(norme_sys) < _DEDUP_LONGUEUR_MIN:
                    continue
                ratio = difflib.SequenceMatcher(None, norme, norme_sys).ratio()
                if (ratio >= _DEDUP_SIMILARITE
                        or _inclusion_dedup(mots, mots_sys) >= _DEDUP_INCLUSION):
                    logger.debug(
                        "Doublon inter-pistes écarté (micro %.1fs ≈ système %.1fs) : %.60s…",
                        debut, debut_sys, texte)
                    doublon = True
                    break
        if not doublon:
            retenus.append((debut, texte))
    return retenus


def _entrelaces(
    texte_moi: str,
    texte_participants: str,
    segments_moi: "list[tuple[float, str]]",
    segments_participants: "list[tuple[float, str]]",
) -> "list[tuple[str, str]]":
    """Entrelace les segments micro et système par timestamp.

    Si des segments sont disponibles (Whisper retourne des timestamps),
    on trie par début et on groupe les prises de parole consécutives du
    même locuteur. Sinon, on retombe sur les textes bruts.
    """
    if not segments_moi and not segments_participants:
        blocs = []
        if texte_moi:
            blocs.append(("Moi", texte_moi))
        if texte_participants:
            blocs.append(("Participants", texte_participants))
        return blocs

    segments_moi = _sans_doublons_inter_pistes(segments_moi, segments_participants)
    tous = [(debut, "Moi", texte.strip()) for debut, texte in segments_moi if texte.strip()]
    tous += [(debut, "Participants", texte.strip()) for debut, texte in segments_participants if texte.strip()]
    tous.sort(key=lambda x: x[0])

    # Grouper les segments consécutifs du même locuteur
    groupes: list[list[str]] = []
    for _, locuteur, texte in tous:
        if groupes and groupes[-1][0] == locuteur:
            groupes[-1][1] += " " + texte
        else:
            groupes.append([locuteur, texte])
    return [(g[0], g[1]) for g in groupes]


# ── Transcription d'une réunion importée (#25) ─────────────────────────────────
#
# Une seule piste où tout le monde parle : aucun nom devant les propos. Une étiquette
# fausse est pire que pas d'étiquette — d'où un format à part, qui ne passe jamais par
# `_entrelaces` (« Moi » / « Participants »).

NOTE_IMPORT = "Audio importé — locuteurs non identifiés."
_PARAGRAPHE_PAUSE_S = 2.0      # seuils choisis à l'estime (#22 §10)
_PARAGRAPHE_DUREE_S = 60.0


def _formater_position(secondes: float) -> str:
    """Position dans l'enregistrement : « 01:12 », « 1:02:15 » au-delà d'une heure."""
    s = max(0, int(secondes))
    heures, minutes, s = s // 3600, s // 60 % 60, s % 60
    return f"{heures}:{minutes:02d}:{s:02d}" if heures else f"{minutes:02d}:{s:02d}"


def paragraphes_import(texte: str, segments: "list[tuple[float, float, str]]") -> str:
    """Texte d'un import en paragraphes `**[MM:SS]** …`, depuis ses segments
    `(début, fin, texte)`.

    Nouveau paragraphe à un début de segment, après une pause ou quand le paragraphe
    devient long. Sans segments horodatés : `texte` brut, sans position — un segment
    unique de durée nulle en est un cas, c'est ainsi que `mistral.transcription` range
    une réponse qui n'en contient aucun."""
    utiles = sorted(((d, f, t.strip()) for d, f, t in segments if t.strip()),
                    key=lambda s: s[0])
    if not utiles or (len(utiles) == 1 and utiles[0][1] <= utiles[0][0]):
        return texte.strip()
    paragraphes: list[tuple[float, list[str]]] = []
    fin_precedente = 0.0
    for debut, fin, propos in utiles:
        if (not paragraphes or debut - fin_precedente >= _PARAGRAPHE_PAUSE_S
                or debut - paragraphes[-1][0] >= _PARAGRAPHE_DUREE_S):
            paragraphes.append((debut, []))
        paragraphes[-1][1].append(propos)
        fin_precedente = max(fin_precedente, fin)
    return "\n\n".join(f"**[{_formater_position(debut)}]** {' '.join(propos)}"
                       for debut, propos in paragraphes)
