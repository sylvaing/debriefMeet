"""Icône WaveMark par état d'activité (`EtatVisuel`) — tray et toolbar de la
fenêtre principale (source unique, cf. IMPLEMENTATION_SPEC.md §8).

REPOS = monochrome ; ENREGISTREMENT / TRANSCRIPTION / TERMINE sont pleins, colorés
selon `theme.C.TRAY_*` ; ERREUR et RESULTAT_A_VOIR (docs/54 §4.12) sont l'icône de
REPOS de la même barre + une pastille rouge / bleue composée par nos soins.

Le rendu du REPOS dépend de la **couleur de la barre système**, pas du thème de
l'application :

* macOS/Windows — barre claire : contour `TRAY_IDLE` (gris ardoise), le « template »
  attendu par la barre de menus macOS ;
* Linux — le bandeau GNOME est noir *y compris en thème clair*, donc un contour gris
  foncé y est illisible (constaté chez le premier utilisateur Linux). On y garde le
  **contour**, en blanc. ⚠️ Surtout pas « blanc plein » : `wavemark_icon` peint les
  barres en blanc SUR le carré coloré, donc un plein blanc donne un carré blanc uni,
  sans la marque — livré par erreur le 2026-08-18 avant d'être corrigé.

⚠️ Ne pas dériver ce choix de `QGuiApplication.styleHints().colorScheme()` : celui-ci
rapporte la préférence claire/sombre de l'application, sans rapport avec la couleur
du bandeau — sous Ubuntu en thème clair, il resterait noir.

⚠️ Une icône à pastille n'est pas un template, donc macOS ne la reteint pas : sur une
barre sombre (fond d'écran foncé), son contour restait gris ardoise. Le tray passe
donc `barre_sombre` lu sur la barre réelle (`platform/macos/apparence_barre.py`).
"""
from __future__ import annotations

import sys

from PySide6.QtGui import QIcon

from debrief_meet.core.modes import EtatVisuel
from debrief_meet.ui.theme import C
from debrief_meet.ui.wavemark import wavemark_icon

_BARRE_SOMBRE = sys.platform.startswith("linux")


def repos_pour(barre_sombre: bool) -> tuple[str, bool, bool]:
    """(couleur, rempli, masque) de l'état REPOS selon la couleur de la barre système.

    Fonction plutôt que constante calculée : les deux branches restent testables
    sans `importlib.reload` — dangereux sur un module qui touche Qt (docs/26).

    Dans les deux cas l'icône est un **contour** : c'est lui qui dessine la marque.
    Seuls changent la couleur et le masque — sur barre claire, `setIsMask(True)`
    laisse macOS reteindre lui-même l'icône selon sa barre de menus (correct en clair
    comme en sombre) ; sur barre sombre la couleur est déjà la bonne, et le drapeau
    est de toute façon ignoré sous Linux."""
    if barre_sombre:
        return (C.TRAY_IDLE_BARRE_SOMBRE, False, False)
    return (C.TRAY_IDLE, False, True)


_COULEURS_ETAT: dict[EtatVisuel, tuple[str, bool, bool]] = {
    EtatVisuel.ENREGISTREMENT: (C.TRAY_RECORDING, True, False),
    EtatVisuel.TRANSCRIPTION: (C.TRAY_TRANSCRIBE, True, False),
    EtatVisuel.TERMINE: (C.TRAY_DONE, True, False),
}

# États « repos + pastille » (docs/54 §4.12) : l'icône de repos de la barre, plus un
# disque composé par nos soins — jamais un template (cf. `wavemark_icon`).
PASTILLES: dict[EtatVisuel, str] = {
    EtatVisuel.ERREUR: C.TRAY_PASTILLE_ERREUR,
    EtatVisuel.RESULTAT_A_VOIR: C.TRAY_PASTILLE_A_VOIR,
}


def icone_wavemark_pour_etat(etat: EtatVisuel, taille: int = 22,
                             barre_sombre: bool | None = None) -> QIcon:
    """`barre_sombre` : None = celle de la plateforme courante ; forcé pour les rendus
    de vérification et les tests (les deux barres depuis n'importe quel poste)."""
    sombre = _BARRE_SOMBRE if barre_sombre is None else barre_sombre
    if etat in _COULEURS_ETAT:
        couleur, rempli, masque = _COULEURS_ETAT[etat]
        return wavemark_icon(taille, couleur, filled=rempli, masque=masque)
    couleur, rempli, masque = repos_pour(sombre)
    return wavemark_icon(taille, couleur, filled=rempli, masque=masque,
                         pastille=PASTILLES.get(etat))
