"""Niveaux sonores des deux pistes pendant un enregistrement — vu-mètres du panneau
(docs/54 §4.5, chantier 8).

**Où la mesure est prise, et pourquoi elle ne charge pas le callback audio.**
Le callback PortAudio (micro) et les threads de lecture des captures système ne font
qu'**ajouter** des blocs à une liste (`_buffer`) ; la tranche de 30 s la vide ensuite
(`recuperer_echantillons`). Aucune mesure de niveau n'existait à une cadence
d'affichage : « Aucun son capté » (`OrchestrateurReunion._avertir_si_micro_muet`) est
un verdict de **fin de réunion**, calculé une fois par tranche de 30 s.

Plutôt que d'ajouter un calcul dans le callback — c'est précisément le thread qu'il
ne faut pas affamer (docs/48 §8.4 : un callback qui tarde perd des paquets, l'offset
inter-pistes saute) —, le **consommateur** est l'interface elle-même : un `QTimer` du
panneau d'enregistrement (~12 Hz, thread UI) demande à chaque capture ses derniers
blocs via `echantillons_recents()`, qui **copie la fin de la liste sans la vider et
sans prendre le verrou** du producteur (une tranche de liste `buf[-k:]` est une
opération atomique en CPython : le callback n'attend jamais l'interface). Le calcul
(`niveau_normalise`, RMS de ~100 ms en dBFS) tourne donc sur le thread UI, quelques
microsecondes par lecture. Le chemin du callback n'est pas modifié d'une ligne.

Module pur (numpy seulement) : aucune dépendance OS ni Qt.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

#: Fenêtre d'analyse d'une lecture : assez longue pour lisser un bloc isolé, assez
#: courte pour suivre la parole à la cadence du rafraîchissement (~80 ms).
FENETRE_NIVEAU_S = 0.1

#: Nombre maximal de blocs copiés en fin de tampon par lecture. Les blocs les plus
#: petits observés font ~10 ms (helper SCK : 4 096 octets) ; 64 blocs couvrent donc
#: toujours la fenêtre, et la copie reste bornée quoi qu'il arrive.
BLOCS_MAX_APERCU = 64

#: Échelle du vu-mètre, en dBFS du RMS. -60 dB ≈ bruit de fond d'un micro de
#: portable ; la parole proche se situe entre -35 et -15 dB, la saturation à 0 dB —
#: au-delà de -6 dB la barre est pleine.
PLANCHER_DB = -60.0
PLAFOND_DB = -6.0


@dataclass(frozen=True)
class NiveauxPistes:
    """Niveaux normalisés dans [0, 1] ; `None` = la piste n'est pas capturée (micro
    absent ou perdu, audio système indisponible)."""
    micro: float | None
    systeme: float | None
    nom_micro: str | None = None


def fin_de_tampon(blocs: list[np.ndarray], n: int) -> np.ndarray:
    """Les `n` derniers échantillons d'une suite de blocs (moins s'il n'y en a pas
    assez). Ne modifie rien : les blocs sont ceux d'une copie de la liste."""
    if n <= 0 or not blocs:
        return np.zeros(0, dtype=np.float32)
    garder: list[np.ndarray] = []
    total = 0
    for bloc in reversed(blocs):
        bloc = np.asarray(bloc).reshape(-1)
        garder.append(bloc)
        total += len(bloc)
        if total >= n:
            break
    audio = np.concatenate(garder[::-1]) if len(garder) > 1 else garder[0]
    return audio[-n:]


def niveau_normalise(audio: np.ndarray | None) -> float:
    """RMS de `audio` en dBFS, ramené linéairement de [PLANCHER_DB, PLAFOND_DB] à
    [0, 1]. 0.0 pour un tampon vide ou du silence pur."""
    if audio is None or not len(audio):
        return 0.0
    efficace = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    if efficace <= 1e-9:
        return 0.0
    db = 20.0 * np.log10(efficace)
    return float(min(1.0, max(0.0, (db - PLANCHER_DB) / (PLAFOND_DB - PLANCHER_DB))))
