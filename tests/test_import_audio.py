"""Tests — import d'un fichier audio : conversion, stockage et date (#24).

Les conversions passent par un VRAI ffmpeg (celui du dépôt s'il est construit, sinon
celui du système) sur les échantillons synthétiques de `fixtures/import_audio`.
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from debrief_meet.core import ffmpeg, import_audio
from debrief_meet.core.ffmpeg import Annulation, ErreurFfmpeg, OperationAnnulee
from debrief_meet.core.fichiers import (
    MARQUEUR_IMPORT,
    ErreurFfmpegIntrouvable,
    duree_reunion,
    est_importee,
    identite_reunion,
    lister_reunions,
    marquer_importee,
    renommer_dossier_reunion,
    resoudre_chemin_reunion,
    titre_reunion,
    transcription_en_attente,
)

ECHANTILLONS = Path(__file__).parent / "fixtures" / "import_audio"
DEBUT = datetime(2026, 11, 19, 14, 30)


@pytest.fixture
def vrai_ffmpeg(monkeypatch):
    racine = Path(__file__).parent.parent / "packaging"
    candidats = [racine / "vendor" / "ffmpeg", racine / "windows" / "ffmpeg" / "ffmpeg.exe"]
    exe = next((str(c) for c in candidats if c.exists()), None) or shutil.which("ffmpeg")
    if exe is None:
        pytest.skip("ffmpeg absent de cette machine")
    monkeypatch.setattr(import_audio, "chemin_ffmpeg", lambda: exe)
    return exe


@pytest.fixture
def reunions(tmp_path):
    return tmp_path / "reunions"


# ── Une réunion sort du fichier ────────────────────────────────────────────────

def test_import_cree_une_reunion_audio_seul_complete(vrai_ffmpeg, reunions):
    source = ECHANTILLONS / "sinus.m4a"
    avant = source.read_bytes()

    md = import_audio.importer(source, reunions, DEBUT, "Point projet")

    assert md.parent.name == "2026-11-19_14-30-00_Point-projet"
    assert {p.name for p in md.parent.iterdir()} == {"transcription.md", "import.opus"}
    assert lister_reunions(reunions) == [md]
    assert titre_reunion(md) == "Point projet"
    assert duree_reunion(md) == 2
    assert transcription_en_attente(md)
    assert est_importee(md)
    assert source.read_bytes() == avant


def test_titre_vide_donne_le_titre_par_defaut(vrai_ffmpeg, reunions):
    md = import_audio.importer(ECHANTILLONS / "sinus.mp3", reunions, DEBUT, "  ")
    assert md.parent.name == "2026-11-19_14-30-00"
    assert titre_reunion(md) is None
    assert md.read_text(encoding="utf-8").startswith("# Réunion — 2026-11-19 14:30\n")


def test_conversion_systematique_meme_depuis_un_opus(vrai_ffmpeg, reunions):
    source = ECHANTILLONS / "sinus.opus"          # 48 kHz
    md = import_audio.importer(source, reunions, DEBUT)
    assert (md.parent / "import.opus").read_bytes() != source.read_bytes()


def test_avancement_finit_sur_la_duree_exacte(vrai_ffmpeg, tmp_path):
    vus: list[float] = []
    duree = import_audio.convertir(ECHANTILLONS / "sinus.mp4", tmp_path / "x.opus",
                                   annulation=Annulation(), sur_avancement=vus.append)
    assert vus and vus[-1] == duree == pytest.approx(2.0, abs=0.1)


# ── Identité : le préfixe horodaté est unique (§4.2) ────────────────────────────

def test_deux_imports_a_la_meme_minute_ont_deux_prefixes(vrai_ffmpeg, reunions):
    a = import_audio.importer(ECHANTILLONS / "sinus.wav", reunions, DEBUT, "Alpha")
    b = import_audio.importer(ECHANTILLONS / "sinus.wav", reunions, DEBUT, "Beta")

    assert identite_reunion(a) == "2026-11-19_14-30-00"
    assert identite_reunion(b) == "2026-11-19_14-30-01"
    # La conséquence utile : un renommage en cours de job se retrouve sans ambiguïté.
    nouveau = renommer_dossier_reunion(a, "Gamma")
    assert resoudre_chemin_reunion(a) == nouveau


def test_prefixe_avance_aussi_devant_un_dossier_a_compteur(vrai_ffmpeg, reunions):
    """« …-00-2 » (compteur sans titre) occupe le même préfixe pour `date_heure_reunion`."""
    (reunions / "2026-11-19_14-30-00-2").mkdir(parents=True)
    md = import_audio.importer(ECHANTILLONS / "sinus.wav", reunions, DEBUT)
    assert identite_reunion(md) == "2026-11-19_14-30-01"


# ── Échec et annulation : rien ne reste ────────────────────────────────────────

def _sans_trace(reunions: Path) -> bool:
    return not reunions.exists() or not any(reunions.iterdir())


@pytest.fixture
def temporaires(tmp_path, monkeypatch):
    """Dossier temporaire du système, isolé : la conversion n'y laisse rien non plus."""
    dossier = tmp_path / "tmp_systeme"
    dossier.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(dossier))
    return dossier


