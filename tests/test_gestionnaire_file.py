"""Exécution de la file (#16) : vrais gestionnaires, vrais QThread, pipelines simulés."""
from __future__ import annotations

import logging
import shutil
import threading

import pytest

from debrief_meet.core.erreurs_traitement import Categorie
from debrief_meet.core.fichiers import identite_reunion
from debrief_meet.core.file_traitements import Etape
from debrief_meet.core.mistral.client import ErreurAuthMistral, ErreurMistral, ErreurQuotaMistral
from debrief_meet.ui.generateur_cr_mistral import GestionnaireCRMistral
from debrief_meet.ui.gestionnaire_diarization import GestionnaireDiarization
from debrief_meet.ui.gestionnaire_file import GestionnaireFile
from tests.test_reunion_view import _reunion_avec_audio, _reunion_en_attente


class Banc:
    """File branchée sur les vrais gestionnaires ; chaque pipeline note son passage,
    attend `barriere` s'il y en a une, et échoue si on lui a préparé une erreur."""

    def __init__(self, config, monkeypatch, qtbot):
        from debrief_meet.core import diarization, transcription_differee
        from debrief_meet.core.mistral import pipeline

        self.config, self.qtbot = config, qtbot
        self.jobs: list[tuple[str, str]] = []
        self.prompts: list[str | None] = []
        self.erreurs: dict[str, Exception] = {}
        self.barriere = threading.Event()
        self.barriere.set()
        monkeypatch.setattr(pipeline, "generer_cr_reunion", self._cr)
        monkeypatch.setattr(pipeline, "transcrire_reunion", self._job("voxtral", True))
        monkeypatch.setattr(transcription_differee, "transcrire_reunion", self._job("whisper", True))
        monkeypatch.setattr(diarization, "generer_locuteurs", self._job("locuteurs"))
        monkeypatch.setattr(diarization, "configuree", lambda: True)
        monkeypatch.setattr(diarization, "DiarizationPyannote", lambda: None)
        config.set("mistral_cle_api", "x")
        self.local = GestionnaireDiarization(object(), config)
        self.mistral = GestionnaireCRMistral(config)
        self.file = GestionnaireFile(config, self.local, self.mistral)

    def _job(self, nom, ecrit=False):
        def job(md, *_a, **_k):
            self.jobs.append((nom, identite_reunion(md)))
            assert self.barriere.wait(5)
            erreur = self.erreurs.get(identite_reunion(md))
            if erreur is not None:
                raise erreur
            if ecrit:
                md.write_text("# Réunion\n\ntexte", encoding="utf-8")
            return md
        return job

    def _cr(self, md, _config, prompt=None):
        self.prompts.append(prompt)
        return self._job("cr")(md)

    def finir(self):
        self.barriere.set()
        self.qtbot.waitUntil(lambda: not self.file.avance(), timeout=5000)

    def terminer(self):
        self.barriere.set()
        self.file.abandonner()
        self.local.terminer()
        self.mistral.terminer()


@pytest.fixture
def banc(config_tmp, monkeypatch, qtbot, qapp):
    b = Banc(config_tmp, monkeypatch, qtbot)
    yield b
    b.terminer()


def _reunions(tmp_path, n, fabrique=_reunion_en_attente):
    return [fabrique(tmp_path, nom=f"2026-01-{j:02d}_10-00-00") for j in range(1, n + 1)]


def test_enchainement_reel_attend_la_fin_du_thread_precedent(banc, tmp_path, mode_distant):
    mds = _reunions(tmp_path, 3)
    threads, restes = [], []

    def au_demarrage(_md):
        restes.extend(t for t in threads if not t.isFinished() or t.isRunning())
        threads.append(banc.mistral._thread)

    banc.mistral.demarre.connect(au_demarrage)
    banc.file.generer_cr(mds)
    banc.finir()
    assert banc.jobs == [("cr", identite_reunion(m)) for m in mds]
    assert len(set(map(id, threads))) == 3
    assert restes == [], "un job est parti alors que le thread précédent vivait encore"


def test_la_fin_du_job_ne_lance_rien_avant_libre(banc, tmp_path, mode_distant):
    """Le job a fini, le thread pas encore : `termine` ne doit rien déclencher."""
    mds = _reunions(tmp_path, 2)
    vus = []
    banc.mistral.termine.connect(lambda *_a: banc.file.poursuivre())
    banc.mistral.termine.connect(lambda *_a: vus.append(banc.mistral.job_en_cours()))
    banc.file.generer_cr(mds)
    banc.finir()
    assert vus == [None, None]


