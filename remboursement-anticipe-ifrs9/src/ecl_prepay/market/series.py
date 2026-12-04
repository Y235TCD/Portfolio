"""Séries de marché mensuelles (FRED) : taux immobiliers PMMS 15 et 30 ans, Trésor, chômage, prix.

Séries téléchargées depuis FRED (Federal Reserve Bank of St. Louis), versionnées dans data/external/fred/ :

  MORTGAGE30US  taux immobilier fixe 30 ans, enquête PMMS de Freddie Mac (hebdo)
  MORTGAGE15US  taux immobilier fixe 15 ans, PMMS (hebdo)
  DGS10, DGS2   taux du Trésor américain à 10 et 2 ans (quotidien)
  UNRATE        taux de chômage (mensuel)
  CSUSHPINSA    indice des prix immobiliers Case-Shiller national (mensuel)
  FEDFUNDS      taux directeur effectif de la Fed (mensuel)

Usage :
    from ecl_prepay.market import load_market
    mkt = load_market()      # mensuel, index = Period('M')
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (market.py) sans changement du code des fonctions.
# Modifications 29/11/2026 : load_market(indice_prix=...) permet de remplacer Case-Shiller par l'indice FHFA désaisonnalisé
#   (HPIPONM226S), le même que le générateur de scénarios ; utilisé par les modèles (LTV courante).
from __future__ import annotations

import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import MARKET_DIR


FRED_DIR = MARKET_DIR / "fred"

SERIES = {
    "MORTGAGE30US": "mort30",
    "MORTGAGE15US": "mort15",
    "DGS10": "t10",
    "DGS2": "t2",
    "UNRATE": "chomage",
    "CSUSHPINSA": "prix_immo",
    "FEDFUNDS": "fed_funds",
}

def download_fred(series=tuple(SERIES), out_dir: Path = FRED_DIR, timeout: int = 40):
    """(Re)télécharge les séries FRED en CSV. À relancer pour mettre à jour."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for s in series:
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={s}"
        with urllib.request.urlopen(url, timeout=timeout) as r:
            (out_dir / f"{s}.csv").write_bytes(r.read())

def load_market(start: str = "2008-01", indice_prix: str | None = None) -> pd.DataFrame:
    """Séries mensuelles (moyenne du mois pour les séries hebdo / quotidiennes).

    `indice_prix` : code FRED de l'indice de prix immobiliers placé dans la colonne `prix_immo`
    (par défaut Case-Shiller national, CSUSHPINSA ; les modèles utilisent HPIPONM226S, voir config/modeles.yaml)."""
    cols = {}
    for code, name in SERIES.items():
        s = pd.read_csv(FRED_DIR / f"{code}.csv", parse_dates=["observation_date"], na_values=".")
        s = s.set_index("observation_date")[code].astype(float)
        cols[name] = s.groupby(s.index.to_period("M")).mean()
    if indice_prix is not None and indice_prix != "CSUSHPINSA":
        s = pd.read_csv(FRED_DIR / f"{indice_prix}.csv", parse_dates=["observation_date"], na_values=".")
        s = s.set_index("observation_date")[indice_prix].astype(float)
        cols["prix_immo"] = s.groupby(s.index.to_period("M")).mean()
    mkt = pd.DataFrame(cols)
    mkt = mkt[mkt.index >= pd.Period(start, "M")]
    mkt.index.name = "mois"
    mkt["pente_10_2"] = mkt["t10"] - mkt["t2"]                 # pente de la courbe des taux
    mkt["prime_immo"] = mkt["mort30"] - mkt["t10"]             # prime du taux immobilier sur le 10 ans
    mkt["prix_immo_yoy"] = mkt["prix_immo"].pct_change(12, fill_method=None) * 100
    return mkt

def market_rate_series(mkt: pd.DataFrame, term) -> pd.Series:
    """Indice de marché adapté à la durée du prêt : 15 ans si durée <= 180 mois, sinon 30 ans."""
    return np.where(np.asarray(term) <= 180, "mort15", "mort30")

def yyyymm_to_period(x) -> pd.PeriodIndex:
    x = np.asarray(x, dtype=int)
    return pd.PeriodIndex.from_fields(year=x // 100, month=x % 100, freq="M")