def test_annulation_pendant_la_conversion_ne_laisse_rien(vrai_ffmpeg, reunions, temporaires):
    source = ECHANTILLONS / "sinus.flac"
    avant = source.read_bytes()
    annulation = Annulation()

    with pytest.raises(OperationAnnulee):
        import_audio.importer(source, reunions, DEBUT, "X", annulation=annulation,
                              sur_avancement=lambda _s: annulation.demander())

    assert _sans_trace(reunions)
    assert not any(temporaires.iterdir())
    assert source.read_bytes() == avant


def test_annulation_apres_la_conversion_supprime_le_dossier(vrai_ffmpeg, reunions,
                                                             monkeypatch):
    annulation = Annulation()
    deplacer = shutil.move

    def _deplacer_puis_annuler(src, dst):
        deplacer(src, dst)
        assert annulation.demander()

    monkeypatch.setattr(import_audio.shutil, "move", _deplacer_puis_annuler)
    with pytest.raises(OperationAnnulee):
        import_audio.importer(ECHANTILLONS / "sinus.wav", reunions, DEBUT, annulation=annulation)
    assert _sans_trace(reunions)


def test_echec_d_ecriture_supprime_le_dossier(vrai_ffmpeg, reunions, monkeypatch):
    def _refuser(self, *_a, **_k):
        raise PermissionError(13, "Accès refusé")

    monkeypatch.setattr(import_audio.EcrivainReunion, "creer_placeholder_import", _refuser)
    with pytest.raises(PermissionError):
        import_audio.importer(ECHANTILLONS / "sinus.wav", reunions, DEBUT)
    assert _sans_trace(reunions)


def test_source_disparue_apres_la_creation_n_annonce_pas_d_echec(
        vrai_ffmpeg, reunions, tmp_path, monkeypatch):
    """Clé USB retirée juste après la création : la réunion existe, dire le contraire
    laisserait un doublon au second essai."""
    source = tmp_path / "source.wav"
    source.write_bytes((ECHANTILLONS / "sinus.m4a").read_bytes())
    creer = import_audio.EcrivainReunion.creer_placeholder_import

    def _creer_puis_retirer(self, *args):
        creer(self, *args)
        source.unlink()

    monkeypatch.setattr(import_audio.EcrivainReunion, "creer_placeholder_import",
                        _creer_puis_retirer)
    md = import_audio.importer(source, reunions, DEBUT, "Point")
    assert lister_reunions(reunions) == [md]


