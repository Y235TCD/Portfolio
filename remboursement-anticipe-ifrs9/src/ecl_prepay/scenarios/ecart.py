"""Écart PMMS 30 ans − PMMS 15 ans : AR(1) autour de sa moyenne, chocs indépendants du BVAR (V11, V14).

    e_h = μ + ρ (e_{h-1} − μ) + σ ε_h,     ε_h ~ N(0, 1) indépendant des chocs macro
    PMMS15 = PMMS30 − max(e, plancher)

Justification (JOURNAL.md, 28/11/2026) : sur 1991-09 → 2026-03, les variations de l'écart sur 12 mois ne sont
corrélées ni à celles du PMMS 30 ans (−0,04) ni à celles du chômage (0,00).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class EcartAR1:
    mu: float
    rho: float
    sigma: float
    e0: float              # dernière valeur observée (date d'arrêté)
    plancher: float = 0.0

    @classmethod
    def estimer(cls, ecart: pd.Series, mu: float | str = "fenetre", plancher: float = 0.0) -> "EcartAR1":
        """ρ et σ par MCO sur l'écart centré (sans constante) ; μ = moyenne de la fenêtre ou valeur donnée."""
        e = ecart.to_numpy(float)
        m = float(e.mean()) if mu == "fenetre" else float(mu)
        x, y = e[:-1] - m, e[1:] - m
        rho = float(x @ y / (x @ x))
        sigma = float(np.std(y - rho * x, ddof=1))
        return cls(mu=m, rho=rho, sigma=sigma, e0=float(e[-1]), plancher=plancher)

    def moyenne(self, horizon: int) -> np.ndarray:
        """Trajectoire espérée e_h, h = 1..horizon (sans choc)."""
        h = np.arange(1, horizon + 1)
        return self.mu + self.rho ** h * (self.e0 - self.mu)

    def simuler(self, n: int, horizon: int, rng: np.random.Generator, horizon_chocs: int | None = None) -> np.ndarray:
        """n trajectoires (n, horizon). Après `horizon_chocs` mois, plus de choc : retour déterministe vers μ."""
        hc = horizon if horizon_chocs is None else min(horizon_chocs, horizon)
        out = np.empty((n, horizon))
        e = np.full(n, self.e0)
        for h in range(horizon):
            choc = self.sigma * rng.standard_normal(n) if h < hc else 0.0
            e = self.mu + self.rho * (e - self.mu) + choc
            out[:, h] = e
        return out

    def pmms15(self, pmms30: np.ndarray, ecart: np.ndarray) -> np.ndarray:
        return pmms30 - np.maximum(ecart, self.plancher)
