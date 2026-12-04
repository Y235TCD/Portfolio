"""Lecture des coefficients et du facteur de calage α produits par les notebooks 06 et 08.
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (ifrs9.py) sans changement du code des fonctions.
from __future__ import annotations

import pandas as pd

from ..config import MODELS_DIR


def charger_coefs(nom: str) -> pd.Series:
    return pd.read_csv(MODELS_DIR / f"{nom}_coefficients.csv", index_col=0)["coef"]

def charger_alpha_pd() -> float:
    """Multiplicateur calibré sur les hasards du modèle de défaut livré."""
    return float(pd.read_csv(MODELS_DIR / "calibration_pd.csv").at[0, "alpha_pd"])