def test_fichier_abime_message_et_rien_de_cree(vrai_ffmpeg, reunions, tmp_path, temporaires):
    source = tmp_path / "abime.m4a"
    source.write_bytes(b"pas un fichier audio" * 50)
    with pytest.raises(import_audio.ErreurFichierIllisible, match="Formats acceptés : M4A, MP3"):
        import_audio.analyser(source)
    with pytest.raises(import_audio.ErreurFichierIllisible):
        import_audio.importer(source, reunions, DEBUT)
    assert _sans_trace(reunions)
    assert not any(temporaires.iterdir())


def test_video_sans_son(vrai_ffmpeg):
    with pytest.raises(import_audio.ErreurSansAudio, match="pas de piste audio"):
        import_audio.analyser(ECHANTILLONS / "sans_son.mp4")


def test_disque_plein_rend_le_message_de_l_os(vrai_ffmpeg, reunions, monkeypatch):
    def _plein(*_a, **_k):
        raise ErreurFfmpeg("ffmpeg code 228 : Error writing trailer: No space left on device")

    monkeypatch.setattr(import_audio, "executer_suivi", _plein)
    with pytest.raises(OSError) as exc:
        import_audio.importer(ECHANTILLONS / "sinus.wav", reunions, DEBUT)
    assert exc.value.strerror == os.strerror(exc.value.errno)
    assert _sans_trace(reunions)


def test_ffmpeg_introuvable(monkeypatch):
    monkeypatch.setattr(import_audio, "chemin_ffmpeg", lambda: None)
    with pytest.raises(ErreurFfmpegIntrouvable):
        import_audio.analyser(ECHANTILLONS / "sinus.wav")


# ── Date proposée (§4.1) ────────────────────────────────────────────────────────

def test_date_des_metadonnees_convertie_en_heure_locale(vrai_ffmpeg):
    analyse = import_audio.analyser(ECHANTILLONS / "sinus.mp4")
    attendu = datetime.fromisoformat("2026-11-19T13:30:00+00:00").astimezone()
    assert analyse.debut == attendu.replace(tzinfo=None)
    assert analyse.duree_s == pytest.approx(2.0, abs=0.1)


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="tzset : Unix seulement")
def test_date_des_metadonnees_dans_un_fuseau_impose(vrai_ffmpeg, monkeypatch):
    """Sur une machine en UTC (CI), le test précédent passerait sans conversion."""
    monkeypatch.setenv("TZ", "Europe/Paris")
    time.tzset()
    try:
        assert import_audio.analyser(ECHANTILLONS / "sinus.m4a").debut == datetime(
            2026, 11, 19, 14, 30)
    finally:
        monkeypatch.undo()
        time.tzset()


def test_sans_metadonnees_date_de_modification(vrai_ffmpeg, tmp_path):
    source = tmp_path / "note.wav"
    shutil.copy(ECHANTILLONS / "sinus.wav", source)
    quand = datetime(2026, 3, 2, 9, 15)
    os.utime(source, (quand.timestamp(), quand.timestamp()))
    assert import_audio.analyser(source).debut == quand


@pytest.mark.parametrize("creation", ["1904-01-01T00:00:00.000000Z", "2999-01-01T00:00:00Z",
                                      "n'importe-quoi"])
def test_date_aberrante_des_metadonnees_ignoree(tmp_path, creation):
    source = tmp_path / "a.m4a"
    source.write_bytes(b"x")
    quand = datetime(2026, 3, 2, 9, 15)
    os.utime(source, (quand.timestamp(), quand.timestamp()))
    entete = f"Input #0, mov\n  Metadata:\n    creation_time   : {creation}\n"
    assert import_audio._date_proposee(entete, source) == quand


def test_date_proposee_jamais_dans_le_futur(tmp_path):
    source = tmp_path / "a.wav"
    source.write_bytes(b"x")
    demain = (datetime.now() + timedelta(days=1)).timestamp()
    os.utime(source, (demain, demain))
    assert import_audio._date_proposee("", source) <= datetime.now()


def test_titre_propose():
    assert import_audio.titre_propose(Path("/x/Point_chantier__nord.v2.m4a")) == \
        "Point chantier nord.v2"


# ── Journal : le nom du fichier n'y figure jamais ───────────────────────────────

