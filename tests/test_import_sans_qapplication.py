"""Aucun objet Qt dépendant du thème de plateforme ne se construit à l'IMPORT.

`QKeySequence(QKeySequence.StandardKey.…)` lit les raccourcis du thème de
plateforme, qui n'existe qu'une fois `QApplication` créée : construit au niveau
module, il segfaultait sous Linux dès l'import de `ui/reunion_view.py` (gate pytest
de la CI, 2026-11-28) — sans effet sur macOS, d'où un contrôle STATIQUE plutôt qu'un
test d'exécution, qui resterait vert sur le poste de dev."""
from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "debrief_meet"


def _appels_au_niveau_module(arbre: ast.Module):
    """Nœuds évalués à l'import : tout sauf les corps de fonctions (les corps de
    classes, eux, sont évalués à l'import)."""
    pile = list(arbre.body)
    while pile:
        noeud = pile.pop()
        if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield noeud
        pile.extend(ast.iter_child_nodes(noeud))


def test_aucun_standardkey_construit_a_l_import():
    fautifs = []
    for fichier in sorted(SRC.rglob("*.py")):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"))
        for noeud in _appels_au_niveau_module(arbre):
            if (isinstance(noeud, ast.Attribute) and noeud.attr == "StandardKey"):
                fautifs.append(f"{fichier.relative_to(SRC)}:{noeud.lineno}")
    assert not fautifs, f"StandardKey évalué à l'import : {fautifs}"
