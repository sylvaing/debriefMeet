"""Tests — une réunion importée dans la page Réunions (#25, #26) : aperçu horodaté,
pastille, actions propres à un enregistrement sans locuteurs."""
from __future__ import annotations

from datetime import datetime

import pytest

from debrief_meet.core.fichiers import (
    EcrivainReunion,
    chemin_reunion,
    marquer_importee,
)
from debrief_meet.core.modes import MachineEtats
from debrief_meet.ui.panneau_reunion import ONGLET_TRANSCRIPTION, apercu_import
from debrief_meet.ui.reunion_view import ReunionView


def reunion_importee(dossier, *, texte: str | None = None, titre="Point projet"):
    debut = datetime(2026, 11, 19, 14, 30)
    md = chemin_reunion(dossier, debut, titre)
    md.parent.mkdir(parents=True)
    (md.parent / "import.opus").write_bytes(b"x")
    EcrivainReunion(md, debut).creer_placeholder_import(titre, 3120)
    if texte is not None:
        md.write_text(f"# {titre}\n\n> Audio importé — locuteurs non identifiés.\n\n---\n\n"
                      f"{texte}\n", encoding="utf-8")
        marquer_importee(md)
    return md


@pytest.fixture
def dossier(config_tmp, tmp_path):
    racine = tmp_path / "reunions"
    racine.mkdir()
    config_tmp.set("dossier_reunions", str(racine))
    return racine


def _vue(qtbot, config, **kw) -> ReunionView:
    vue = ReunionView(config, MachineEtats(), **kw)
    qtbot.addWidget(vue)
    return vue


TEXTE = "**[00:00]** Bonjour & bienvenue.\n\n**[1:02:15]** Fin <merci>."


def test_apercu_positions_a_part_et_texte_echappe(qtbot, config_tmp, dossier):
    reunion_importee(dossier, texte=TEXTE)
    vue = _vue(qtbot, config_tmp)
    vue._panneau.choisir_onglet(ONGLET_TRANSCRIPTION)
    affiche = [l for l in vue._panneau.apercu.toPlainText().splitlines() if l.strip()]
    assert affiche == ["Audio importé : les propos ne sont attribués à personne.",
                       "00:00", "Bonjour & bienvenue.", "1:02:15", "Fin <merci>."]


def test_apercu_sans_positions_ni_perte_de_texte():
    rendu = apercu_import("> **Participants** : Alix\n\n---\n\nligne 1\nligne 2")
    assert "Alix" in rendu and "ligne 1<br>ligne 2" in rendu


# ── Pastille et actions (#26) ───────────────────────────────────────────────────

def _pastille(vue):
    from PySide6.QtWidgets import QFrame
    return vue._panneau.findChild(QFrame, "pastilleImport")


def test_pastille_seulement_sur_une_reunion_importee(qtbot, config_tmp, dossier):
    md = reunion_importee(dossier)
    vue = _vue(qtbot, config_tmp)
    vue.show()
    assert _pastille(vue).isVisible()               # même sans BlueMind configuré
    (md.parent / "import.opus").rename(md.parent / "moi.opus")
    md.write_text("# Point projet\n\ntexte\n", encoding="utf-8")
    vue.recharger()
    assert _pastille(vue) is None


def test_pas_d_identification_des_locuteurs_sur_un_import(qtbot, config_tmp, dossier, mode_local):
    from tests.test_reunion_view import FauxGestionnaire
    md = reunion_importee(dossier, texte=TEXTE)
    vue = _vue(qtbot, config_tmp, gestionnaire=FauxGestionnaire())
    assert not vue._panneau.locuteurs.isVisibleTo(vue)
    (md.parent / "import.opus").rename(md.parent / "moi.opus")      # témoin : enregistrée
    md.write_text("# Point projet\n\n**Moi :** texte\n", encoding="utf-8")
    vue.recharger()
    assert vue._panneau.locuteurs.isVisibleTo(vue)


def test_import_silencieux_bandeau_propre(qtbot, config_tmp, dossier, mode_local):
    from debrief_meet.core.erreurs_traitement import ErreurAucunAudio, classer
    from debrief_meet.ui import actions_reunion as A
    md = reunion_importee(dossier)
    vue = _vue(qtbot, config_tmp)
    vue._modele.definir_echec(md, A.EchecReunion(
        A.TACHE_TRANSCRIPTION_LOCALE, classer(ErreurAucunAudio("silence"))))
    vue.recharger()
    assert vue._panneau.bandeau.titre.text() == "Aucun son exploitable dans ce fichier"
    assert [b.text() for b in vue._panneau.boutons_echec] == ["Supprimer la réunion"]
