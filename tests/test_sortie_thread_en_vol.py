"""Quitter pendant un test de connexion sans réponse (ticket 13) : le process sort vite et
proprement. Dans un vrai process : c'est la finalisation de Python qui plantait
(« QThread: Destroyed while thread is still running », SIGABRT)."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent

_QUITTER = """
import logging, sys
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from debrief_meet.core.arret_threads import arreter_threads_proteges, sortir
from debrief_meet.core.config import Config
from debrief_meet.ui.assistant_mistral import CorpsAssistantMistral

logging.basicConfig(filename=sys.argv[2], level=logging.INFO)
app = QApplication([])
cfg = Config(chemin=Path(sys.argv[3]))
cfg.set("mistral_base_url", sys.argv[1])
assistant = CorpsAssistantMistral(cfg)
app.aboutToQuit.connect(lambda: arreter_threads_proteges(300))
if sys.argv[4] == "en_vol":
    assistant._tester({"cle": "sk"})
QTimer.singleShot(500, app.quit)
code = app.exec()
if sys.argv[4] == "en_vol":
    assert assistant._thread.isRunning(), "le serveur muet devait retenir le test"
sortir(code)
"""


def _quitter(tmp_path, url: str, cas: str) -> tuple[subprocess.CompletedProcess, str]:
    journal = tmp_path / "journal.log"
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(RACINE / "src"),
           "NO_PROXY": "127.0.0.1"}
    fini = subprocess.run(
        [sys.executable, "-c", _QUITTER, url, str(journal), str(tmp_path / "config.json"), cas],
        env=env, capture_output=True, text=True, timeout=60)
    return fini, journal.read_text(encoding="utf-8") if journal.exists() else ""


@pytest.fixture
def serveur_muet():
    """Accepte la connexion (file d'attente du noyau) et ne répond jamais."""
    with socket.create_server(("127.0.0.1", 0)) as s:
        yield f"http://127.0.0.1:{s.getsockname()[1]}"


def test_quitter_pendant_un_test_sans_reponse(tmp_path, serveur_muet):
    debut = time.monotonic()
    fini, journal = _quitter(tmp_path, serveur_muet, "en_vol")
    assert fini.returncode == 0, fini.stderr
    assert "Destroyed while thread" not in fini.stderr
    assert time.monotonic() - debut < 30                  # pas les 600 s de la requête
    assert "encore en vol" in journal                     # journal vidé avant la sortie


def test_quitter_sans_rien_en_vol_garde_la_sortie_normale(tmp_path, serveur_muet):
    fini, journal = _quitter(tmp_path, serveur_muet, "rien")
    assert fini.returncode == 0, fini.stderr
    assert "encore en vol" not in journal


def test_main_arrete_les_threads_proteges_apres_le_moteur():
    source = (RACINE / "src" / "debrief_meet" / "__main__.py").read_text(encoding="utf-8")
    assert (source.index("aboutToQuit.connect(adaptateurs.moteur.terminer)")
            < source.index("arreter_threads_proteges())")
            < source.index("code = app.exec()")
            < source.index("    passer_la_main_apres_exec()\n")
            < source.index("    sortir(code)"))
