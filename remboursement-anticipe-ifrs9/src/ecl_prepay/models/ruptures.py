# Refonte 28/11/2026 : extrait de l'ancien paquet (ruptures.py) sans changement du code des fonctions.
"""Tests de rupture structurelle.

Deux familles d'outils :

1. Séries temporelles (niveau portefeuille), y_t = x_t' β_j + u_t sur le régime j :
   - `bai_perron`   : datation de m ruptures par programmation dynamique (Bai et Perron, 1998, 2003) :
                      minimise la somme des carrés des résidus sur toutes les partitions admissibles ;
                      nombre de ruptures choisi par BIC et par le critère de Liu, Wu et Zidek (1997, LWZ) ;
   - `sup_wald`     : test d'existence d'une rupture à date inconnue (Andrews, 1993), Wald robuste
                      à l'hétéroscédasticité et à l'autocorrélation (Newey-West), découpage de 15 %.
                      Valeurs critiques d'Andrews (2003, tableau 1, π0 = 0,15) ;
   - `test_ruptures_multiples` : tests sup-F(m) et UDmax de Bai et Perron (2003), valeurs critiques
                      simulées pour notre longueur minimale de régime ;
   - `ic_date_rupture` : intervalle de confiance d'une date de rupture (Bai, 1997), sous l'hypothèse
                      de résidus homoscédastiques entre régimes (variance HAC commune).

2. Modèle micro (logit en temps discret) :
   - `chow_wald`    : test de Chow sous forme de Wald, sur les interactions X × indicatrice de régime ;
                      la variance est celle du modèle estimé (par exemple groupée par prêt et par mois).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import chi2

# Andrews (2003), valeurs critiques corrigées du sup-Wald, π0 = 0,15 : {q : (10 %, 5 %, 1 %)}
ANDREWS_CV = {1: (7.17, 8.85, 12.35), 2: (10.01, 11.79, 15.83), 3: (12.27, 14.15, 18.12)}


def _ols(X: np.ndarray, y: np.ndarray):
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    return b, e


def nw_lag(T: int) -> int:
    """Nombre de retards de Newey-West : floor(4 (T/100)^(2/9))."""
    return int(np.floor(4 * (T / 100) ** (2 / 9)))


def hac(X: np.ndarray, e: np.ndarray, lag: int | None = None) -> np.ndarray:
    """Variance HAC (Newey-West, noyau de Bartlett) de l'estimateur MCO."""
    T = len(e)
    L = nw_lag(T) if lag is None else lag
    g = X * e[:, None]
    S = g.T @ g
    for l in range(1, L + 1):
        w = 1 - l / (L + 1)
        G = g[l:].T @ g[:-l]
        S += w * (G + G.T)
    XtX_inv = np.linalg.inv(X.T @ X)
    return XtX_inv @ S @ XtX_inv


def _ssr_matrice(X: np.ndarray, y: np.ndarray, h: int) -> np.ndarray:
    """SSR[i, j] = somme des carrés des résidus de l'OLS sur les observations i..j (incluses), longueur ≥ h."""
    T = len(y)
    ssr = np.full((T, T), np.inf)
    for i in range(T):
        for j in range(i + h - 1, T):
            _, e = _ols(X[i:j + 1], y[i:j + 1])
            ssr[i, j] = e @ e
    return ssr


