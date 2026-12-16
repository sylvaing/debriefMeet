"""Un worker n'est jamais détruit dans son propre QThread (interblocage du 2026-12-16).

`thread.finished.connect(worker.deleteLater)` détruit le worker DANS le thread mourant :
il y attend le GIL en tenant un verrou interne de Qt, et l'app se fige si l'UI, qui tient
le GIL, attend ce verrou au même instant. La référence Python doit donc vivre jusqu'à la
fin réelle du thread (`proteger_thread`), puis être lâchée dans le thread principal."""
from __future__ import annotations

import ast
import gc
import threading
import weakref
from pathlib import Path

import pytest
import shiboken6

from debrief_meet.core import arret_threads
from debrief_meet.core.config import Config
from tests.fakes.adapters import MoteurFake

SRC = Path(__file__).resolve().parent.parent / "src" / "debrief_meet"


# ── Contrôle statique : l'interblocage est une course, un test d'exécution la raterait ──

def _connexions_interdites(source: str) -> list[int]:
    """Lignes de `<…>.finished.connect(<…>.deleteLater…)`. Les commentaires, qui
    expliquent justement pourquoi ne pas l'écrire, ne sont pas dans l'arbre."""
    return [
        n.lineno for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.Call) and n.args
        and isinstance(n.func, ast.Attribute) and n.func.attr == "connect"
        and isinstance(n.func.value, ast.Attribute) and n.func.value.attr == "finished"
        and isinstance(n.args[0], ast.Attribute) and n.args[0].attr == "deleteLater"
    ]


def test_aucun_worker_detruit_par_la_fin_de_son_thread():
    fautifs = [f"{f.relative_to(SRC)}:{ligne}" for f in sorted(SRC.rglob("*.py"))
               for ligne in _connexions_interdites(f.read_text(encoding="utf-8"))]
    assert not fautifs, (
        "`finished.connect(worker.deleteLater)` fige l'app (cf. en-tête de ce fichier) ; "
        f"garder la référence avec `proteger_thread` : {fautifs}")


def test_le_controle_reconnait_le_motif():
    assert _connexions_interdites("self._thread.finished.connect(self._w.deleteLater)") == [1]
    assert _connexions_interdites("t.finished.connect(\n    w.deleteLater, type=x)") == [1]
    assert _connexions_interdites("# t.finished.connect(w.deleteLater)") == []


# ── Les 7 sites, avec un vrai thread et un worker bloqué (« serveur muet ») ────────────

def _diarization(cfg):
    from debrief_meet.ui.assistant_diarization import CorpsAssistantDiarization
    w = CorpsAssistantDiarization()
    w._tester({"token": "hf_x"})
    return w, w._thread, w._worker


def _bluemind(cfg):
    from debrief_meet.ui.assistant_bluemind import CorpsAssistantBlueMind
    w = CorpsAssistantBlueMind(cfg)
    w._tester({"serveur": "https://bm.exemple.com", "email": "a@b.fr", "cle": "k"})
    return w, w._thread, w._testeur


def _mistral(cfg):
    from debrief_meet.ui.assistant_mistral import CorpsAssistantMistral
    w = CorpsAssistantMistral(cfg)
    w._tester({"cle": "sk"})
    return w, w._thread, w._testeur


def _bienvenue(cfg):
    from debrief_meet.ui.premier_lancement import PremierLancement
    w = PremierLancement(cfg)
    w.champ_cle.setText("sk")
    w.verifier()
    return w, w._thread, w._testeur


def _compte_mistral(cfg):
    from debrief_meet.ui.remote_ia_view import CompteMistral
    w = CompteMistral(cfg)
    w._edit_cle.setText("sk")
    w._tester_connexion()
    return w, w._thread_test, w._testeur


def _prefs_modele(cfg):
    from debrief_meet.ui.preferences_view import PreferencesView
    w = PreferencesView(cfg, moteur=MoteurFake())
    w._changer_modele("large-v3")
    return w, w._thread_modele, w._chargeur


def _prefs_bluemind(cfg):
    from debrief_meet.ui.preferences_view import PreferencesView
    w = PreferencesView(cfg)
    w._edit_bm_url.setText("https://bm.exemple.com")
    w._edit_bm_email.setText("a@b.fr")
    w._edit_bm_token.setText("k")
    w._tester_connexion_bluemind()
    return w, w._thread_test_bm, w._testeur_bm


