"""Tests — transcription et CR d'une réunion importée (#25) : piste unique, aucun
locuteur, dans les deux modes. Aucun réseau réel (respx), aucun vrai moteur."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import httpx
import numpy as np
import pytest
import respx
from scipy.io import wavfile

from debrief_meet.core.erreurs_traitement import Categorie, classer
from debrief_meet.core.fichiers import (
    MARQUEUR_IMPORT,
    EcrivainReunion,
    chemin_reunion,
    duree_reunion,
    est_importee,
    paragraphes_import,
    pistes_audio_existantes,
    renommer_dossier_reunion,
    titre_reunion,
)
from debrief_meet.core.mistral import pipeline
from debrief_meet.core.transcription_differee import transcrire_reunion
from debrief_meet.platform.interfaces import ResultatTranscription, Segment
from tests.fakes.adapters import MoteurFake

URL = "https://api.mistral.ai"
CONSIGNE = "les locuteurs ne sont pas identifiés"
SEGMENTS = [(0.0, 4.0, "Bonjour à tous."), (4.5, 9.0, "On commence."),
            (72.0, 80.0, "Deuxième point.")]
CORPS = "**[00:00]** Bonjour à tous. On commence.\n\n**[01:12]** Deuxième point."


@pytest.fixture
def importee(tmp_path):
    debut = datetime(2026, 11, 19, 14, 30)
    md = chemin_reunion(tmp_path / "reunions", debut, "Point projet")
    md.parent.mkdir(parents=True)
    _piste(md)
    EcrivainReunion(md, debut).creer_placeholder_import("Point projet", 90)
    return md


def _piste(md: Path, *, nom="import", silencieuse=False, duree_s=1.0):
    valeur = 0 if silencieuse else 3000
    wavfile.write(md.with_name(f"{nom}.wav"), 16000,
                  np.full(int(16000 * duree_s), valeur, dtype=np.int16))


def _moteur(segments=SEGMENTS) -> MoteurFake:
    moteur = MoteurFake()
    moteur.resultat_fixe = ResultatTranscription(
        texte=" ".join(t for _d, _f, t in segments), langue_detectee="fr",
        segments=[Segment(*s) for s in segments])
    return moteur


def _reponse_voxtral(segments=SEGMENTS) -> httpx.Response:
    return httpx.Response(200, json={
        "text": " ".join(t for _d, _f, t in segments),
        "segments": [{"start": d, "end": f, "text": t} for d, f, t in segments]})


@pytest.fixture
def mistral(config_tmp, monkeypatch):
    monkeypatch.setattr("debrief_meet.core.mistral.client._dormir", lambda _s: None)
    config_tmp.set("mistral_cle_api", "cle-de-test")
    config_tmp.set("mistral_base_url", URL)
    return config_tmp


def _verifier_transcription_importee(md: Path) -> None:
    contenu = md.read_text(encoding="utf-8")
    assert contenu.endswith(
        f"> Audio importé — locuteurs non identifiés.\n\n---\n\n{CORPS}\n")
    for absent in ("Moi", "Participants", "⚠️"):
        assert absent not in contenu
    assert contenu.count(MARQUEUR_IMPORT) == 1
    assert est_importee(md)
    assert duree_reunion(md) == 90
    assert titre_reunion(md) == "Point projet"


# ── Les deux modes donnent le même fichier ──────────────────────────────────────

def test_mode_local(importee):
    moteur = _moteur()
    assert transcrire_reunion(importee, moteur) == importee
    assert len(moteur.appels_transcrire) == 1
    _verifier_transcription_importee(importee)


@respx.mock
def test_mode_distant(importee, mistral):
    route = respx.post(f"{URL}/v1/audio/transcriptions").mock(return_value=_reponse_voxtral())
    pipeline.transcrire_reunion(importee, mistral)
    assert route.call_count == 1
    _verifier_transcription_importee(importee)


@respx.mock
def test_retranscriptions_dans_l_autre_mode_gardent_le_marqueur(importee, mistral):
    respx.post(f"{URL}/v1/audio/transcriptions").mock(return_value=_reponse_voxtral())
    transcrire_reunion(importee, _moteur())
    pipeline.transcrire_reunion(importee, mistral)
    transcrire_reunion(importee, _moteur())
    for piste in pistes_audio_existantes(importee):
        piste.unlink()
    assert pistes_audio_existantes(importee) == []
    _verifier_transcription_importee(importee)      # `est_importee` par le seul marqueur


def test_l_audio_importe_compte_comme_audio_de_la_reunion(importee):
    """« Supprimer l'audio », « Transcrire » et l'état de la ligne passent par là."""
    assert [p.name for p in pistes_audio_existantes(importee)] == ["import.wav"]


def test_renommage_pendant_la_transcription_avec_un_import_voisin(importee):
    """Le cas de #24 : deux imports saisis à la même minute, l'un renommé PENDANT son job
    (depuis le moteur lui-même). Avec le même préfixe, la résolution serait ambiguë."""
    from debrief_meet.core.fichiers import horodatage_libre

    debut = horodatage_libre(importee.parent.parent, datetime(2026, 11, 19, 14, 30))
    voisine = chemin_reunion(importee.parent.parent, debut, "Autre sujet")
    voisine.parent.mkdir()
    _piste(voisine)
    EcrivainReunion(voisine, debut).creer_placeholder_import("Autre sujet", 60)
    avant = voisine.read_text(encoding="utf-8")
    moteur, apres = _moteur(), {}

    def _renommer_puis_transcrire(_audio, _langue):
        apres["md"] = renommer_dossier_reunion(importee, "Titre associé")
        return moteur.resultat_fixe

    moteur._transcrire_pret = _renommer_puis_transcrire
    assert transcrire_reunion(importee, moteur) == apres["md"] != importee
    assert CORPS in apres["md"].read_text(encoding="utf-8")
    assert voisine.read_text(encoding="utf-8") == avant


# ── Rien à transcrire ───────────────────────────────────────────────────────────

def test_silence_local_echoue_sans_toucher_le_md(importee):
    _piste(importee, silencieuse=True)
    avant = importee.read_text(encoding="utf-8")
    with pytest.raises(Exception) as exc:
        transcrire_reunion(importee, MoteurFake())
    assert classer(exc.value).categorie is Categorie.AUCUN_AUDIO
    assert importee.read_text(encoding="utf-8") == avant


@respx.mock
def test_silence_distant_echoue_sans_envoi(importee, mistral):
    _piste(importee, silencieuse=True)
    route = respx.post(f"{URL}/v1/audio/transcriptions")
    with pytest.raises(Exception) as exc:
        pipeline.transcrire_reunion(importee, mistral)
    assert classer(exc.value).categorie is Categorie.AUCUN_AUDIO
    assert route.call_count == 0


@respx.mock
def test_limite_de_duree_appliquee_avant_l_envoi(importee, mistral):
    mistral.set("mistral_duree_max_min", 1)
    _piste(importee, duree_s=90)
    route = respx.post(f"{URL}/v1/audio/transcriptions")
    with pytest.raises(pipeline.ErreurMistral, match="trop longue"):
        pipeline.transcrire_reunion(importee, mistral)
    assert route.call_count == 0


# ── Mise en paragraphes ─────────────────────────────────────────────────────────

def test_coupe_sur_une_pause_de_deux_secondes():
    assert paragraphes_import("", [(0, 5, "a"), (6.9, 8, "b"), (10, 12, "c")]) == \
        "**[00:00]** a b\n\n**[00:10]** c"


def test_coupe_un_paragraphe_trop_long_sans_pause():
    segments = [(i * 10.0, i * 10.0 + 10, f"s{i}") for i in range(8)]
    assert paragraphes_import("", segments) == \
        "**[00:00]** s0 s1 s2 s3 s4 s5\n\n**[01:00]** s6 s7"


def test_position_au_dela_d_une_heure():
    assert paragraphes_import("", [(3735.0, 3740.0, "tard")]) == "**[1:02:15]** tard"


def test_chevauchement_ne_cree_pas_de_fausse_pause():
    assert paragraphes_import("", [(0, 20, "a"), (5, 6, "b"), (20, 22, "c")]) == \
        "**[00:00]** a b c"


@pytest.mark.parametrize("segments", [[], [(0.0, 0.0, "texte brut")], [(0.0, 3.0, "  ")]])
def test_sans_segments_horodates_texte_brut_sans_position(segments):
    assert paragraphes_import(" texte brut ", segments) == "texte brut"


@respx.mock
def test_reponse_voxtral_sans_segments(importee, mistral):
    respx.post(f"{URL}/v1/audio/transcriptions").mock(
        return_value=httpx.Response(200, json={"text": "texte sans position"}))
    pipeline.transcrire_reunion(importee, mistral)
    assert importee.read_text(encoding="utf-8").endswith("---\n\ntexte sans position\n")


# ── Consigne du CR ──────────────────────────────────────────────────────────────

def _prompt_envoye(md, config, prompt=None) -> str:
    route = respx.post(f"{URL}/v1/chat/completions").mock(return_value=httpx.Response(
        200, json={"choices": [{"message": {"content": "# CR"}}], "usage": {}}))
    pipeline.generer_cr_reunion(md, config, prompt=prompt)
    messages = json.loads(route.calls.last.request.content)["messages"]
    return "\n".join(m["content"] for m in messages)


@respx.mock
@pytest.mark.parametrize("prompt", [None, "Résume en trois lignes.\n\nVoici la transcription :"])
def test_consigne_presente_avant_la_transcription(importee, mistral, prompt):
    transcrire_reunion(importee, _moteur())
    for piste in pistes_audio_existantes(importee):      # audio supprimé ensuite
        piste.unlink()
    envoye = _prompt_envoye(importee, mistral, prompt)
    assert envoye.count(CONSIGNE) == 1
    assert envoye.index(CONSIGNE) < envoye.rindex("Voici la transcription") \
        < envoye.index("Deuxième point.")


@respx.mock
def test_consigne_absente_pour_une_reunion_enregistree(tmp_path, mistral):
    md = tmp_path / "2026-01-01_10-00-00" / "transcription.md"
    md.parent.mkdir()
    md.write_text("# R\n\n---\n\n**Moi :** Bonjour.\n", encoding="utf-8")
    assert CONSIGNE not in _prompt_envoye(md, mistral)
