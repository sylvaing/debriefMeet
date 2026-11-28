"""Garde unique de la sortie de l'application pendant un enregistrement (docs/54 §4.9).

Tout chemin de l'interface qui QUITTE l'app (« Quitter » du tray, « Redémarrer
maintenant » des Préférences après un changement de mode) passe par ici : quitter
arrêtait la réunion sans prévenir. « Arrêter et quitter » passe par l'arrêt NORMAL de
la réunion (durée écrite, audio finalisé) avant de rendre la main.

Non couvert : ⌘Q de macOS, qui ne passe par aucun code de l'app (menu application
créé par Qt, `applicationShouldTerminate`) — cf. docs/54 §10, corrections après revue.
"""
from __future__ import annotations

from debrief_meet.ui import dialogues


def confirmer_sortie(machine, fenetre) -> bool:
    """Rend True si l'app peut quitter. Au repos : oui, sans question. Pendant un
    enregistrement : on demande ; « Arrêter et quitter » arrête d'abord la réunion.

    `fenetre` porte l'overlay du dialogue (docs/50) : elle est montrée d'abord, y
    compris quand on quitte depuis le tray."""
    if not machine.est_actif:
        return True
    fenetre.show()
    fenetre.raise_()
    fenetre.activateWindow()
    if not dialogues.confirmer(
            fenetre, titre="Une réunion est en cours d’enregistrement",
            description="Quitter debriefMeet arrête l’enregistrement. L’audio déjà capté "
            "est conservé.",
            label_action="Arrêter et quitter", label_annuler="Continuer", icone="record-fill",
            intention=dialogues.Intention.DESTRUCTIF):
        return False
    if machine.est_actif:          # l'enregistrement a pu finir pendant la question
        machine.toggle_reunion()
    return True
