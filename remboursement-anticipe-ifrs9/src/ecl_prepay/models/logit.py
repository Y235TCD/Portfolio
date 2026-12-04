"""Estimation et prédiction des logits en temps discret (sous-échantillonnage des non-événements).
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (models.py) sans changement du code des fonctions.
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.special import expit


def sample_for_fit(y: np.ndarray, rate: float, seed: int = 0) -> np.ndarray:
    """Garde tous les événements et une fraction `rate` des non-événements (sous-échantillonnage,
    cours de scoring chap. 6). Retourne un masque booléen."""
    if not 0 < rate <= 1:
        raise ValueError("Le taux de conservation doit appartenir à ]0, 1].")
    rng = np.random.default_rng(seed)
    return (y == 1) | (rng.random(len(y)) < rate)

def fit_logit(X: pd.DataFrame, y, sample_rate: float = 1.0, groupes=None):
    """Logit (maximum de vraisemblance). Si les non-événements ont été sous-échantillonnés
    au taux `sample_rate`, seule la constante est biaisée : on la corrige de + log(sample_rate)
    `groupes` permet une variance sandwich groupée par prêt. La correction de
    constante conserve la covariance, conditionnellement au taux de tirage fixé.
    """
    if not 0 < sample_rate <= 1:
        raise ValueError("Le taux de conservation doit appartenir à ]0, 1].")
    covariance = {}
    if groupes is not None:
        covariance = {"cov_type": "cluster", "cov_kwds": {"groups": np.asarray(groupes)}}
    res = sm.Logit(np.asarray(y, dtype=float), sm.add_constant(X, has_constant="add")).fit(
        disp=0, maxiter=200, **covariance)
    res.params_corriges = res.params.copy()
    res.params_corriges["const"] += np.log(sample_rate)
    return res

def predict_logit(res, X: pd.DataFrame) -> np.ndarray:
    """Hasard mensuel prédit, avec la constante corrigée."""
    b = res.params_corriges
    z = b["const"] + X[b.index.drop("const")].to_numpy() @ b.drop("const").to_numpy()
    return expit(z)

def cpr(smm):
    """CPR annualisé à partir d'un taux mensuel (SMM). Conserve l'index d'une série pandas."""
    if isinstance(smm, (pd.Series, pd.DataFrame)):
        return 1 - (1 - smm) ** 12
    return 1 - (1 - np.asarray(smm)) ** 12
