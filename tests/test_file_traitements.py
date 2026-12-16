"""File de traitements, partie pure (#16) : ordre, unicité, rangs, étapes, pause."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from debrief_meet.core import file_traitements as ft
from debrief_meet.core.erreurs_traitement import Categorie, ErreurTraitement
from debrief_meet.core.file_traitements import Ajout, Element, Etape, FileTraitements, Suite

TL, TM, LOC, CR = (Etape.TRANSCRIPTION_LOCALE, Etape.TRANSCRIPTION_MISTRAL,
                   Etape.LOCUTEURS, Etape.CR)


def _md(jour: int, slug: str = "") -> Path:
    return Path(f"/reunions/2026-01-{jour:02d}_10-00-00{slug}/transcription.md")


def _id(jour: int) -> str:
    return f"2026-01-{jour:02d}_10-00-00"


def _erreur(categorie: Categorie) -> ErreurTraitement:
    return ErreurTraitement(categorie, categorie.value)


@pytest.fixture
def file():
    return FileTraitements()


def _derouler(file) -> list[tuple[str, Etape]]:
    vus = []
    while (element := file.suivant()) is not None:
        vus.append((element.identite, element.etape))
        file.etape_reussie()
    return vus


def test_ordre_d_ajout_tous_types_meles(file):
    file.demander(_md(3), [CR])
    file.demander(_md(1), [TL])
    file.demander(_md(2), [LOC])
    assert _derouler(file) == [(_id(3), CR), (_id(1), TL), (_id(2), LOC)]


def test_une_reunion_attend_une_seule_fois(file):
    assert file.demander(_md(1), [TL]) is Ajout.AJOUTE
    assert file.demander(_md(1), [TL]) is Ajout.DEJA
    # Renommée entre-temps : même réunion.
    assert file.demander(_md(1, "_point-projet"), [TL]) is Ajout.DEJA
    assert len(file.en_attente()) == 1


def test_demander_le_cr_complete_sans_perdre_le_rang(file):
    file.demander(_md(1), [TL])
    file.demander(_md(2), [TL])
    file.demander(_md(3), [TL])
    assert file.demander(_md(1), [TL, CR], prompt="P") is Ajout.COMPLETE
    assert file.rang(_id(1)) == 1 and file.rang(_id(3)) == 3
    assert file.element(_id(1)).etapes == [TL, CR]
    assert file.element(_id(1)).prompt == "P"


def test_locuteurs_puis_cr_s_enchainent_dans_cet_ordre(file):
    file.demander(_md(1), [CR], prompt="P")
    file.demander(_md(1), [LOC])
    assert file.element(_id(1)).etapes == [LOC, CR]


def test_cr_qui_transcrit_remplace_la_transcription_mistral(file):
    """Sinon l'audio serait transcrit, donc payé, deux fois."""
    file.demander(_md(1), [TM])
    file.demander(_md(1), [CR], cr_transcrit=True)
    assert file.element(_id(1)).etapes == [CR]
    assert file.demander(_md(1), [TM]) is Ajout.DEJA


def test_cr_demande_pendant_la_transcription_part_en_fin_de_file(file):
    file.demander(_md(1), [TL])
    file.demander(_md(2), [TL])
    file.suivant()
    assert file.demander(_md(1), [TL, CR], prompt="P") is Ajout.AJOUTE
    assert file.rang(_id(1)) == 2
    assert file.element(_id(1)).etapes == [CR], "la transcription ne doit pas être refaite"
    assert file.demander(_md(1), [TL, CR], prompt="P") is Ajout.DEJA


def test_redemander_ce_qui_tourne_ne_fait_rien(file):
    file.demander(_md(1), [CR], prompt="P")
    file.suivant()
    assert file.demander(_md(1), [CR], prompt="P") is Ajout.DEJA
    assert file.demander(_md(1), [CR], prompt="autre") is Ajout.AJOUTE


def test_deux_etapes_s_enchainent_sans_rien_entre_elles(file):
    file.demander(_md(1), [TL, CR])
    file.demander(_md(2), [CR])
    assert _derouler(file) == [(_id(1), TL), (_id(1), CR), (_id(2), CR)]


def test_premiere_etape_en_echec_la_seconde_n_est_pas_tentee(file):
    file.demander(_md(1), [TL, CR])
    file.demander(_md(2), [CR])
    file.suivant()
    fin = file.etape_echouee(_erreur(Categorie.AUTRE))
    assert fin.finale and fin.non_faites == (CR,)
    assert _derouler(file) == [(_id(2), CR)]


def test_rang_ne_compte_pas_l_element_en_cours(file):
    for jour in (1, 2, 3):
        file.demander(_md(jour), [CR])
    file.suivant()
    assert file.rang(_id(1)) is None
    assert (file.rang(_id(2)), file.rang(_id(3))) == (1, 2)


def test_retirer_et_vider_laissent_le_traitement_en_cours(file):
    for jour in (1, 2, 3):
        file.demander(_md(jour), [CR])
    file.suivant()
    assert file.retirer(_id(2)) and not file.retirer(_id(2))
    assert file.rang(_id(3)) == 1
    assert file.vider() == 1
    assert file.en_cours.identite == _id(1)


# ── Échecs ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("categorie", list(Categorie))
def test_toute_categorie_a_une_regle(categorie):
    assert categorie in ft.SUITES, f"{categorie} : la file ne saurait pas quoi faire"


