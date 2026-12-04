"""Trajectoires de taux simulées par un VAR sur (ΔPMMS 30 ans, ΔPMMS 15 ans) : futur challenger du BVAR.
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (ifrs9.py) sans changement du code des fonctions.
from __future__ import annotations

import numpy as np
import pandas as pd


# =====================================================================================
# Trajectoires de taux simulées par un VAR (scénarios forward-looking stochastiques)
# =====================================================================================

def simuler_taux_var(mkt: pd.DataFrame, fin: str, debut: str = "2010-01", n_chemins: int = 200,
                     horizon: int = 360, lag: int = 2, retour: tuple = (36, 72), niveau_long: dict | None = None,
                     maxlags: int = 6, plancher: float = 2.0, seed: int = 0):
    """Simule des trajectoires mensuelles des taux immobiliers 30 et 15 ans.

    1. VAR sans constante sur les variations mensuelles (Δmort30, Δmort15), estimé sur [debut, fin], ordre par AIC
       (cours de séries temporelles multivariées : les niveaux sont I(1), on modélise les différences).
    2. Simulation par bootstrap des résidus (tirage conjoint : la corrélation 30/15 ans est conservée).
    3. Horizon « raisonnable et justifiable » (IFRS 9) : la trajectoire simulée sert jusqu'à `retour[0]` mois,
       puis converge linéairement vers le niveau de long terme (moyenne historique) à `retour[1]` mois.
       `retour=None` : pas de retour à la moyenne (les chocs sont permanents).
    4. Décalage de l'incitation : le mois k de projection utilise le taux observé `lag` mois plus tôt ;
       les `lag` premiers mois sont donc des taux DÉJÀ observés (fin - lag + 1 ... fin).

    Retourne (chemins, info) : chemins = {"mort30": (n_chemins, horizon), "mort15": idem},
    directement utilisable par `projeter(..., chemin_taux={"mort30": c[i], "mort15": c[i]})`.
    """
    from statsmodels.tsa.api import VAR

    niv = mkt.loc[debut:fin, ["mort30", "mort15"]].astype(float)
    dif = niv.diff().dropna()
    var = VAR(dif.to_numpy()).fit(maxlags=maxlags, ic="aic", trend="n")   # sans dérive : un taux n'a pas de tendance
    k_ar = var.k_ar
    resid = np.asarray(var.resid) - np.asarray(var.resid).mean(0)     # résidus centrés : pas de dérive
    c = np.zeros(2)
    long = niveau_long or {"mort30": float(niv["mort30"].mean()), "mort15": float(niv["mort15"].mean())}
    n_sim = horizon - lag
    rng = np.random.default_rng(seed)
    # dernières variations observées (état initial du VAR), une copie par chemin
    passe = np.repeat(dif.to_numpy()[len(dif) - max(k_ar, 1):][None], n_chemins, 0)     # (n, p, 2)
    sims = np.empty((n_chemins, n_sim, 2))
    for t in range(n_sim):
        dx = c + resid[rng.integers(0, len(resid), n_chemins)]
        for j in range(k_ar):
            dx = dx + passe[:, -1 - j] @ var.coefs[j].T          # Δx_t = c + Σ_j A_j Δx_{t-1-j} + ε_t
        sims[:, t] = dx
        passe = np.concatenate([passe[:, 1:], dx[:, None]], axis=1) if k_ar else passe
    niveaux = niv.to_numpy()[-1] + np.cumsum(sims, axis=1)
    # retour vers le niveau de long terme entre retour[0] et retour[1] (mois calendaires après `fin`)
    j = np.arange(1, n_sim + 1)
    if retour is None:                                   # pas de retour : marche aléatoire sur tout l'horizon
        retour = (10 ** 6, 10 ** 6 + 1)
    w = np.clip((retour[1] - j) / (retour[1] - retour[0]), 0, 1)[None, :, None]
    cible = np.array([long["mort30"], long["mort15"]])[None, None, :]
    niveaux = w * niveaux + (1 - w) * cible
    niveaux = np.maximum(niveaux, plancher)
    niveaux[..., 1] = np.minimum(niveaux[..., 1], niveaux[..., 0])          # 15 ans <= 30 ans
    connus = niv.to_numpy()[len(niv) - lag:]                                 # taux déjà observés (décalage)
    tout = np.concatenate([np.repeat(connus[None], n_chemins, 0), niveaux], axis=1)
    info = {"ordre_var": var.k_ar, "niveau_long": long, "aic": float(var.aic), "var": var}
    return {"mort30": tout[..., 0], "mort15": tout[..., 1]}, info
