# Refonte 28/11/2026 : extrait de l'ancien paquet (features.py) sans changement du code des fonctions (renommé variables.py : features() est déjà une fonction de data).
"""Variables dérivées communes : tranches métier et cibles à horizon fixe.

Les tranches ci-dessous sont des découpages « métier » usuels du crédit immobilier
américain, utilisés pour la description (notebooks 02 et 04). Les classes de
MODÉLISATION seront construites par discrétisation χ² (cours de scoring, chap. 6).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BANDS = {
    "fico": ([0, 619, 679, 719, 759, 850], ["< 620", "620–679", "680–719", "720–759", "760 +"]),
    "ltv": ([0, 60, 80, 90, 95, 100, 1000], ["≤ 60", "60–80", "80–90", "90–95", "95–100", "> 100"]),
    "dti": ([0, 20, 30, 36, 43, 50, 100], ["≤ 20", "20–30", "30–36", "36–43", "43–50", "> 50"]),
    "orig_upb": ([0, 100e3, 200e3, 300e3, 400e3, 600e3, 1e8],
                 ["≤ 100k", "100–200k", "200–300k", "300–400k", "400–600k", "> 600k"]),
    "orig_rate": ([0, 3, 4, 5, 6, 7, 20], ["< 3 %", "3–4 %", "4–5 %", "5–6 %", "6–7 %", "≥ 7 %"]),
    "orig_term": ([0, 180, 240, 359, 360, 1000], ["≤ 15 ans", "15–20 ans", "20–30 ans", "30 ans", "> 30 ans"]),
}

LABELS = {
    "purpose": {"P": "Achat", "N": "Refi sans cash-out", "C": "Refi avec cash-out"},
    "occupancy": {"P": "Résidence principale", "I": "Investissement", "S": "Résidence secondaire"},
    "channel": {"R": "Agence", "C": "Correspondant", "B": "Courtier"},
    "property_type": {"SF": "Maison individuelle", "PU": "Lotissement (PUD)", "CO": "Copropriété",
                      "MH": "Maison préfabriquée", "CP": "Coopérative"},
    "first_time_buyer": {"Y": "Primo-accédant", "N": "Non primo"},
}


def add_bands(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute les colonnes <var>_band (catégorielles ordonnées) et quelques regroupements."""
    out = df.copy()
    for col, (bins, labels) in BANDS.items():
        s = pd.cut(out[col], bins=bins, labels=labels)
        if col == "dti":
            s = s.cat.add_categories("manquant (HARP)").fillna("manquant (HARP)")
        out[f"{col}_band"] = s
    out["n_borrowers_band"] = np.where(out["n_borrowers"] >= 2, "2 et +", "1")
    out["mi_band"] = np.where(out["mi_pct"] > 0, "avec MI", "sans MI")
    out["n_units_band"] = np.where(out["n_units"] > 1, "2 logements et +", "1 logement")
    out["msa_band"] = np.where(out["msa"].isna(), "hors MSA", "dans une MSA")
    for col, lab in LABELS.items():
        out[f"{col}_lab"] = out[col].map(lab)
    return out


def horizon_target(df: pd.DataFrame, horizon: int = 36) -> pd.DataFrame:
    """Cibles RA et défaut observés, du premier mois à `horizon` inclus.

    Une sortie RA, défaut ou maturité donne une issue connue. Une censure
    avant l'horizon donne une issue inconnue. Pour une étude par génération,
    sélectionner en amont les prêts ayant un suivi potentiel suffisant.
    """
    sortie = df["event"].isin([1, 2, 4])
    out = df.loc[(df["duration"] >= horizon) | sortie].copy()
    avant_ou_a_horizon = out["duration"] <= horizon
    out[f"ra_{horizon}"] = ((out["event"] == 1) & avant_ou_a_horizon).astype(int)
    out[f"def_{horizon}"] = ((out["event"] == 2) & avant_ou_a_horizon).astype(int)
    return out


def cramers_v(x: pd.Series, y: pd.Series) -> float:
    """V de Cramér entre deux variables qualitatives (cours de scoring, chap. 6)."""
    from scipy.stats import chi2_contingency
    ct = pd.crosstab(x, y)
    if ct.shape[0] < 2 or ct.shape[1] < 2:
        return np.nan
    chi2 = chi2_contingency(ct, correction=False)[0]
    return float(np.sqrt(chi2 / (ct.values.sum() * (min(ct.shape) - 1))))


def kw_normalized(x: pd.Series, y: pd.Series) -> float:
    """χ² de Kruskal-Wallis normalisé sqrt(χ²_KW / N) : lien variable quantitative / cible."""
    from scipy.stats import kruskal
    d = pd.DataFrame({"x": x, "y": y}).dropna()
    groups = [g["x"].to_numpy() for _, g in d.groupby("y")]
    if len(groups) < 2:
        return np.nan
    return float(np.sqrt(kruskal(*groups).statistic / len(d)))