def test_local_puis_mistral_s_enchainent(banc, tmp_path, mode_local):
    """Mode local : un CR sans texte passe par Whisper, jamais par Voxtral."""
    md, autre = _reunions(tmp_path, 2)
    banc.file.generer_cr([md])
    banc.file.transcrire([autre])
    banc.finir()
    ident = identite_reunion(md)
    assert banc.jobs == [("whisper", ident), ("cr", ident), ("whisper", identite_reunion(autre))]


def test_local_avec_source_voxtral_un_seul_job(banc, tmp_path, mode_local):
    banc.config.set("mistral_source_transcription", "voxtral")
    md, = _reunions(tmp_path, 1)
    banc.file.generer_cr([md])
    banc.finir()
    assert banc.jobs == [("cr", identite_reunion(md))]


def test_local_transcription_echouee_le_cr_ajoute_ensuite_n_envoie_pas_l_audio(
        banc, tmp_path, mode_local):
    """Le CR demandé pendant la transcription est un élément à part : si elle échoue, le
    pipeline transcrirait lui-même, chez Mistral."""
    md, = _reunions(tmp_path, 1)
    banc.erreurs[identite_reunion(md)] = RuntimeError("boum")
    banc.barriere.clear()
    banc.file.transcrire([md])
    banc.file.generer_cr([md])
    banc.finir()
    assert [nom for nom, _ in banc.jobs] == ["whisper", "whisper"]


def test_reunion_renommee_puis_supprimee_pendant_l_attente(banc, tmp_path, mode_distant, caplog):
    premiere, renommee, supprimee = _reunions(tmp_path, 3)
    banc.barriere.clear()
    banc.file.generer_cr([premiere, renommee, supprimee])
    nouveau = renommee.parent.rename(tmp_path / "2026-01-02_10-00-00_point-projet")
    shutil.rmtree(supprimee.parent)
    demarres = []
    banc.mistral.demarre.connect(demarres.append)
    with caplog.at_level(logging.INFO):
        banc.finir()
    assert demarres == [nouveau / "transcription.md"]
    assert len([r for r in caplog.records if "introuvable" in r.getMessage()]) == 1


def test_prompt_fige_a_l_ajout(banc, tmp_path, mode_distant):
    banc.config.set("prompts", [{"titre": "A", "contenu": "Ancien."}])
    banc.config.set("prompt_actif", 0)
    mds = _reunions(tmp_path, 2)
    banc.barriere.clear()
    banc.file.generer_cr(mds)
    banc.config.set("prompts", [{"titre": "A", "contenu": "Nouveau."}])
    banc.finir()
    assert banc.prompts == ["Ancien.", "Ancien."]


def test_echec_de_cle_met_en_pause_puis_reprend_de_la_meme_reunion(banc, tmp_path, mode_distant):
    mds = _reunions(tmp_path, 3)
    banc.erreurs[identite_reunion(mds[0])] = ErreurAuthMistral("401")
    pauses = []
    banc.file.en_pause.connect(pauses.append)
    banc.file.generer_cr(mds)
    banc.finir()
    assert [p.categorie for p in pauses] == [Categorie.CLE]
    assert len(banc.jobs) == 1
    assert banc.file.rang(mds[0]) == 1 and len(banc.file.en_attente()) == 3
    banc.erreurs.clear()
    banc.file.reprendre()
    banc.finir()
    assert [i for _, i in banc.jobs[1:]] == [identite_reunion(m) for m in mds]


def test_deux_429_de_suite_mettent_en_pause(banc, tmp_path, mode_distant):
    mds = _reunions(tmp_path, 3)
    for md in mds:
        banc.erreurs[identite_reunion(md)] = ErreurQuotaMistral("429")
    banc.file.generer_cr(mds)
    banc.finir()
    assert len(banc.jobs) == 2 and banc.file.pause().saturation
    assert [e.md for e in banc.file.en_attente()] == [mds[2]]


