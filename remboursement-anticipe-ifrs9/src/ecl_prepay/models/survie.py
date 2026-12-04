# Refonte 28/11/2026 : extrait de l'ancien paquet (survival.py) sans changement du code des fonctions.
"""Outils de survie en temps discret (mois), avec risques concurrents RA / défaut.

Conventions :
  - événement d'intérêt : RA (event == 1)
  - risque concurrent    : défaut (event == 2)
  - censure              : actif (0), censure technique (3), maturité (4)

Toutes les fonctions sont vectorisées (numpy.bincount) : rapides sur 800 000 prêts.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import END_OBS
from ..data.loans import yyyymm_to_index

RA, DEFAULT = 1, 2


def life_table(duration, event, max_t: int | None = None) -> pd.DataFrame:
    """Table de survie mensuelle avec risques concurrents (estimateur d'Aalen-Johansen).

    Pour chaque ancienneté t (en mois) :
      n_risk     prêts encore présents au début du mois t
      d_ra/d_def RA / défauts observés au mois t
      h_ra/h_def hasards mensuels (cause-specific) = d / n_risk
      S          survie globale (ni RA ni défaut) après t = Π (1 - h_ra - h_def)
      cif_ra     incidence cumulée du RA       = Σ S(t-1) · h_ra(t)
      cif_def    incidence cumulée du défaut   = Σ S(t-1) · h_def(t)
      km_ra      « 1 - Kaplan-Meier » du RA en traitant le défaut comme une censure
                 (biaisé vers le haut en présence de risques concurrents, pour comparaison)
    """
    t = np.asarray(duration, dtype=int)
    e = np.asarray(event, dtype=int)
    T = int(t.max() if max_t is None else max_t)
    dans_horizon = t <= T
    t = np.minimum(t, T)

    leaving = np.bincount(t, minlength=T + 1)                     # sorties (tous motifs) au mois t
    d_ra = np.bincount(t[(e == RA) & dans_horizon], minlength=T + 1)
    d_def = np.bincount(t[(e == DEFAULT) & dans_horizon], minlength=T + 1)
    n_risk = leaving[::-1].cumsum()[::-1]                         # présents au début du mois t

    idx = np.arange(1, T + 1)
    n = n_risk[idx].astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        h_ra = np.where(n > 0, d_ra[idx] / n, np.nan)
        h_def = np.where(n > 0, d_def[idx] / n, np.nan)
    h_ra0, h_def0 = np.nan_to_num(h_ra), np.nan_to_num(h_def)
    S = np.cumprod(1 - h_ra0 - h_def0)
    S_prev = np.concatenate([[1.0], S[:-1]])
    return pd.DataFrame({
        "n_risk": n_risk[idx],
        "d_ra": d_ra[idx],
        "d_def": d_def[idx],
        "h_ra": h_ra,
        "h_def": h_def,
        "S": S,
        "cif_ra": np.cumsum(S_prev * h_ra0),
        "cif_def": np.cumsum(S_prev * h_def0),
        "km_ra": 1 - np.cumprod(1 - h_ra0),
    }, index=pd.Index(idx, name="anciennete"))


def calendar_rates(df: pd.DataFrame) -> pd.DataFrame:
    """Taux mensuels de RA et de défaut par MOIS CALENDAIRE (date d'observation).

    Un prêt est « à risque » du mois de son 1er paiement jusqu'au mois de sa sortie
    (ou END_OBS s'il est censuré). Le taux mensuel est calculé en nombre de prêts.
    La convention CPR appliquée à ce taux donne 1 - (1 - SMM)^12.
    """
    start = yyyymm_to_index(df["first_pay"]).to_numpy()
    end_m = df["event_month"].fillna(END_OBS).astype(int)
    end = yyyymm_to_index(end_m).to_numpy()
    lo = start.min()
    hi = yyyymm_to_index(pd.Series([END_OBS])).iloc[0]
    size = hi - lo + 2

    delta = np.bincount(start - lo, minlength=size) - np.bincount(end - lo + 1, minlength=size)
    n_risk = delta.cumsum()[: size - 1]
    ev = df["event"].to_numpy()
    d_ra = np.bincount((end - lo)[ev == RA], minlength=size)[: size - 1]
    d_def = np.bincount((end - lo)[ev == DEFAULT], minlength=size)[: size - 1]

    months = np.arange(lo, hi + 1)
    out = pd.DataFrame({
        "n_risk": n_risk,
        "d_ra": d_ra,
        "d_def": d_def,
    }, index=pd.PeriodIndex.from_fields(year=(months - 1) // 12, month=(months - 1) % 12 + 1, freq="M"))
    out.index.name = "mois"
    out["smm"] = out["d_ra"] / out["n_risk"]
    out["cpr"] = 1 - (1 - out["smm"]) ** 12
    out["taux_defaut"] = out["d_def"] / out["n_risk"]
    return out