# (ouvrir et lancer, classe du worker, signal de succès et ses arguments, méthode appelée
# PAR le slot du verdict — espionner le slot lui-même changerait sa connexion)
_T_MISTRAL = "debrief_meet.ui.testeur_connexion_mistral.TesteurConnexionMistral"
_T_BLUEMIND = "debrief_meet.ui.testeur_connexion_bluemind.TesteurConnexionBlueMind"
SITES = [
    pytest.param(_diarization, "debrief_meet.ui.assistant_diarization._WorkerTelechargement",
                 "fini", (), "aller", id="assistant_diarization"),
    pytest.param(_bluemind, _T_BLUEMIND, "reussi", ("Alix", "a@b.fr"), "_test_reussi",
                 id="assistant_bluemind"),
    pytest.param(_mistral, _T_MISTRAL, "reussi", ("ok",), "_test_reussi", id="assistant_mistral"),
    pytest.param(_bienvenue, _T_MISTRAL, "reussi", ("ok",), "_sur_cle_ok", id="premier_lancement"),
    pytest.param(_compte_mistral, _T_MISTRAL, "reussi", ("ok",), "_afficher_statut",
                 id="remote_ia_view"),
    pytest.param(_prefs_modele, "debrief_meet.ui.chargeur_modele.ChargeurModele", "fini", (),
                 "_fermer_dialogue_modele", id="preferences_modele"),
    pytest.param(_prefs_bluemind, _T_BLUEMIND, "reussi", ("Alix", "a@b.fr"), "_statut_bm",
                 id="preferences_bluemind"),
]


@pytest.fixture
def reponse():
    """Le serveur muet : le worker attend `set()`. Toujours débloqué en fin de test."""
    evenement = threading.Event()
    yield evenement
    evenement.set()


def _bloquer(monkeypatch, classe: str, signal: str, args: tuple, reponse) -> None:
    def executer(self):
        reponse.wait(10)
        getattr(self, signal).emit(*args)
    monkeypatch.setattr(f"{classe}.executer", executer)


def _protege(thread) -> bool:
    return any(t is thread for t, _g in arret_threads._threads_vivants)


@pytest.mark.parametrize("ouvrir, classe, signal, args, suite", SITES)
def test_verdict_dans_le_thread_principal_worker_intact(
        qapp, qtbot, tmp_path, monkeypatch, reponse, ouvrir, classe, signal, args, suite):
    _bloquer(monkeypatch, classe, signal, args, reponse)
    fenetre, thread, worker = ouvrir(Config(chemin=tmp_path / "config.json"))
    threads_du_verdict = []
    originale = getattr(type(fenetre), suite)

    def espion(self, *a, **k):
        threads_du_verdict.append(threading.current_thread())
        return originale(self, *a, **k)

    monkeypatch.setattr(type(fenetre), suite, espion)
    reponse.set()
    # Boucle active, pas un `wait()` sec : `thread.quit` est délivré au thread principal.
    qtbot.waitUntil(lambda: not _protege(thread), timeout=5000)
    assert threads_du_verdict
    assert set(threads_du_verdict) == {threading.main_thread()}
    assert shiboken6.isValid(worker)          # pas détruit par son propre thread


@pytest.mark.parametrize("ouvrir, classe, signal, args, suite", SITES)
def test_fenetre_detruite_pendant_le_test(
        qapp, qtbot, tmp_path, monkeypatch, reponse, ouvrir, classe, signal, args, suite):
    """Plus aucune fenêtre ne tient le worker : il survit jusqu'à la fin du thread, puis
    est libéré — dans le thread principal, et pour de bon (il porte une clé API)."""
    _bloquer(monkeypatch, classe, signal, args, reponse)
    fenetre, thread, worker = ouvrir(Config(chemin=tmp_path / "config.json"))
    liberations = []
    ref_worker = weakref.ref(worker, lambda _r: liberations.append(threading.current_thread()))
    ref_thread = weakref.ref(thread)
    del worker

    shiboken6.delete(fenetre)
    del fenetre
    gc.collect()
    assert thread.isRunning() and _protege(thread)
    assert ref_worker() is not None and shiboken6.isValid(ref_worker())
    del thread

    reponse.set()
    qtbot.waitUntil(lambda: ref_thread() is None, timeout=5000)
    assert ref_worker() is None
    assert liberations == [threading.main_thread()]
