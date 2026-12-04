"""BVAR mensuel en niveaux, prior conjugué par observations fictives, hyperparamètres par vraisemblance marginale.

Modèle (n variables, p retards) :

    y_t = c + A_1 y_{t-1} + … + A_p y_{t-p} + ε_t,     ε_t ~ N(0, Σ)
    Y = X B + E,   X_t = [1, y'_{t-1}, …, y'_{t-p}]   (k = 1 + n p colonnes)

Prior normal – inverse-Wishart (conjugué naturel), écrit sous forme d'observations fictives (Y_d, X_d)
ajoutées aux données (Bańbura, Giannone et Reichlin, 2010) :

  * Minnesota (tension λ) : chaque variable suit a priori une marche aléatoire ; l'écart-type du prior
    sur le retard l de la variable j vaut λ / (l^d σ_j), proportionnel à l'écart-type du choc de l'équation ;
  * sum-of-coefficients (μ, Doan, Litterman et Sims, 1984) : si toutes les variables sont restées à leur
    moyenne initiale ȳ0, chacune y reste (racines unitaires) ;
  * dummy initial observation (δ, Sims, 1993) : version jointe de la précédente, qui laisse place à des
    relations de cointégration ;
  * Σ : n observations centrées sur diag(σ²) ; constante : prior diffus.

La vraisemblance marginale p(Y | λ, μ, δ) a une forme fermée (Giannone, Lenza et Primiceri, 2015) ;
les hyperparamètres la maximisent (grille puis optimisation locale).
Postérieur : Σ | Y ~ IW(S*, T* − k), vec(B) | Σ, Y ~ N(vec(B̂*), Σ ⊗ (X*'X*)⁻¹).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import multigammaln
from scipy.stats import invwishart


def matrices_var(y: np.ndarray, p: int) -> tuple[np.ndarray, np.ndarray]:
    """(Y, X) d'un VAR(p) avec constante : Y = y[p:], X = [1, y_{t-1}, …, y_{t-p}]."""
    T, n = y.shape
    X = np.ones((T - p, 1 + n * p))
    for l in range(1, p + 1):
        X[:, 1 + (l - 1) * n:1 + l * n] = y[p - l:T - l]
    return y[p:], X


def ecarts_types_ar(y: np.ndarray, ordre: int = 1) -> np.ndarray:
    """σ_i : écart-type des résidus d'un AR(ordre) avec constante, variable par variable."""
    out = []
    for i in range(y.shape[1]):
        Yi, Xi = matrices_var(y[:, [i]], ordre)
        b = np.linalg.lstsq(Xi, Yi, rcond=None)[0]
        e = Yi - Xi @ b
        out.append(float(np.sqrt(e.T @ e / (len(e) - Xi.shape[1]))[0, 0]))
    return np.array(out)


def observations_fictives(sigma: np.ndarray, ybar0: np.ndarray, p: int, lam: float, mu: float | None,
                          delta: float | None, moyenne=1.0, decroissance: float = 1.0,
                          eps: float = 1e-5, soc_masque=None) -> tuple[np.ndarray, np.ndarray]:
    """Observations fictives (Y_d, X_d) du prior. `mu=None` ou `delta=None` désactive le bloc correspondant.

    `moyenne` : moyenne a priori du coefficient du premier retard propre, scalaire ou une valeur par variable
    (1 = marche aléatoire pour une variable en niveau ; moins de 1 pour une croissance persistante).
    `soc_masque` : variables concernées par le bloc sum-of-coefficients (toutes par défaut). Il impose une racine
    unitaire : on l'applique aux variables en niveau, pas à une croissance (sinon les prix seraient I(2)).
    """
    n = len(sigma)
    moyenne = np.broadcast_to(np.asarray(moyenne, float), (n,))
    soc_masque = np.ones(n, bool) if soc_masque is None else np.asarray(soc_masque, bool)
    k = 1 + n * p
    blocs_y, blocs_x = [], []
    # Minnesota : n p lignes
    yd = np.zeros((n * p, n))
    yd[:n] = np.diag(moyenne * sigma) / lam
    xd = np.zeros((n * p, k))
    xd[:, 1:] = np.kron(np.diag(np.arange(1, p + 1, dtype=float) ** decroissance), np.diag(sigma)) / lam
    blocs_y.append(yd); blocs_x.append(xd)
    # Σ : n lignes
    blocs_y.append(np.diag(sigma)); blocs_x.append(np.zeros((n, k)))
    # constante diffuse : 1 ligne
    xc = np.zeros((1, k)); xc[0, 0] = eps
    blocs_y.append(np.zeros((1, n))); blocs_x.append(xc)
    # sum-of-coefficients : n lignes
    if mu is not None and soc_masque.any():
        lignes = np.flatnonzero(soc_masque)
        blocs_y.append((np.diag(ybar0) / mu)[lignes])
        xs = np.zeros((n, k)); xs[:, 1:] = np.kron(np.ones((1, p)), np.diag(ybar0)) / mu
        blocs_x.append(xs[lignes])
    # dummy initial observation : 1 ligne
    if delta is not None:
        blocs_y.append(ybar0[None, :] / delta)
        xi = np.zeros((1, k)); xi[0, 0] = 1 / delta; xi[0, 1:] = np.tile(ybar0, p) / delta
        blocs_x.append(xi)
    return np.vstack(blocs_y), np.vstack(blocs_x)


