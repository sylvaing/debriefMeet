"""Formatage mono du chronomètre mm:ss — ligne « en cours » de la liste des
réunions (`capture_model.py`). Le bouton « Arrêter » de la barre du haut affiche
HH:MM:SS (`dates_fr.formater_chrono_long`).
"""
from __future__ import annotations


def formater_chrono(secondes: int) -> str:
    m, s = divmod(max(0, secondes), 60)
    return f"{m:02d}:{s:02d}"
