"""Indice FHFA des prix immobiliers par État (trimestriel, ramené au mois).
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (market.py) sans changement du code des fonctions.
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ..config import MARKET_DIR


def load_hpi_etats(path: Path = MARKET_DIR / "fhfa" / "hpi_at_state.csv") -> pd.DataFrame:
    """Indice FHFA trimestriel par État, ramené au mois (grille : États × mois absolu année*12+mois).

    Chaque trimestre est daté de son mois central, puis l'indice est interpolé en log d'un mois
    à l'autre (le dernier trimestre est prolongé à plat). Aucun décalage de publication n'est
    appliqué ici : le panel choisit le décalage (`hpi_lag`).
    """
    h = pd.read_csv(path, names=["state", "year", "quarter", "hpi"])
    h["cal"] = h["year"] * 12 + 3 * h["quarter"] - 1              # mois central du trimestre
    grille = h.pivot(index="cal", columns="state", values="hpi")
    grille = grille.reindex(range(grille.index.min(), grille.index.max() + 3))
    grille = np.exp(np.log(grille).interpolate(limit_area="inside")).ffill()
    return grille
