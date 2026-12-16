"""Le process pytest se termine proprement, pas seulement les tests.

Un plantage natif pendant `exit()` survient après le rapport : il est invisible depuis
un test ordinaire, d'où le sous-process dont on lit le vrai code de sortie.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_RACINE = Path(__file__).resolve().parent.parent


def test_un_qmimedata_python_au_presse_papiers_ne_fait_pas_planter_la_sortie():
    """Sans `pytest_sessionfinish` (conftest), ce test seul sort en SIGSEGV : il laisse
    un `QMimeData` Python comme dernier contenu du presse-papiers offscreen."""
    cible = ("tests/test_presse_papiers_windows.py"
             "::test_copier_fichier_pose_une_url_de_fichier")
    res = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-cov", "-p", "no:cacheprovider", cible],
        cwd=_RACINE, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert "1 passed" in res.stdout, res.stdout + res.stderr
    assert res.returncode == 0, f"code {res.returncode}\n{res.stdout}{res.stderr}"