def _ols(Y: np.ndarray, X: np.ndarray):
    XtX = X.T @ X
    B = np.linalg.solve(XtX, X.T @ Y)
    E = Y - X @ B
    return B, E.T @ E, XtX


def log_vraisemblance_marginale(Y: np.ndarray, X: np.ndarray, Yd: np.ndarray, Xd: np.ndarray) -> float:
    """log p(Y) du VAR conjugué dont le prior est porté par les observations fictives (Y_d, X_d)."""
    T, n = Y.shape
    k = X.shape[1]
    v0, v1 = Yd.shape[0] - k, Yd.shape[0] + T - k
    if v0 <= n - 1:
        raise ValueError("prior impropre : trop peu d'observations fictives pour le nombre de coefficients")
    _, Sd, XdX = _ols(Yd, Xd)
    _, Ss, XsX = _ols(np.vstack([Yd, Y]), np.vstack([Xd, X]))
    ld = lambda M: np.linalg.slogdet(M)[1]
    return float(-n * T / 2 * np.log(np.pi) + multigammaln(v1 / 2, n) - multigammaln(v0 / 2, n)
                 - n / 2 * ld(XsX) + n / 2 * ld(XdX) - v1 / 2 * ld(Ss) + v0 / 2 * ld(Sd))


@dataclass
class BVAR:
    """BVAR estimé : postérieur conjugué et tout ce qu'il faut pour simuler."""
    variables: list
    p: int
    B: np.ndarray            # (k, n) moyenne postérieure
    S: np.ndarray            # (n, n) échelle de l'inverse-Wishart
    XtX: np.ndarray          # (k, k)
    dof: int                 # T* − k
    hyper: dict
    log_ml: float
    sigma: np.ndarray
    ybar0: np.ndarray
    n_obs: int
    dates: pd.PeriodIndex
    grille: pd.DataFrame = field(repr=False, default=None)

    def tirer(self, n: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
        """n tirages (B, Σ) du postérieur : B (n, k, nv), Σ (n, nv, nv)."""
        nv = len(self.variables)
        Sig = invwishart(df=self.dof, scale=self.S).rvs(size=n, random_state=rng).reshape(n, nv, nv)
        Lx = np.linalg.cholesky(np.linalg.inv(self.XtX))
        Ls = np.linalg.cholesky(Sig)
        Z = rng.standard_normal((n, self.B.shape[0], nv))
        B = self.B[None] + np.einsum("ij,njk,nlk->nil", Lx, Z, Ls)
        return B, Sig

    def simuler(self, y_hist: np.ndarray, horizon: int, n: int, rng: np.random.Generator,
                incertitude_parametres: bool = True) -> np.ndarray:
        """Trajectoires prédictives (n, horizon, nv) à partir des p dernières observations de y_hist."""
        nv = len(self.variables)
        if incertitude_parametres:
            B, Sig = self.tirer(n, rng)
        else:
            B = np.repeat(self.B[None], n, 0)
            Sig = np.repeat((self.S / (self.dof - nv - 1))[None], n, 0)
        L = np.linalg.cholesky(Sig)
        passe = np.repeat(np.asarray(y_hist[-self.p:], float)[None], n, 0)          # (n, p, nv)
        out = np.empty((n, horizon, nv))
        for h in range(horizon):
            x = np.concatenate([np.ones((n, 1)), passe[:, ::-1].reshape(n, -1)], axis=1)   # [1, y_{t-1}, …, y_{t-p}]
            y = np.einsum("nk,nkv->nv", x, B) + np.einsum("nij,nj->ni", L, rng.standard_normal((n, nv)))
            out[:, h] = y
            passe = np.concatenate([passe[:, 1:], y[:, None]], axis=1)
        return out

    def rayon_spectral(self, B: np.ndarray | None = None) -> np.ndarray:
        """Plus grand module des valeurs propres de la matrice compagnon (pour B ou des tirages (n, k, nv))."""
        Bs = self.B[None] if B is None else B
        nv, p = len(self.variables), self.p
        out = []
        for b in Bs:
            C = np.zeros((nv * p, nv * p))
            C[:nv] = b[1:].T
            C[nv:, :-nv] = np.eye(nv * (p - 1))
            out.append(np.max(np.abs(np.linalg.eigvals(C))))
        return np.array(out)


def estimer_bvar(donnees: pd.DataFrame, variables: list, p: int, grille: dict, exclusion: dict | None = None,
                 moyenne=1.0, decroissance: float = 1.0, eps: float = 1e-5, ordre_ar: int = 1,
                 affiner: bool = True, soc_variables: list | None = None) -> BVAR:
    """Estime le BVAR : choix de (λ, μ, δ) par vraisemblance marginale, puis postérieur conjugué.

    `exclusion` = {"debut": "AAAA-MM", "fin": "AAAA-MM"} : les mois expliqués de cette fenêtre sont retirés
    de l'estimation (ils restent utilisés comme retards des mois suivants).
    `moyenne` : scalaire, ou dict {variable: valeur ou liste de valeurs} ; une liste est choisie par vraisemblance
    marginale avec les autres hyperparamètres (variables absentes du dict : 1).
    `soc_variables` : variables du bloc sum-of-coefficients (toutes si None).
    """
    if isinstance(moyenne, dict):
        choix = {v: (moyenne.get(v, 1.0) if isinstance(moyenne.get(v, 1.0), list) else [moyenne.get(v, 1.0)])
                 for v in variables}
        candidats = [np.array(c, float) for c in product(*[choix[v] for v in variables])]
        a_choisir = [v for v in variables if len(choix[v]) > 1]
    else:
        candidats, a_choisir = [np.full(len(variables), float(moyenne))], []
    soc_masque = None if soc_variables is None else np.array([v in soc_variables for v in variables])
    y = donnees[variables].to_numpy(float)
    Y, X = matrices_var(y, p)
    dates = donnees.index[p:]
    if exclusion:
        garder = ~((dates >= pd.Period(exclusion["debut"], "M")) & (dates <= pd.Period(exclusion["fin"], "M")))
        Y, X, dates = Y[garder], X[garder], dates[garder]
    sigma = ecarts_types_ar(y, ordre_ar)
    ybar0 = y[:p].mean(0)

    def lml(lam, mu, delta, moy):
        Yd, Xd = observations_fictives(sigma, ybar0, p, lam, mu, delta, moy, decroissance, eps, soc_masque)
        return log_vraisemblance_marginale(Y, X, Yd, Xd)

    noms = ["lambda", "mu", "delta"]
    lignes = []
    for ic, moy in enumerate(candidats):
        for l, m, d in product(grille["lambda"], grille["mu"], grille["delta"]):
            lignes.append({"lambda": l, "mu": m, "delta": d, "_moy": ic, "log_ml": lml(l, m, d, moy),
                           **{f"moyenne_{v}": float(moy[variables.index(v)]) for v in a_choisir}})
    tab = pd.DataFrame(lignes).sort_values("log_ml", ascending=False).reset_index(drop=True)
    meilleur = {k: tab.iloc[0][k] if grille[k][0] is not None else None for k in noms}
    moy = candidats[int(tab.iloc[0]["_moy"])]
    tab = tab.drop(columns="_moy")
    actifs = [k for k in noms if meilleur[k] is not None]
    if affiner and actifs:
        # Optimisation locale en log, bornée à [min/2, 2 × max] de la grille : on reste dans la zone explorée.
        bornes = [(np.log(min(grille[k]) / 2), np.log(2 * max(grille[k]))) for k in actifs]

        def f(z):
            h = dict(meilleur, **{k: float(np.exp(v)) for k, v in zip(actifs, z)})
            return -lml(h["lambda"], h["mu"], h["delta"], moy)
        r = minimize(f, np.log([meilleur[k] for k in actifs]), method="L-BFGS-B", bounds=bornes)
        if r.success and -r.fun > tab.iloc[0]["log_ml"]:
            meilleur.update({k: float(np.exp(v)) for k, v in zip(actifs, r.x)})
    lam, mu, delta = meilleur["lambda"], meilleur["mu"], meilleur["delta"]
    Yd, Xd = observations_fictives(sigma, ybar0, p, lam, mu, delta, moy, decroissance, eps, soc_masque)
    Ys, Xs = np.vstack([Yd, Y]), np.vstack([Xd, X])
    B, S, XtX = _ols(Ys, Xs)
    return BVAR(variables=list(variables), p=p, B=B, S=S, XtX=XtX, dof=int(Ys.shape[0] - X.shape[1]),
                hyper={"lambda": float(lam), "mu": None if mu is None else float(mu),
                       "delta": None if delta is None else float(delta),
                       **{f"moyenne_{v}": float(moy[variables.index(v)]) for v in variables}},
                log_ml=float(lml(lam, mu, delta, moy)), sigma=sigma, ybar0=ybar0, n_obs=len(Y), dates=dates, grille=tab)