def test_succes_journalise_sans_le_nom_du_fichier(vrai_ffmpeg, reunions, tmp_path, caplog):
    source = tmp_path / "Société Fictive.mp3"
    shutil.copy(ECHANTILLONS / "sinus.mp3", source)
    with caplog.at_level(logging.DEBUG):
        import_audio.importer(source, reunions, DEBUT, "Société Fictive")
    lignes = [r for r in caplog.records if r.levelno == logging.INFO]
    assert len(lignes) == 1 and "mp3" in lignes[0].getMessage()
    assert "Fictive" not in caplog.text


def test_echec_journalise_le_motif_sans_le_nom_du_fichier(vrai_ffmpeg, reunions, tmp_path,
                                                          caplog):
    source = tmp_path / "Société Fictive.m4a"
    source.write_bytes(b"\0" * 4000)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(import_audio.ErreurFichierIllisible):
            import_audio.analyser(source)
        with pytest.raises(import_audio.ErreurFichierIllisible):
            import_audio.importer(source, reunions, DEBUT)
    assert caplog.text.count("Invalid data found") >= 2      # le verdict de ffmpeg
    assert "Fictive" not in caplog.text


# ── Lanceur suivi/annulable ─────────────────────────────────────────────────────

def test_annuler_tue_un_processus_muet():
    """ffmpeg bloqué n'écrit plus rien : attendre sa prochaine ligne serait sans fin."""
    annulation = Annulation()
    threading.Timer(0.3, annulation.demander).start()
    debut = time.monotonic()
    with pytest.raises(OperationAnnulee):
        ffmpeg.executer_suivi(sys.executable, "-c", "import time; time.sleep(60)",
                              annulation=annulation)
    assert time.monotonic() - debut < 20


def test_stderr_volumineux_ne_bloque_pas_et_le_verdict_remonte():
    code = ("import sys; sys.stderr.write('bruit\\n' * 400000);"
            " sys.stderr.write('/x/secret.m4a: verdict final\\n'); sys.exit(3)")
    with pytest.raises(ErreurFfmpeg) as exc:
        ffmpeg.executer_suivi(sys.executable, "-c", code, annulation=Annulation(),
                              secrets=("/x/secret.m4a", "secret.m4a"))
    assert "code 3" in str(exc.value) and "<fichier>: verdict final" in str(exc.value)
    assert "secret" not in str(exc.value)


def test_masquer_les_deux_formes_unicode():
    import unicodedata
    for forme in ("NFC", "NFD"):
        texte = unicodedata.normalize(forme, "erreur sur Été.m4a")
        assert ffmpeg.masquer(texte, ["Été.m4a"]) == "erreur sur <fichier>"


def test_trop_tard_pour_annuler_apres_cloture():
    annulation = Annulation()
    assert annulation.clore()
    assert annulation.demander() is False
    assert annulation.demandee is False


# ── Marqueur « importée » (§3.1) ────────────────────────────────────────────────

def test_est_importee_survit_a_la_suppression_de_l_audio(vrai_ffmpeg, reunions):
    md = import_audio.importer(ECHANTILLONS / "sinus.wav", reunions, DEBUT)
    (md.parent / "import.opus").unlink()
    assert est_importee(md)


def test_reunion_enregistree_n_est_pas_importee(tmp_path):
    md = tmp_path / "transcription.md"
    md.write_text(f"# R\n\n**Moi :** on parle de {MARQUEUR_IMPORT} ici\n", encoding="utf-8")
    (tmp_path / "moi.opus").write_bytes(b"x")
    assert not est_importee(md)


def test_marquer_importee_est_idempotent(tmp_path):
    md = tmp_path / "transcription.md"
    md.write_text("# R\n\ntexte\n", encoding="utf-8")
    marquer_importee(md)
    marquer_importee(md)
    assert md.read_text(encoding="utf-8") == f"# R\n{MARQUEUR_IMPORT}\n\ntexte\n"
