"""Effets non linéaires des logits : splines linéaires (charnières), planchers, gel des hasards.

Valeurs des nœuds, planchers et âges de gel : config/modeles.yaml.
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (models.py) sans changement du code des fonctions ; valeurs lues dans config/modeles.yaml.
# Modifications 29/11/2026 : constantes du verrouillage (VERROUILLAGE, PLAFOND_VERROU) lues dans config/modeles.yaml.
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import charger_config
from ..data.panel import balance_fraction

_RA = charger_config("modeles")["ra"]
_DEF = charger_config("modeles")["defaut"]


AGE_KNOTS = tuple(_RA["noeuds_age"])

INC_KNOTS = tuple(float(k) for k in _RA["noeuds_incitation"])

# Plancher de l'incitation : à l'estimation (2010-2019), l'incitation ne descend presque jamais
# sous -1 point (1er centile : -1,1). On ne prolonge PAS la pente au-delà : effet supposé plat
# (choix d'expert documenté, cours d'ALM : ne pas extrapoler hors du passé observé).
INC_FLOOR, INC_CAP = float(_RA["plancher_incitation"]), float(_RA["plafond_incitation"])

# Verrouillage (29/11/2026) : sous 0, pente propre de l'incitation négative, sans plancher jusqu'à −PLAFOND_VERROU.
VERROUILLAGE = bool(_RA.get("verrouillage", False))
PLAFOND_VERROU = float(_RA.get("plafond_verrou", 4.0))
VERROU_X_SOLDE = bool(_RA.get("verrou_x_solde", False))
NOEUDS_VERROU = tuple(float(k) for k in _RA.get("noeuds_verrou", []))
MARGE_NOEUD_VERROU = float(_RA.get("marge_noeud_verrou", 0.5))


def noeuds_verrou_donnees(incitation, q: float = 0.01) -> tuple:
    """Nœuds du verrou utilisables avec un échantillon : ceux dont la zone est assez peuplée (1er centile)."""
    q01 = float(np.nanquantile(np.asarray(incitation, dtype=float), q))
    return tuple(k for k in NOEUDS_VERROU if q01 < -(k + MARGE_NOEUD_VERROU))

# Nœuds négatifs, utilisés seulement si l'échantillon d'estimation descend assez bas (plancher fixé par les données).
# Ils permettent au modèle d'apprendre le verrouillage des prêts très hors de la monnaie (lock-in de 2023-2025)
# au lieu de les traiter comme s'ils étaient à -1 point. Plancher -1 : on retrouve exactement la spécification d'origine.
INC_KNOTS_NEG = tuple(float(k) for k in _RA["noeuds_incitation_negatifs"])

def inc_knots(inc_floor: float = INC_FLOOR) -> tuple:
    """Nœuds de la spline d'incitation : nœuds négatifs strictement au-dessus du plancher, puis nœuds positifs."""
    return tuple(k for k in INC_KNOTS_NEG if k > inc_floor + 0.25) + INC_KNOTS

def plancher_donnees(incitation, q: float = 0.01) -> float:
    """Plancher fixé par les données : 1er centile de l'incitation à l'estimation, arrondi au point SUPÉRIEUR (le plancher reste
    dans le domaine observé), borné à [-4, -1]. On n'extrapole jamais la pente au-delà (cours d'ALM)."""
    return float(np.clip(np.ceil(np.nanquantile(np.asarray(incitation, dtype=float), q)), -4.0, INC_FLOOR))

def plancher_depuis_coefs(coefs) -> float:
    """Retrouve le plancher utilisé à l'estimation à partir des noms des coefficients (un nœud négatif par point)."""
    negatifs = {f"inc_>{k:g}" for k in INC_KNOTS_NEG}
    return INC_FLOOR - sum(1 for c in coefs.index if c in negatifs)

# Au-delà de ces anciennetés, le hasard est gelé (peu d'observations, projection jusqu'à 30 ans).
AGE_MAX_RA, AGE_MAX_DEF = _RA["age_max"], _DEF["age_max"]

# Part du capital restant (solde théorique / montant initial) : plancher à 5 %, en deçà les observations
# sont très rares (0,02 % des lignes) ; on n'extrapole pas la pente au-delà (notebook 17, test des queues).
SOLDE_PLANCHER = _RA["solde_plancher"]

def log_solde_restant(p: pd.DataFrame) -> np.ndarray:
    """Log de la part du capital restant en début de mois, d'après le tableau d'amortissement."""
    frac = balance_fraction(p["orig_rate"].to_numpy(dtype=float) / 1200, p["orig_term"].to_numpy(dtype=float),
                            p["age"].to_numpy(dtype=float) - 1)
    return np.log(np.clip(frac, SOLDE_PLANCHER, 1.0))

def hinge(x: np.ndarray, knots, name: str) -> pd.DataFrame:
    """Spline linéaire : x, puis max(0, x - k) pour chaque nœud k."""
    cols = {name: x}
    for k in knots:
        cols[f"{name}_>{k:g}"] = np.maximum(0.0, x - k)
    return pd.DataFrame(cols)
