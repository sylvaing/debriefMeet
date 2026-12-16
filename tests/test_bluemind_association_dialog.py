"""Feuille d'association BlueMind (docs/54 §4.6) : attente intégrée de la resynchro,
liste avec l'événement qui chevauche marqué, « aucun événement » + « Voir toute la
journée », sorties « Associer » / « Associer et générer » / « Générer sans associer »,
compteur et pré-cochage à seuil (docs/50).

Tests d'EFFET : on clique les vrais boutons et on constate la page affichée, le sidecar
écrit, le dossier renommé. Aucun réseau : une fausse synchro (mêmes signaux et
prédicats que `SynchroCalendrier`) finit quand le test le décide.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from debrief_meet.core.bluemind import association
from debrief_meet.core.bluemind.participants import MARQUEUR_DEBUT
from debrief_meet.core.bluemind.store import Evenement, StoreCalendrier
from debrief_meet.core.fichiers import definir_duree
from debrief_meet.ui import bluemind_association as ba
from debrief_meet.ui.bluemind_association import (
    PAGE_ATTENTE,
    PAGE_LISTE,
    PAGE_VIDE,
    DialogAssociationBluemind,
    fenetre_par_defaut,
)

JOUR = datetime(2026, 11, 26)
DEBUT_ENR = JOUR.replace(hour=14)              # « Réunion du 26 nov. 14:00 », 1 h 12


class FausseSynchro(QObject):
    """Miroir de `SynchroCalendrier` réduit à ce que consomme la feuille."""

    terminee = Signal(int)
    echouee = Signal(str)

    def __init__(self, configuree=True, demarre=True, deja_en_cours=False):
        super().__init__()
        self._configuree = configuree
        self._demarre = demarre
        self._en_cours = deja_en_cours
        self.declenchements = 0

    def configuree(self):
        return self._configuree

    def en_cours(self):
        return self._en_cours

    def synchroniser_si_necessaire(self):
        self.declenchements += 1
        if not self._demarre or self._en_cours:
            return False
        self._en_cours = True
        return True

    def finir(self, issue="terminee"):
        self._en_cours = False
        if issue == "terminee":
            self.terminee.emit(3)
        else:
            self.echouee.emit("réseau injoignable")


def _evt(uid, titre, debut: datetime, minutes=60, invites=None, organisateur=None):
    ms = int(debut.timestamp() * 1000)
    return Evenement(
        uid=uid, cal_uid="calendar:Default:u1", debut_ms=ms, fin_ms=ms + minutes * 60_000,
        journee_entiere=False, titre=titre, lieu="",
        organisateur=organisateur if organisateur is not None else
            {"nom": "Moi", "email": "moi@example.com", "part_status": None},
        invites=invites if invites is not None else [
            {"nom": "Dario", "email": "dario@example.com", "part_status": "Accepted"},
            {"nom": "Sasha", "email": "sasha@example.com", "part_status": "Declined"},
        ],
    )


#: Les 3 événements de la maquette (un qui chevauche) + un hors de la plage 13 h-16 h.
EVT_DEMO = lambda: _evt("evt-demo", "Démo portail — prospect", DEBUT_ENR)          # noqa: E731
EVT_AVANT_VENTE = lambda: _evt("evt-av", "Point avant-vente",                       # noqa: E731
                               JOUR.replace(hour=12, minute=30), 30)
EVT_DEJEUNER = lambda: _evt("evt-dej", "Déjeuner partenaires", JOUR.replace(hour=12), 90)  # noqa: E731
EVT_MATIN = lambda: _evt("evt-matin", "Point marketing", JOUR.replace(hour=9))      # noqa: E731


def _store(tmp_path, evenements=()):
    store = StoreCalendrier(tmp_path / "bm.sqlite3")
    if evenements:
        store.upsert_evenements(list(evenements))
    return store


def _md(tmp_path, nom="2026-11-26_14-00-00", titre=None, minutes=72):
    dossier = tmp_path / "reunions" / nom
    dossier.mkdir(parents=True)
    md = dossier / "transcription.md"
    entete = titre or "Réunion — 2026-11-26 14:00"
    md.write_text(f"# {entete}\n\nTranscription\n", encoding="utf-8")
    definir_duree(md, minutes * 60)
    return md


def _feuille(tmp_path, evenements=(), synchro=None, contexte_cr=False, md=None, **kw):
    md = md or _md(tmp_path)
    dlg = DialogAssociationBluemind(md, _store(tmp_path, evenements), synchro=synchro,
                                    contexte_cr=contexte_cr, **kw)
    return dlg, md


def _bouton(dlg, label):
    return next((b for b in dlg.findChildren(QPushButton)
                 if b.text() == label and not b.isHidden()), None)


def _visible(widget) -> bool:
    return widget is not None and not widget.isHidden()


def _textes(dlg):
    return [l.text() for l in dlg.findChildren(QLabel) if l.isVisibleTo(dlg)]


def _coches(dlg):
    return {p.get("email"): check.isChecked() for check, p in dlg._checks_invites}


# ── Attente intégrée de la resynchro ───────────────────────────────────────────

def test_attente_affichee_puis_remplacee_par_la_liste(qapp, tmp_path):
    synchro = FausseSynchro()
    md = _md(tmp_path)
    store = _store(tmp_path)
    dlg = DialogAssociationBluemind(md, store, synchro=synchro)
    dlg.demarrer()
    assert synchro.declenchements == 1
    assert dlg.page == PAGE_ATTENTE
    assert dlg.texte_attente.text() == ("Recherche des événements du jeudi 26 novembre "
                                        "dans votre agenda BlueMind…")
    assert _visible(dlg.bouton_annuler)
    assert not _visible(dlg.bouton_associer)
    # La synchro apporte l'événement, puis rend la main : la liste remplace l'attente.
    store.upsert_evenements([EVT_DEMO()])
    synchro.finir("terminee")
    assert dlg.page == PAGE_LISTE
    assert [l.evenement.uid for l in dlg._lignes] == ["evt-demo"]
    assert dlg.synchro_attendue is True


def test_attente_demarree_a_l_affichage(qapp, tmp_path):
    synchro = FausseSynchro()
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()], synchro=synchro)
    assert synchro.declenchements == 0          # rien avant l'affichage
    dlg.show()
    assert synchro.declenchements == 1
    assert dlg.page == PAGE_ATTENTE
    synchro.finir()
    dlg.done(0)


def test_sync_en_echec_liste_la_replique_avec_une_mention(qapp, tmp_path):
    synchro = FausseSynchro()
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()], synchro=synchro)
    dlg.demarrer()
    synchro.finir("echec")
    assert dlg.page == PAGE_LISTE
    alerte = dlg.findChild(QLabel, "alerteSync")
    assert _visible(alerte) and "incomplète" in alerte.text()


def test_sync_en_echec_sans_evenement_dit_l_agenda_injoignable(qapp, tmp_path):
    synchro = FausseSynchro()
    dlg, _ = _feuille(tmp_path, [], synchro=synchro, contexte_cr=True)
    dlg.demarrer()
    synchro.finir("echec")
    assert dlg.page == PAGE_VIDE
    assert dlg.titre.text() == "Agenda BlueMind injoignable"
    assert "synchronisation a échoué" in dlg.sous_titre.text()
    assert _visible(_bouton(dlg, "Générer sans associer"))


def test_sync_non_configuree_liste_directement(qapp, tmp_path):
    synchro = FausseSynchro(configuree=False)
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()], synchro=synchro)
    dlg.demarrer()
    assert synchro.declenchements == 0
    assert dlg.page == PAGE_LISTE
    assert dlg.synchro_attendue is False


def test_sync_qui_ne_demarre_pas_liste_directement(qapp, tmp_path):
    """Configuration invalide (ni démarrée ni en cours) : rien à attendre."""
    synchro = FausseSynchro(demarre=False)
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()], synchro=synchro)
    dlg.demarrer()
    assert dlg.page == PAGE_LISTE


def test_sync_deja_en_cours_est_rejointe(qapp, tmp_path):
    synchro = FausseSynchro(deja_en_cours=True)
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()], synchro=synchro)
    dlg.demarrer()
    assert dlg.page == PAGE_ATTENTE             # on attend celle qui tourne
    synchro.finir()
    assert dlg.page == PAGE_LISTE


def test_garde_de_temps_liste_la_replique(qapp, tmp_path):
    synchro = FausseSynchro()
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()], synchro=synchro, timeout_ms=20)
    dlg.demarrer()
    assert dlg.page == PAGE_ATTENTE
    # Attente bornée plutôt qu'un délai fixe : 80 ms ne suffisaient pas au runner
    # macOS de la CI (2026-11-28) pour qu'une garde de 20 ms tire.
    for _ in range(100):                       # 2 s au plus, par pas de 20 ms
        if dlg.page == PAGE_LISTE:
            break
        QTest.qWait(20)
    assert dlg.page == PAGE_LISTE
    # Une fin tardive ne recharge plus rien (signaux coupés).
    dlg._lignes[0].setObjectName("marque")
    synchro.finir()
    assert dlg._lignes[0].objectName() == "marque"


def test_annuler_pendant_l_attente(qapp, tmp_path):
    synchro = FausseSynchro()
    dlg, md = _feuille(tmp_path, [EVT_DEMO()], synchro=synchro)
    dlg.demarrer()
    dlg.bouton_annuler.click()
    assert dlg.result() == dlg.DialogCode.Rejected
    synchro.finir()                              # ne doit plus toucher la feuille
    assert dlg.page == PAGE_ATTENTE
    assert association.lire(md) is None


# ── Liste : chevauchement marqué, choix ─────────────────────────────────────────

def test_l_evenement_qui_chevauche_est_marque_et_choisi(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_AVANT_VENTE(), EVT_DEJEUNER(), EVT_DEMO()])
    dlg.demarrer()
    assert dlg.page == PAGE_LISTE
    uids = [l.evenement.uid for l in dlg._lignes]
    assert uids[0] == "evt-demo"                 # celui qui chevauche en tête
    assert set(uids) == {"evt-demo", "evt-av", "evt-dej"}
    marquees = [l.evenement.uid for l in dlg._lignes if _visible(l.pastille)]
    assert marquees == ["evt-demo"]
    assert dlg._lignes[0].pastille.text() == "chevauche l'enregistrement"
    assert dlg.ligne_de("evt-demo").radio.isChecked()
    assert dlg.bouton_associer.isEnabled()
    assert dlg.check_renommer.text() == "Renommer la réunion « Démo portail — prospect »"


def test_horaire_et_nombre_d_invites(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()])
    dlg.demarrer()
    assert "14:00 – 15:00 · 3 invités" in _textes(dlg)


def test_clic_sur_une_autre_ligne_change_d_evenement(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_AVANT_VENTE(), EVT_DEMO()])
    dlg.demarrer()
    ligne = dlg.ligne_de("evt-av")
    QTest.mouseClick(ligne, Qt.MouseButton.LeftButton, pos=QPoint(200, 10))
    assert ligne.radio.isChecked()
    assert not dlg.ligne_de("evt-demo").radio.isChecked()
    assert dlg.check_renommer.text() == "Renommer la réunion « Point avant-vente »"
    assert len(dlg._checks_invites) == 3


def test_lien_voir_toute_la_journee_sous_la_liste(qapp, tmp_path):
    """Des événements du jour hors de la plage : on peut élargir depuis la liste aussi."""
    dlg, _ = _feuille(tmp_path, [EVT_DEMO(), EVT_MATIN()])
    dlg.demarrer()
    assert [l.evenement.uid for l in dlg._lignes] == ["evt-demo"]
    lien = dlg.findChild(QPushButton, "lienJourneeListe")
    assert _visible(lien)
    lien.click()
    assert {l.evenement.uid for l in dlg._lignes} == {"evt-demo", "evt-matin"}
    assert dlg.ligne_de("evt-demo").radio.isChecked()      # le choix suit le chevauchement


def test_evenement_d_un_autre_jour_jamais_liste(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [_evt("veille", "Veille", DEBUT_ENR - timedelta(days=1))])
    dlg.demarrer()
    assert dlg.page == PAGE_VIDE


def test_changer_d_evenement_preselectionne_l_associe(qapp, tmp_path):
    """Clic sur les participants d'une réunion associée : l'événement actuel est choisi,
    et le titre (déjà celui de l'événement) n'est pas renommé par défaut."""
    md = _md(tmp_path, titre="Point avant-vente")
    association.ecrire(md, association.Association(
        event_uid="evt-av", cal_uid="cal", titre="Point avant-vente",
        debut="2026-11-26T12:30:00", invites=[]))
    dlg, _ = _feuille(tmp_path, [EVT_DEMO(), EVT_AVANT_VENTE()], md=md)
    dlg.demarrer()
    assert dlg.ligne_de("evt-av").radio.isChecked()
    assert dlg.check_renommer.isChecked() is False


# ── Aucun événement ─────────────────────────────────────────────────────────────

def test_aucun_evenement_a_cette_heure(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_MATIN()])
    dlg.demarrer()
    assert dlg.page == PAGE_VIDE
    assert dlg.titre.text() == "Aucun événement à cette heure-là"
    assert dlg.sous_titre.text() == ("Votre agenda BlueMind n'a aucun événement le jeudi "
                                     "26 novembre entre 13\u00a0h et 16\u00a0h.")
    assert _visible(_bouton(dlg, "Voir toute la journée"))
    assert _visible(dlg.bouton_annuler)
    assert _bouton(dlg, "Générer sans associer") is None       # hors flux CR
    assert not _visible(dlg.bouton_associer)


def test_voir_toute_la_journee_elargit_a_tout_le_jour(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_MATIN(), _evt("soir", "Point du soir",
                                                   JOUR.replace(hour=18))])
    dlg.demarrer()
    _bouton(dlg, "Voir toute la journée").click()
    assert dlg.page == PAGE_LISTE
    assert [l.evenement.uid for l in dlg._lignes] == ["evt-matin", "soir"]
    # Rien ne chevauche : aucun choix imposé, « Associer » attend un clic.
    assert not any(l.radio.isChecked() for l in dlg._lignes)
    assert dlg.bouton_associer.isEnabled() is False
    dlg._lignes[1].radio.click()
    assert dlg.bouton_associer.isEnabled() is True
    assert _bouton(dlg, "Voir toute la journée") is None       # déjà toute la journée


def test_aucun_evenement_de_la_journee(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [], contexte_cr=True)
    dlg.demarrer()
    assert dlg.titre.text() == "Aucun événement ce jour-là"
    assert dlg.sous_titre.text() == "Votre agenda BlueMind n'a aucun événement le jeudi 26 novembre."
    assert _bouton(dlg, "Voir toute la journée") is None


def test_avant_cr_aucun_evenement_generer_sans_associer(qapp, tmp_path):
    dlg, md = _feuille(tmp_path, [EVT_MATIN()], contexte_cr=True)
    dlg.demarrer()
    bouton = _bouton(dlg, "Générer sans associer")
    assert bouton is dlg.bouton_sans and bouton.objectName() == "primary"
    bouton.click()
    assert dlg.result() == dlg.DialogCode.Accepted
    assert dlg.association_ignoree is True
    assert association.lire(md) is None


def test_fenetre_par_defaut_arrondie_a_l_heure():
    assert fenetre_par_defaut(DEBUT_ENR, 72 * 60) == (JOUR.replace(hour=13), JOUR.replace(hour=16))
    assert fenetre_par_defaut(JOUR.replace(hour=9, minute=30), 0) == (
        JOUR.replace(hour=8), JOUR.replace(hour=11))


# ── Avant le CR : libellés et sorties ───────────────────────────────────────────

def test_libelles_hors_cr(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()])
    dlg.demarrer()
    assert dlg.titre.text() == "Associer à un événement"
    assert dlg.sous_titre.text() == "Événements BlueMind du jeudi 26 novembre."
    assert dlg.bouton_associer.text() == "Associer"
    assert _bouton(dlg, "Générer sans associer") is None


def test_libelles_avant_cr(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()], contexte_cr=True)
    dlg.demarrer()
    assert dlg.titre.text() == "Associer avant de générer le CR ?"
    assert dlg.sous_titre.text() == ("Les participants cochés seront nommés dans le CR. "
                                     "Événements BlueMind du jeudi 26 novembre.")
    assert dlg.bouton_associer.text() == "Associer et générer"
    assert _bouton(dlg, "Générer sans associer") is dlg.bouton_sans_lien


def test_avant_cr_generer_sans_associer_depuis_la_liste(qapp, tmp_path):
    dlg, md = _feuille(tmp_path, [EVT_DEMO()], contexte_cr=True)
    dlg.demarrer()
    dlg.bouton_sans_lien.click()
    assert dlg.result() == dlg.DialogCode.Accepted and dlg.association_ignoree
    assert association.lire(md) is None


def test_associer_et_generer_associe_et_renomme(qapp, tmp_path):
    dlg, md = _feuille(tmp_path, [EVT_DEMO()], contexte_cr=True)
    dlg.demarrer()
    assert dlg.check_renommer.isChecked()        # titre par défaut → renommer proposé
    dlg.bouton_associer.click()
    assert dlg.result() == dlg.DialogCode.Accepted
    assert dlg.association_ignoree is False
    assert dlg.chemin_md.parent.name == "2026-11-26_14-00-00_Démo-portail-prospect"
    assert not md.exists()
    asso = association.lire(dlg.chemin_md)
    assert asso.event_uid == "evt-demo"
    texte = dlg.chemin_md.read_text(encoding="utf-8")
    assert texte.startswith("# Démo portail — prospect")
    assert MARQUEUR_DEBUT in texte


def test_associer_sans_renommer_garde_le_chemin(qapp, tmp_path):
    dlg, md = _feuille(tmp_path, [EVT_DEMO()])
    dlg.demarrer()
    dlg.check_renommer.setChecked(False)
    dlg.bouton_associer.click()
    assert dlg.chemin_md == md
    assert association.lire(md).event_uid == "evt-demo"


def test_titre_saisi_pas_renomme_par_defaut(qapp, tmp_path):
    dlg, md = _feuille(tmp_path, [EVT_DEMO()], md=_md(tmp_path, titre="Mon titre perso"))
    dlg.demarrer()
    assert dlg.check_renommer.isChecked() is False
    dlg.bouton_associer.click()
    assert "# Mon titre perso" in md.read_text(encoding="utf-8")


def test_decocher_un_invite_l_exclut_du_bloc(qapp, tmp_path):
    dlg, md = _feuille(tmp_path, [EVT_DEMO()])
    dlg.demarrer()
    dlg.check_renommer.setChecked(False)
    for check, p in dlg._checks_invites:
        if p.get("email") == "sasha@example.com":
            check.setChecked(False)
    dlg.bouton_associer.click()
    texte = md.read_text(encoding="utf-8")
    assert "Dario" in texte and "Sasha" not in texte
    sasha = [i for i in association.lire(md).invites if i.email == "sasha@example.com"][0]
    assert sasha.coche is False


# ── Compteur + pré-cochage à seuil (docs/50, inchangé) ──────────────────────────

def _invites(n: int, statut: str = "NeedsAction"):
    return [{"nom": f"Invité {i}", "email": f"invite{i}@example.com", "part_status": statut}
            for i in range(n)]


def test_jusqu_au_seuil_tout_est_coche(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [_evt("e", "Équipe", DEBUT_ENR, invites=_invites(7))])
    dlg.demarrer()
    assert len(dlg._checks_invites) == ba.SEUIL_PRECOCHAGE
    assert all(_coches(dlg).values())
    assert dlg._libelle_participants.text() == "PARTICIPANTS (8/8)"


def test_au_dela_du_seuil_seuls_organisateur_et_acceptes(qapp, tmp_path):
    invites = _invites(6) + [
        {"nom": "Oui", "email": "oui@example.com", "part_status": "Accepted"},
        {"nom": "Non", "email": "non@example.com", "part_status": "Declined"},
    ]
    dlg, _ = _feuille(tmp_path, [_evt("e", "Gros", DEBUT_ENR, invites=invites)])
    dlg.demarrer()
    coches = _coches(dlg)
    assert len(coches) == 9
    assert coches["moi@example.com"] is True                # organisateur
    assert coches["oui@example.com"] is True
    assert coches["non@example.com"] is False
    assert coches["invite0@example.com"] is False
    assert dlg._libelle_participants.text() == "PARTICIPANTS (2/9)"


def test_mapping_des_statuts_fige(qapp, tmp_path):
    invites = _invites(5) + [
        {"nom": "A", "email": "accepted@example.com", "part_status": "Accepted"},
        {"nom": "T", "email": "tentative@example.com", "part_status": "Tentative"},
        {"nom": "D", "email": "declined@example.com", "part_status": "Declined"},
        {"nom": "N", "email": "none@example.com", "part_status": None},
    ]
    dlg, _ = _feuille(tmp_path, [_evt("e", "Gros", DEBUT_ENR, invites=invites)])
    dlg.demarrer()
    coches = _coches(dlg)
    assert coches["accepted@example.com"] is True
    assert coches["tentative@example.com"] is False
    assert coches["declined@example.com"] is False
    assert coches["none@example.com"] is False


def test_bascule_tout_decocher_puis_tout_cocher(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()])
    dlg.demarrer()
    assert dlg._libelle_participants.text() == "PARTICIPANTS (3/3)"
    assert dlg._bouton_tout.text() == "Tout décocher"
    dlg._bouton_tout.click()
    assert not any(_coches(dlg).values())
    assert dlg._libelle_participants.text() == "PARTICIPANTS (0/3)"
    dlg._bouton_tout.click()
    assert all(_coches(dlg).values())


def test_compteur_suit_une_case_decochee_a_la_main(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()])
    dlg.demarrer()
    dlg._checks_invites[1][0].setChecked(False)
    assert dlg._libelle_participants.text() == "PARTICIPANTS (2/3)"
    assert dlg._bouton_tout.text() == "Tout cocher"


def test_changer_d_evenement_reconstruit_les_participants(qapp, tmp_path):
    from PySide6.QtCore import QCoreApplication, QEvent

    autre = _evt("evt-av", "Point avant-vente", JOUR.replace(hour=12, minute=30), 30,
                 invites=[{"nom": "Bastien", "email": "b@example.com", "part_status": "Accepted"}])
    dlg, _ = _feuille(tmp_path, [EVT_DEMO(), autre])
    dlg.demarrer()
    dlg.ligne_de("evt-av").radio.click()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert dlg._libelle_participants.text() == "PARTICIPANTS (2/2)"
    bascules = [b for b in dlg._bloc_participants.findChildren(QPushButton)
                if b.text() in ("Tout cocher", "Tout décocher")]
    assert len(bascules) == 1


def test_overlay_enfant_de_la_fenetre(qapp, tmp_path):
    """docs/50 : la feuille est un widget enfant de la fenêtre hôte, pas une fenêtre."""
    hote = QWidget()
    hote.resize(1280, 800)
    md = _md(tmp_path)
    dlg = DialogAssociationBluemind(md, _store(tmp_path, [EVT_DEMO()]), hote)
    assert dlg.parent() is hote
    assert not dlg.isWindow()


@pytest.mark.parametrize("contexte_cr", [False, True])
def test_annuler_ne_rien_ecrire(qapp, tmp_path, contexte_cr):
    dlg, md = _feuille(tmp_path, [EVT_DEMO()], contexte_cr=contexte_cr)
    dlg.demarrer()
    dlg.bouton_annuler.click()
    assert dlg.result() == dlg.DialogCode.Rejected
    assert dlg.association_ignoree is False
    assert association.lire(md) is None


# ── Débordement horizontal : rien ne sort de la carte ──────────────────────────

NOM_LONG = "CHARPENTIER-DESCHAMPS Maximilien DIRECTION/OPERATIONS"


def _feuille_large(qapp, tmp_path, titre, invites):
    from debrief_meet.ui.theme import charger_theme

    style = qapp.styleSheet()
    charger_theme(qapp)                    # tailles réelles des cases et des polices
    hote = QWidget()
    hote.resize(1100, 800)
    hote.show()
    evt = _evt("e", titre, DEBUT_ENR, invites=invites,
               organisateur={"nom": NOM_LONG, "email": "o@example.com", "part_status": None})
    dlg = DialogAssociationBluemind(_md(tmp_path), _store(tmp_path, [evt]), hote)
    dlg.show()
    for _ in range(3):
        qapp.processEvents()
    return hote, dlg, lambda: (hote.close(), qapp.setStyleSheet(style))


@pytest.mark.parametrize("titre", ["Comité de pilotage trimestriel " * 5, "X" * 200])
def test_textes_longs_ne_sortent_pas_de_la_carte(qapp, tmp_path, titre):
    invites = [{"nom": f"{NOM_LONG} {i}", "email": f"i{i}@example.com", "part_status": s}
               for i, s in enumerate(["Accepted", "Declined", "Tentative", "NeedsAction"])]
    _hote, dlg, fermer = _feuille_large(qapp, tmp_path, titre, invites)
    try:
        largeur = dlg._page_liste.viewport().width()
        assert dlg._contenu_liste.width() == largeur
        for w in dlg._contenu_liste.findChildren(QWidget):
            if w.isVisibleTo(dlg._contenu_liste):
                droite = w.mapTo(dlg._contenu_liste, QPoint(w.width(), 0)).x()
                assert droite <= largeur, (type(w).__name__, droite, largeur)
        for check, p in dlg._checks_invites:
            assert check.texte_affiche().endswith("…")
            assert check.text() == p["nom"] and p["nom"] in check.toolTip()
        # L'icône de statut ne recouvre pas la case voisine.
        for check, _ in dlg._checks_invites:
            icone = check.parentWidget().findChild(ba.IconeStatut)
            assert icone.x() >= check.geometry().right()
    finally:
        fermer()


def test_nom_court_affiche_en_entier(qapp, tmp_path):
    _hote, dlg, fermer = _feuille_large(
        qapp, tmp_path, "R&D", [{"nom": "Dario R&D", "email": "d@example.com",
                                 "part_status": "Accepted"}])
    try:
        assert dlg._checks_invites[1][0].texte_affiche() == "Dario R&D"
        assert dlg.check_renommer.texte_affiche() == "Renommer la réunion « R&D »"
    finally:
        fermer()


def test_icones_de_statut_et_legende_des_seuls_statuts_presents(qapp, tmp_path):
    dlg, _ = _feuille(tmp_path, [EVT_DEMO()])
    dlg.demarrer()
    icones = [c.parentWidget().findChild(ba.IconeStatut).statut for c, _ in dlg._checks_invites]
    assert icones == ["organisateur", "accepté", "refusé"]
    legende = dlg.findChild(QWidget, "legendeStatuts")
    assert [l.text() for l in legende.findChildren(QLabel)] == icones


def test_chaque_statut_a_une_icone_distincte(qapp):
    from debrief_meet.core.bluemind.sync import _STATUTS_PART

    assert set(_STATUTS_PART.values()) | {"organisateur"} == set(ba.STATUTS_LEGENDE)
    rendus = [ba.IconeStatut(s).grab().toImage() for s in ba.STATUTS_LEGENDE]
    assert all(a != b for i, a in enumerate(rendus) for b in rendus[i + 1:])