def test_cle_retiree_pendant_l_attente(banc, tmp_path, mode_distant):
    """Condition revérifiée au lancement : la file s'arrête sans appeler Mistral."""
    mds = _reunions(tmp_path, 2)
    banc.barriere.clear()
    banc.file.generer_cr(mds)
    banc.config.set("mistral_cle_api", "")
    pauses = []
    banc.file.en_pause.connect(pauses.append)
    banc.finir()
    assert len(banc.jobs) == 1
    assert [p.categorie for p in pauses] == [Categorie.CLE]


def test_audio_disparu_pendant_l_attente_echec_et_la_file_continue(banc, tmp_path, mode_distant):
    mds = _reunions(tmp_path, 3)
    banc.barriere.clear()
    banc.file.generer_cr(mds)
    for piste in mds[1].parent.glob("*.wav"):
        piste.unlink()
    refus, bilans = [], []
    banc.file.refusee.connect(lambda md, e: refus.append(md))
    banc.file.terminee.connect(bilans.append)
    banc.finir()
    assert refus == [mds[1]]
    assert [i for _, i in banc.jobs] == [identite_reunion(mds[0]), identite_reunion(mds[2])]
    assert bilans[0].total == 3 and bilans[0].echecs == (mds[1],)


def test_abandon_avant_l_arret_des_gestionnaires(banc, tmp_path, mode_distant):
    mds = _reunions(tmp_path, 3)
    banc.barriere.clear()
    banc.file.generer_cr(mds)
    banc.file.abandonner()
    banc.barriere.set()
    banc.qtbot.waitUntil(lambda: banc.mistral.job_en_cours() is None, timeout=5000)
    banc.qtbot.wait(100)
    assert len(banc.jobs) == 1


def test_locuteurs_et_transcription_demandee_a_mistral(banc, tmp_path, mode_local):
    md, = _reunions(tmp_path, 1)
    transcrite = _reunion_avec_audio(tmp_path, nom="2026-02-01_10-00-00")
    banc.file.transcrire([md], mistral=True)
    banc.file.identifier_locuteurs(transcrite)
    assert banc.file.element(transcrite).etapes == [Etape.LOCUTEURS]
    banc.finir()
    assert [nom for nom, _ in banc.jobs] == ["voxtral", "locuteurs"]


def test_journal_sans_titre_de_reunion(banc, tmp_path, mode_distant, caplog):
    mds = [_reunion_en_attente(tmp_path, nom=f"2026-01-0{j}_10-00-00_sujet-secret") for j in (1, 2)]
    banc.erreurs[identite_reunion(mds[0])] = ErreurAuthMistral("401")
    with caplog.at_level(logging.INFO, logger="debrief_meet.ui.gestionnaire_file"):
        banc.file.generer_cr(mds)
        banc.finir()
        banc.erreurs[identite_reunion(mds[0])] = ErreurMistral("refus")
        banc.file.reprendre()
        banc.finir()
        banc.barriere.clear()
        banc.file.generer_cr(mds)
        banc.file.retirer(mds[1])
        banc.finir()
    lignes = [r.getMessage() for r in caplog.records
              if r.name == "debrief_meet.ui.gestionnaire_file"]
    for mot in ("ajoutée", "en pause (cle)", "reprise", "retirée", "terminée, 2 réunion(s) traitée(s), 1"):
        assert any(mot in ligne for ligne in lignes), mot
    assert not any("secret" in ligne for ligne in lignes)



def test_fermer_entre_deux_etapes_ne_lance_pas_la_suivante(banc, tmp_path, qtbot, mode_local):
    """Rien n'attend, mais la réunion en cours a encore son CR à faire."""
    md, = _reunions(tmp_path, 1)
    banc.barriere.clear()
    banc.file.generer_cr([md])
    banc.file.abandonner()
    banc.barriere.set()
    qtbot.waitUntil(lambda: banc.local.job_en_cours() is None, timeout=5000)
    qtbot.wait(100)
    assert banc.jobs == [("whisper", identite_reunion(md))]


def test_a_la_fermeture_la_file_est_abandonnee_avant_d_attendre_les_jobs():
    import inspect

    from debrief_meet import __main__ as principal
    source = inspect.getsource(principal._demarrer_app)
    abandon = source.index("aboutToQuit.connect(file.abandonner)")
    for gestionnaire in ("gestionnaire_diar", "gestionnaire_cr_mistral"):
        assert abandon < source.index(f"aboutToQuit.connect({gestionnaire}.terminer)")