_ATTENDU = {
    "cle": Suite.PAUSE, "paiement": Suite.PAUSE, "modele": Suite.PAUSE, "reseau": Suite.PAUSE,
    "quota": Suite.PAUSE_SI_REPETE, "serveur": Suite.PAUSE_SI_REPETE,
    "aucun_audio": Suite.CONTINUER, "autre": Suite.CONTINUER,
}


@pytest.mark.parametrize("categorie", list(Categorie))
def test_effet_de_chaque_categorie(file, categorie):
    for jour in (1, 2, 3):
        file.demander(_md(jour), [CR])
    attendu = _ATTENDU[categorie.value]
    file.suivant()
    fin = file.etape_echouee(_erreur(categorie))
    if attendu is Suite.PAUSE:
        assert fin.pause and not fin.finale
        assert file.rang(_id(1)) == 1, "la réunion reste en tête"
        assert file.suivant() is None
        return
    assert not fin.pause and file.rang(_id(1)) is None
    assert file.suivant().identite == _id(2)
    fin = file.etape_echouee(_erreur(categorie))
    assert fin.pause is (attendu is Suite.PAUSE_SI_REPETE)
    assert fin.finale, "la dernière réunion échouée reste « Échec », relançable"
    assert (file.suivant() is None) is fin.pause


def test_429_succes_429_ne_met_pas_en_pause(file):
    for jour in (1, 2, 3, 4):
        file.demander(_md(jour), [CR])
    file.suivant(); file.etape_echouee(_erreur(Categorie.QUOTA))
    file.suivant(); file.etape_reussie()
    file.suivant()
    assert not file.etape_echouee(_erreur(Categorie.QUOTA)).pause
    assert file.suivant().identite == _id(4)


def test_saturation_sur_la_derniere_ne_met_pas_une_file_vide_en_pause(file):
    file.demander(_md(1), [CR]); file.demander(_md(2), [CR])
    for _ in range(2):
        file.suivant(); file.etape_echouee(_erreur(Categorie.QUOTA))
    assert file.pause is None
    file.suivant()
    assert file.clore().total == 2


@pytest.mark.parametrize("categorie", [Categorie.QUOTA, Categorie.CLE])
def test_reprise_qui_echoue_pareil_remet_en_pause_au_premier_essai(file, categorie):
    for jour in range(1, 6):
        file.demander(_md(jour), [CR])
    while file.pause is None:
        file.suivant(); file.etape_echouee(_erreur(categorie))
    file.reprendre()
    assert file.suivant() is not None
    assert file.etape_echouee(_erreur(categorie)).pause


def test_en_pause_on_ajoute_et_on_retire_mais_rien_ne_part(file):
    file.demander(_md(1), [CR])
    file.suivant(); file.etape_echouee(_erreur(Categorie.CLE))
    file.demander(_md(2), [TL])
    assert file.suivant() is None, "même un traitement local attend la reprise"
    file.retirer(_id(1))
    file.retirer(_id(2))
    assert file.pause is None, "une file vide n'est plus en pause"


def test_reprise_repart_de_l_etape_en_echec(file):
    file.demander(_md(1), [TL, CR])
    file.suivant(); file.etape_reussie()
    file.suivant(); file.etape_echouee(_erreur(Categorie.CLE))
    file.reprendre()
    assert _derouler(file) == [(_id(1), CR)]


def test_reunion_redemandee_pendant_son_traitement_puis_pause(file):
    file.demander(_md(1), [TM])
    file.suivant()
    file.demander(_md(1), [CR], prompt="P")
    file.etape_echouee(_erreur(Categorie.CLE))
    assert [e.etapes for e in file.en_attente()] == [[TM, CR]]


# ── Bilan et blocage ──────────────────────────────────────────────────────────

def test_bilan_compte_les_reunions(file):
    for jour in (1, 2, 3):
        file.demander(_md(jour), [TL, CR] if jour == 1 else [CR])
    file.suivant(); file.etape_reussie(); file.suivant(); file.etape_reussie()
    file.suivant(); file.etape_echouee(_erreur(Categorie.AUTRE))
    assert file.clore() is None
    assert file.taille_lot() == 3
    file.suivant(); file.etape_reussie(); file.suivant()
    bilan = file.clore()
    assert bilan.total == 3 and bilan.echecs == (_md(2),)
    assert file.taille_lot() == 0


def test_element_bloque_laisse_passer_les_suivants(file):
    file.demander(_md(1), [TL]); file.demander(_md(2), [CR])
    assert file.suivant(lambda e: e.locale).identite == _id(2)
    file.etape_reussie()
    assert file.suivant(lambda e: e.locale) is None
    assert file.clore() is None
    assert file.suivant().identite == _id(1)


@pytest.mark.parametrize("etapes, transcrit, texte", [
    ([TL], False, "Transcription"), ([TM], False, "Transcription"),
    ([CR], False, "Compte-rendu"), ([CR], True, "Transcription, puis compte-rendu"),
    ([TL, CR], False, "Transcription, puis compte-rendu"),
    ([TL, LOC, CR], False, "Transcription, locuteurs, puis compte-rendu"),
])
def test_objectif_lisible(etapes, transcrit, texte):
    assert ft.objectif(Element(_md(1), etapes, cr_transcrit=transcrit)) == texte


def test_module_sans_qt_ni_os():
    arbre = ast.parse(Path(ft.__file__).read_text(encoding="utf-8"))
    modules = {a.name for n in ast.walk(arbre) if isinstance(n, ast.Import) for a in n.names}
    modules |= {n.module for n in ast.walk(arbre) if isinstance(n, ast.ImportFrom)}
    assert not [m for m in modules if m.startswith(("PySide6", "debrief_meet.ui",
                                                    "debrief_meet.platform"))]
