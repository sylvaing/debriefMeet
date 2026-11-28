"""Rendu offscreen des écrans de la refonte d'interface (docs/54), pour comparaison
visuelle avec la maquette.

Usage :
    QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/rendu_refonte.py \
        --chantier 1 --sortie .maquette-refonte/rendus/chantier-1

Les données sont **factices** (titres de la maquette, aucune donnée réelle) et vivent
dans un dossier temporaire : la config et les réunions de l'utilisateur ne sont
jamais lues ni écrites. Chaque chantier ajoute sa fonction `_rendre_chantier_N` et
l'enregistre dans `CHANTIERS`, pour que les vérifications suivantes puissent rejouer
les rendus des chantiers précédents.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

# Titres repris de la maquette (`Main.dc.html`) — aucune réunion réelle.
_REUNIONS_DEMO = (
    (datetime(2026, 11, 27, 9, 30), "Point hebdo commerce", True),
    (datetime(2026, 11, 26, 14, 0), None, False),
    (datetime(2026, 11, 24, 16, 0), "Comité produit", True),
    (datetime(2026, 11, 20, 11, 0), "Revue pipe T4", False),
)


def _peupler_reunions(dossier: Path) -> None:
    from debrief_meet.core.fichiers import chemin_reunion, definir_titre

    for debut, titre, avec_cr in _REUNIONS_DEMO:
        md = chemin_reunion(dossier, debut)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(f"# Réunion — {debut:%Y-%m-%d %H:%M}\n\ntranscription\n",
                      encoding="utf-8")
        if titre:
            definir_titre(md, titre)
        if avec_cr:
            md.with_name("CR.md").write_text("**Compte-rendu**\n", encoding="utf-8")


def _config_demo(racine: Path, mode: str):
    from debrief_meet.core.config import Config

    cfg = Config(chemin=racine / "config.json")
    cfg.set("dossier_reunions", str(racine / "reunions"))
    cfg.set("mode_transcription", mode)
    cfg.set("accueil_fait", True)
    return cfg


def _rendre_menu(menu, chemin: Path) -> None:
    """Un `QMenu` n'a pas de taille tant qu'il n'est pas montré : on l'ajuste à son
    `sizeHint` avant le `grab()` (pas de `show()`, cf. tests de la fenêtre)."""
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    menu.grab().save(str(chemin))


def _rendre_chantier_1(sortie: Path, racine: Path) -> list[Path]:
    """Retrait Dictée/Journal : fenêtre principale et menu du tray, dans les DEUX
    modes — le mode local est celui où les onglets et entrées existaient."""
    from debrief_meet.core import mode_transcription
    from debrief_meet.core.modes import MachineEtats
    from debrief_meet.ui.fenetre_principale import FenetrePrincipale
    from debrief_meet.ui.tray import IconeTray

    rendus: list[Path] = []
    _peupler_reunions(racine / "reunions")
    for mode in (mode_transcription.LOCAL, mode_transcription.DISTANT):
        cfg = _config_demo(racine, mode)
        mode_transcription.initialiser(cfg)
        machine = MachineEtats()
        fenetre = FenetrePrincipale(machine, cfg)
        fenetre.resize(1000, 660)
        chemin = sortie / f"fenetre_principale_{mode}.png"
        fenetre.grab().save(str(chemin))
        rendus.append(chemin)

        tray = IconeTray(machine, cfg, fenetre_principale=fenetre)
        chemin = sortie / f"tray_menu_{mode}.png"
        _rendre_menu(tray._menu, chemin)
        rendus.append(chemin)

        # Préférences : les 3 sections qui portaient la Dictée/le Journal (note du
        # mode local, dossier Journal, raccourcis Dictée/Journal).
        fenetre.afficher_preferences()
        nav = fenetre._preferences_view._nav
        for titre in ("Transcription", "Dossiers", "Raccourcis"):
            nav.setCurrentRow(next(i for i in range(nav.count()) if nav.item(i).text() == titre))
            chemin = sortie / f"preferences_{titre.lower()}_{mode}.png"
            fenetre.grab().save(str(chemin))
            rendus.append(chemin)
        fenetre._recording_controller._timer.stop()
    return rendus


CHANTIERS = {
    "1": _rendre_chantier_1,
}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--chantier", required=True, choices=sorted(CHANTIERS))
    p.add_argument("--sortie", required=True, type=Path)
    args = p.parse_args()

    app = QApplication.instance() or QApplication(sys.argv)
    from debrief_meet.ui.polices import charger_polices
    from debrief_meet.ui.theme import charger_theme
    charger_polices(app)
    charger_theme(app)

    args.sortie.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rendu-refonte-") as tmp:
        for chemin in CHANTIERS[args.chantier](args.sortie, Path(tmp)):
            print(chemin)


if __name__ == "__main__":
    main()
