"""Séries macro mensuelles du générateur de scénarios (1991 → date d'arrêté).

    pmms30, pmms15  taux immobiliers fixes 30 et 15 ans (PMMS, moyenne mensuelle des relevés hebdomadaires)
    ecart           pmms30 − pmms15 (points de %)
    hpi             FHFA purchase-only, États-Unis, désaisonnalisé (HPIPONM226S, base 100 en 1991-01)
    log_hpi         100 × log(hpi)
    dlog_hpi        différence du log des prix, 100 × Δlog(hpi) ≈ variation mensuelle en %
    chomage         taux de chômage (UNRATE, désaisonnalisé)

Fenêtre et mois interpolés : config/scenarios.yaml (section « donnees »).
`load_market` (series.py) reste la source des notebooks existants : ce module ne la modifie pas.

Usage :
    from ecl_prepay.market import load_macro
    m = load_macro()                 # fenêtre d'estimation
    m = load_macro(fin=None)         # toute l'histoire disponible (pour le contrôle hors période)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import charger_config
from .series import FRED_DIR

SERIES_MACRO = {"MORTGAGE30US": "pmms30", "MORTGAGE15US": "pmms15", "HPIPONM226S": "hpi", "UNRATE": "chomage"}


def _mensuel(code: str) -> pd.Series:
    s = pd.read_csv(FRED_DIR / f"{code}.csv", parse_dates=["observation_date"], na_values=".")
    s = s.set_index("observation_date")[code].astype(float)
    return s.groupby(s.index.to_period("M")).mean()


def load_macro(debut: str | None = None, fin: str | None = "config", interpoler: bool = True) -> pd.DataFrame:
    """Séries mensuelles alignées, sans trou dans la fenêtre demandée.

    `debut`, `fin` : AAAA-MM ; par défaut ceux de config/scenarios.yaml. `fin=None` : dernier mois disponible
    pour toutes les séries. Les mois listés dans `interpolation` sont remplacés par une interpolation linéaire.
    Lève une erreur s'il reste un manquant dans la fenêtre.
    """
    cfg = charger_config("scenarios")["donnees"]
    debut = debut or cfg["debut"]
    fin = cfg["fin"] if fin == "config" else fin
    m = pd.DataFrame({nom: _mensuel(code) for code, nom in SERIES_MACRO.items()})
    m.index.name = "mois"
    if interpoler:
        for col, mois in cfg.get("interpolation", {}).items():
            for x in mois:
                m.loc[pd.Period(x, "M"), col] = np.nan
            m[col] = m[col].interpolate(limit_area="inside")
    m["ecart"] = m["pmms30"] - m["pmms15"]
    m["log_hpi"] = 100 * np.log(m["hpi"])
    m["dlog_hpi"] = m["log_hpi"].diff()               # calculée avant la coupure : le 1er mois a son mois précédent
    m = m.loc[pd.Period(debut, "M"):]
    m = m.loc[: pd.Period(fin, "M")] if fin else m.loc[: m.dropna().index.max()]
    trous = m.index[m.isna().any(axis=1)]
    if len(trous):
        raise ValueError(f"valeurs manquantes dans la fenêtre : {[str(t) for t in trous[:5]]}")
    return m