def bai_perron(y, X=None, m_max: int = 5, h: int | None = None, trim: float = 0.10) -> dict:
    """Datation des ruptures par programmation dynamique (Bai et Perron, 2003).

    y : série (T,), X : régresseurs (T, q) dont les coefficients peuvent rompre (constante seule si None).
    h : longueur minimale d'un régime (par défaut trim × T).
    Retourne, pour m = 0..m_max : les dates de rupture (indice de la dernière observation du régime),
    la SSR, le BIC et le LWZ ; et le nombre retenu par chacun des deux critères.
    """
    y = np.asarray(y, dtype=float)
    T = len(y)
    constante = X is None
    X = np.ones((T, 1)) if X is None else np.asarray(X, dtype=float).reshape(T, -1)
    q = X.shape[1]
    h = max(int(np.ceil(trim * T)), q + 1) if h is None else h
    m_max = min(m_max, T // h - 1)
    ssr = _ssr_moyenne(y, h) if constante else _ssr_matrice(X, y, h)

    # cout[m][j] = SSR minimale de y[0..j] avec m ruptures ; arg[m][j] = position de la dernière rupture
    cout = [ssr[0].copy()]
    arg = [np.full(T, -1)]
    for m in range(1, m_max + 1):
        c = np.full(T, np.inf)
        a = np.full(T, -1)
        for j in range((m + 1) * h - 1, T):
            k = np.arange(m * h - 1, j - h + 1)
            v = cout[m - 1][k] + ssr[k + 1, j]
            if len(v):
                c[j], a[j] = v.min(), k[np.argmin(v)]
        cout.append(c)
        arg.append(a)

    res = []
    for m in range(m_max + 1):
        dates, j = [], T - 1
        for mm in range(m, 0, -1):
            j = arg[mm][j]
            dates.append(int(j))
        dates = sorted(dates)
        S = cout[m][T - 1]
        p = (m + 1) * q + m                                   # coefficients + dates
        bic = np.log(S / T) + p * np.log(T) / T
        # LWZ (1997) : pénalité plus forte, convergente même avec des erreurs autocorrélées
        lwz = np.log(S / (T - p)) + p * 0.299 * np.log(T) ** 2.1 / T
        res.append({"m": m, "dates": dates, "SSR": S, "BIC": bic, "LWZ": lwz})
    tab = pd.DataFrame(res).set_index("m")
    return {"table": tab, "m_bic": int(tab["BIC"].idxmin()), "m_lwz": int(tab["LWZ"].idxmin()), "h": h, "q": q}


def sup_wald(y, X=None, trim: float = 0.15, lag: int | None = None) -> dict:
    """Test sup-Wald d'Andrews (1993) d'une rupture à date inconnue, Wald HAC (Newey-West).

    Modèle y = X β + (X·1{t > k}) δ + u ; H0 : δ = 0 pour toute date k de [trim·T, (1-trim)·T].
    """
    y = np.asarray(y, dtype=float)
    T = len(y)
    X = np.ones((T, 1)) if X is None else np.asarray(X, dtype=float).reshape(T, -1)
    q = X.shape[1]
    stats = {}
    for k in range(int(np.ceil(trim * T)), int(np.floor((1 - trim) * T))):
        D = (np.arange(T) >= k).astype(float)[:, None]
        Z = np.hstack([X, X * D])
        b, e = _ols(Z, y)
        V = hac(Z, e, lag)
        d, Vd = b[q:], V[q:, q:]
        stats[k] = float(d @ np.linalg.solve(Vd, d))
    s = pd.Series(stats)
    cv = ANDREWS_CV.get(q)
    return {"stat": float(s.max()), "date": int(s.idxmax()), "q": q, "valeurs_critiques": cv,
            "rejet_5pct": bool(cv is not None and s.max() > cv[1]),
            "rejet_1pct": bool(cv is not None and s.max() > cv[2]), "trajectoire": s}


def ic_date_rupture(y, X, dates: list[int], niveau: float = 0.95, lag: int | None = None) -> list[tuple]:
    """Intervalle de confiance des dates de rupture (Bai, 1997), cas d'une constante qui rompt.

    Pour un changement de moyenne Δ entre deux régimes adjacents, la date estimée vérifie
    (Δ² / σ²_LR)(k̂ − k0) → argmax (W(s) − |s|/2) ; quantiles 95 % : ± 11,03 ; 90 % : ± 7,69.
    """
    y = np.asarray(y, dtype=float)
    T = len(y)
    q_ = {0.95: 11.03, 0.90: 7.69}[niveau]
    bornes = [0] + [d + 1 for d in dates] + [T]
    out = []
    for r, d in enumerate(dates):
        g1, g2 = y[bornes[r]:bornes[r + 1]], y[bornes[r + 1]:bornes[r + 2]]
        delta = g2.mean() - g1.mean()
        seg = np.r_[g1 - g1.mean(), g2 - g2.mean()]
        sig2 = hac(np.ones((len(seg), 1)), seg, lag)[0, 0] * len(seg)    # variance de long terme
        demi = int(np.ceil(q_ * sig2 / delta ** 2))
        out.append((max(d - demi, 0), min(d + demi, T - 1)))
    return out


def _ssr_moyenne(y: np.ndarray, h: int) -> np.ndarray:
    """Version rapide de `_ssr_matrice` pour une constante seule (sommes cumulées)."""
    T = len(y)
    c1, c2 = np.r_[0.0, np.cumsum(y)], np.r_[0.0, np.cumsum(y ** 2)]
    i, j = np.meshgrid(np.arange(T), np.arange(T), indexing="ij")
    n = j - i + 1
    with np.errstate(invalid="ignore", divide="ignore"):
        s = (c2[j + 1] - c2[i]) - (c1[j + 1] - c1[i]) ** 2 / n
    return np.where(n >= h, s, np.inf)


def sup_f(y, X=None, dates: list[int] | None = None, lag: int | None = None) -> float:
    """Statistique F de Bai et Perron pour m ruptures aux dates données (H0 : aucune rupture) :
    Wald robuste (HAC) sur les écarts de coefficients entre régimes, divisé par m·q."""
    y = np.asarray(y, dtype=float)
    T = len(y)
    X = np.ones((T, 1)) if X is None else np.asarray(X, dtype=float).reshape(T, -1)
    q, m = X.shape[1], len(dates)
    bornes = [0] + [d + 1 for d in dates] + [T]
    Z = np.hstack([X * ((np.arange(T) >= bornes[r]) & (np.arange(T) < bornes[r + 1]))[:, None] for r in range(m + 1)])
    b, e = _ols(Z, y)
    V = hac(Z, e, lag) if lag != 0 else np.linalg.inv(Z.T @ Z) * (e @ e) / (T - Z.shape[1])
    R = np.zeros((m * q, (m + 1) * q))
    for r in range(m):
        R[r * q:(r + 1) * q, r * q:(r + 1) * q] = -np.eye(q)
        R[r * q:(r + 1) * q, (r + 1) * q:(r + 2) * q] = np.eye(q)
    Rb = R @ b
    return float(Rb @ np.linalg.solve(R @ V @ R.T, Rb) / (m * q))


def test_ruptures_multiples(y, X=None, m_max: int = 5, h: int = 12, n_sim: int = 400, seed: int = 0) -> pd.DataFrame:
    """Tests sup-F(m) de Bai et Perron pour m = 1..m_max, et UDmax = max_m sup-F(m).

    Dates : celles de la programmation dynamique. Statistique : Wald HAC (Newey-West).
    Valeurs critiques et p-valeurs par **simulation** de la loi sous H0 (bruit blanc gaussien de même
    longueur, même longueur minimale de régime h, mêmes régresseurs), plutôt que par les tables de
    Bai et Perron (2003), qui ne couvrent pas exactement notre découpage.
    """
    y = np.asarray(y, dtype=float)
    T = len(y)
    Xa = np.ones((T, 1)) if X is None else np.asarray(X, dtype=float).reshape(T, -1)
    bp = bai_perron(y, X, m_max=m_max, h=h)
    m_max = int(bp["table"].index.max())
    obs = {m: sup_f(y, X, bp["table"].loc[m, "dates"]) for m in range(1, m_max + 1)}
    rng = np.random.default_rng(seed)
    sims = np.zeros((n_sim, m_max))
    for s in range(n_sim):
        ys = rng.normal(size=T)
        if X is None:
            ssr = _ssr_moyenne(ys, h)
            bps = _dp_depuis_ssr(ssr, T, h, m_max)
        else:
            bps = bai_perron(ys, Xa, m_max=m_max, h=h)["table"]["dates"].to_dict()
        for m in range(1, m_max + 1):
            sims[s, m - 1] = sup_f(ys, X, bps[m], lag=0)
    lignes = []
    for m in range(1, m_max + 1):
        lignes.append({"m": m, "dates": bp["table"].loc[m, "dates"], "sup-F": obs[m],
                       "valeur critique 5 %": np.quantile(sims[:, m - 1], 0.95),
                       "valeur critique 1 %": np.quantile(sims[:, m - 1], 0.99),
                       "p-valeur": float((sims[:, m - 1] >= obs[m]).mean())})
    out = pd.DataFrame(lignes).set_index("m")
    udmax_obs, udmax_sim = max(obs.values()), sims.max(axis=1)
    out.attrs["UDmax"] = {"stat": udmax_obs, "valeur critique 5 %": float(np.quantile(udmax_sim, 0.95)),
                          "p-valeur": float((udmax_sim >= udmax_obs).mean())}
    out.attrs["m_BIC"], out.attrs["m_LWZ"] = bp["m_bic"], bp["m_lwz"]
    return out


def _dp_depuis_ssr(ssr: np.ndarray, T: int, h: int, m_max: int) -> dict:
    """Dates optimales pour m = 1..m_max à partir d'une matrice SSR (programmation dynamique)."""
    cout, arg = [ssr[0].copy()], [np.full(T, -1)]
    for m in range(1, m_max + 1):
        c, a = np.full(T, np.inf), np.full(T, -1)
        for j in range((m + 1) * h - 1, T):
            k = np.arange(m * h - 1, j - h + 1)
            v = cout[m - 1][k] + ssr[k + 1, j]
            if len(v):
                c[j], a[j] = v.min(), k[np.argmin(v)]
        cout.append(c)
        arg.append(a)
    out = {}
    for m in range(1, m_max + 1):
        dates, j = [], T - 1
        for mm in range(m, 0, -1):
            j = arg[mm][j]
            dates.append(int(j))
        out[m] = sorted(dates)
    return out


def chow_wald(res, noms: list[str]) -> dict:
    """Test de Chow (forme Wald) : nullité jointe des coefficients `noms` (interactions avec le régime)."""
    b = res.params[noms].to_numpy()
    V = res.cov_params().loc[noms, noms].to_numpy()
    W = float(b @ np.linalg.pinv(V) @ b)
    df = int(np.linalg.matrix_rank(V))
    return {"Wald": W, "ddl": df, "p": float(chi2.sf(W, df)), "Wald/ddl": W / df}
