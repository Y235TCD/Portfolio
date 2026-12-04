"""Validation du générateur de scénarios : stationnarité, réponses aux chocs, momentum des prix,
backtest des prévisions de densité et modèles challengers.

Modèles comparés (interface commune `prevoir(macro_estimation, H, N, rng) -> {variable: (N, H)}`) :
  * principal      BVAR à 3 variables (taux et chômage en niveau, prix en différence du log) + écart AR(1)
                   indépendant (config/scenarios.yaml) ;
  * bvar_niveaux   même BVAR avec les prix en niveau de log (version précédente, pour comparaison) ;
  * var_diff       VAR en différences, retards choisis par BIC, chocs gaussiens (challenger 1) ;
  * bvar4          BVAR à 4 variables avec l'écart 30/15 en niveau (challenger 2).
Tous les modèles reçoivent la même prolongation au-delà de 36 mois (V5) et les mêmes planchers.

Métriques par variable et par horizon : couverture des intervalles à 50 et 90 %, rang du réalisé dans la
distribution simulée (PIT), CRPS empirique (plus petit = meilleure prévision de densité), erreur de la médiane.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .bvar import estimer_bvar, matrices_var
from .couche1 import VARS, ancrages, en_niveaux, prolonger
from .ecart import EcartAR1

VARIABLES_EVAL = ["pmms30", "pmms15", "log_hpi", "chomage"]


# ------------------------------------------------------------------ stationnarité (descriptif)
def stationnarite(macro: pd.DataFrame, variables=("pmms30", "log_hpi", "chomage", "ecart")) -> pd.DataFrame:
    """ADF (H0 : racine unitaire) et KPSS (H0 : stationnarité) en niveau et en différence première."""
    import warnings

    from statsmodels.tsa.stattools import adfuller, kpss
    lignes = []
    for v in variables:
        for forme, x in [("niveau", macro[v]), ("différence", macro[v].diff().dropna())]:
            tendance = "ct" if (v == "log_hpi" and forme == "niveau") else "c"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                adf = adfuller(x.to_numpy(), regression=tendance, autolag="AIC")
                kp = kpss(x.to_numpy(), regression=tendance, nlags="auto")
            lignes.append({"variable": v, "forme": forme, "deterministe": tendance,
                           "adf_stat": adf[0], "adf_p": adf[1], "kpss_stat": kp[0], "kpss_p": kp[1],
                           "lecture": ("stationnaire" if adf[1] < 0.05 and kp[1] > 0.05 else
                                       "racine unitaire" if adf[1] > 0.05 and kp[1] < 0.05 else "ambigu")})
    return pd.DataFrame(lignes)


# ------------------------------------------------------------------ réponses aux chocs
def reponses_chocs(B: np.ndarray, Sigma: np.ndarray, p: int, variables: list, ordre: list, horizon: int) -> np.ndarray:
    """Réponses (horizon+1, réponse, choc) à des chocs orthogonaux d'un écart-type (Cholesky dans `ordre`).

    `B` (k, n) au format de `matrices_var` ; le choc j est celui de la variable ordre[j].
    """
    n = len(variables)
    A = [B[1 + l * n:1 + (l + 1) * n].T for l in range(p)]               # y_t = Σ A_l y_{t-l}
    idx = [variables.index(v) for v in ordre]
    L = np.linalg.cholesky(Sigma[np.ix_(idx, idx)])
    P = np.zeros((n, n))
    P[np.ix_(idx, range(n))] = L
    psi = [np.eye(n)]
    for h in range(1, horizon + 1):
        psi.append(sum(A[l - 1] @ psi[h - l] for l in range(1, min(h, p) + 1)))
    return np.array([m @ P for m in psi])


def reponses_posterieures(bvar, ordre: list, horizon: int, n: int, rng: np.random.Generator,
                          quantiles=(0.16, 0.5, 0.84)) -> np.ndarray:
    """Quantiles postérieurs des réponses : (len(quantiles), horizon+1, réponse, choc).

    Les noms de `ordre` sont ceux des niveaux (log_hpi). Si le modèle porte la différence du log, le choc
    « log_hpi » est celui de dlog_hpi et la réponse du niveau des prix est le cumul de la réponse de la croissance.
    """
    ordre_m = ["dlog_hpi" if (v == "log_hpi" and "dlog_hpi" in bvar.variables) else v for v in ordre]
    Bs, Ss = bvar.tirer(n, rng)
    r = np.array([reponses_chocs(b, s, bvar.p, bvar.variables, ordre_m, horizon) for b, s in zip(Bs, Ss)])
    if "dlog_hpi" in bvar.variables:
        j = bvar.variables.index("dlog_hpi")
        r[:, :, j, :] = np.cumsum(r[:, :, j, :], axis=1)
    return np.quantile(r, quantiles, axis=0)


def noms_niveaux(variables: list) -> list:
    return ["log_hpi" if v == "dlog_hpi" else v for v in variables]


SIGNES_ATTENDUS = {   # (réponse, choc) : signe attendu entre 12 et 36 mois
    ("log_hpi", "pmms30"): -1, ("chomage", "pmms30"): +1,
    ("log_hpi", "chomage"): -1, ("pmms30", "chomage"): -1,
    ("chomage", "log_hpi"): -1,
}


def verdict_signes(q: np.ndarray, variables: list, ordre: list, horizons=(12, 24, 36)) -> pd.DataFrame:
    """Compare les réponses médianes et la bande 16–84 % aux signes attendus."""
    lignes = []
    for (rep, choc), s in SIGNES_ATTENDUS.items():
        i, j = variables.index(rep), ordre.index(choc)
        for h in horizons:
            bas, med, haut = q[0, h, i, j], q[1, h, i, j], q[2, h, i, j]
            if s * bas > 0 and s * haut > 0:
                v = "conforme"
            elif s * bas < 0 and s * haut < 0:
                v = "contraire"
            elif s * med > 0:
                v = "bon signe, non significatif"
            else:
                v = "nul (bande contenant 0)"
            lignes.append({"choc": choc, "reponse": rep, "h": h, "signe_attendu": s, "p16": bas, "mediane": med,
                           "p84": haut, "verdict": v})
    return pd.DataFrame(lignes)


# ------------------------------------------------------------------ momentum des prix
def autocorrelations(x: np.ndarray, retards=(1, 3, 12)) -> dict:
    x = np.asarray(x, float) - np.mean(x)
    return {r: float(np.sum(x[r:] * x[:-r]) / np.sum(x * x)) for r in retards}


def momentum_prix(macro: pd.DataFrame, traj_brutes: np.ndarray, j_hpi: int, fenetre: int = 72,
                  retards=(1, 3, 12)) -> pd.DataFrame:
    """Autocorrélations de la croissance mensuelle des prix : historique (fenêtres de `fenetre` mois)
    contre trajectoires simulées par le BVAR (avant prolongation), et volatilité de la croissance sur 12 mois."""
    g = macro["log_hpi"].diff().dropna().to_numpy()
    hist = [autocorrelations(g[i:i + fenetre], retards) for i in range(0, len(g) - fenetre + 1, 12)]
    gs = np.diff(traj_brutes[:, :, j_hpi], axis=1)
    sim = [autocorrelations(x, retards) for x in gs]
    lignes = []
    for r in retards:
        lignes.append({"indicateur": f"autocorrélation retard {r}",
                       "historique_mediane": float(np.median([d[r] for d in hist])),
                       "simule_mediane": float(np.median([d[r] for d in sim])),
                       "simule_p10": float(np.quantile([d[r] for d in sim], 0.1)),
                       "simule_p90": float(np.quantile([d[r] for d in sim], 0.9))})
    # Volatilité de la croissance sur 12 mois À L'INTÉRIEUR d'une fenêtre de `fenetre` mois (historique : fenêtres
    # glissantes, pas de 12 mois ; simulé : chaque trajectoire), pour comparer des grandeurs de même nature.
    lh = macro["log_hpi"].to_numpy()
    vol_h = [np.std(lh[i + 12:i + fenetre + 1] - lh[i:i + fenetre - 11]) for i in range(0, len(lh) - fenetre, 12)]
    a12s = traj_brutes[:, 12:, j_hpi] - traj_brutes[:, :-12, j_hpi]
    vol_s = a12s.std(axis=1)
    lignes.append({"indicateur": f"écart-type de la croissance sur 12 mois dans une fenêtre de {fenetre} mois",
                   "historique_mediane": float(np.median(vol_h)), "simule_mediane": float(np.median(vol_s)),
                   "simule_p10": float(np.quantile(vol_s, 0.1)), "simule_p90": float(np.quantile(vol_s, 0.9))})
    # Croissance cumulée sur 36 mois : dispersion entre fenêtres historiques et entre trajectoires
    c36h = lh[36:] - lh[:-36]
    c36s = traj_brutes[:, 35, j_hpi] - lh[-1]                     # départ = dernier mois observé
    lignes.append({"indicateur": "écart-type de la croissance cumulée sur 36 mois (points de 100 × log)",
                   "historique_mediane": float(np.std(c36h)), "simule_mediane": float(np.std(c36s)),
                   "simule_p10": np.nan, "simule_p90": np.nan})
    return pd.DataFrame(lignes)


# ------------------------------------------------------------------ métriques de prévision de densité
def crps_echantillon(x: np.ndarray, y: float) -> float:
    """CRPS empirique : E|X − y| − ½ E|X − X'|, X tiré de l'échantillon x."""
    x = np.sort(np.asarray(x, float))
    n = len(x)
    e1 = np.mean(np.abs(x - y))
    e2 = 2 * np.sum((2 * np.arange(1, n + 1) - n - 1) * x) / n ** 2
    return float(e1 - 0.5 * e2)


def evaluer(sims: dict, realise: pd.DataFrame, origine: pd.Period, horizons, depart: dict) -> pd.DataFrame:
    """Métriques par variable et horizon. `log_hpi` est évalué en variation depuis l'origine (≈ %)."""
    lignes = []
    for v, x in sims.items():
        for h in horizons:
            t = origine + h
            if t not in realise.index or h > x.shape[1] or pd.isna(realise.at[t, v]):
                continue
            s, r = x[:, h - 1], float(realise.at[t, v])
            if v == "log_hpi":
                s, r = s - depart[v], r - depart[v]
            q = np.quantile(s, [0.05, 0.25, 0.5, 0.75, 0.95])
            lignes.append({"origine": str(origine), "variable": v, "h": h, "realise": r, "mediane": q[2],
                           "erreur_mediane": q[2] - r, "dans_50": q[1] <= r <= q[3], "dans_90": q[0] <= r <= q[4],
                           "pit": float((s < r).mean()), "crps": crps_echantillon(s, r)})
    return pd.DataFrame(lignes)


# ------------------------------------------------------------------ modèles
def _planchers(traj, variables, planchers):
    for v, pl in planchers.items():
        if v in variables:
            j = variables.index(v)
            traj[:, :, j] = np.maximum(traj[:, :, j], pl)
    return traj


def estimer_selon_config(macro: pd.DataFrame, cfg: dict, variables: list | None = None, hyper: dict | None = None):
    """BVAR estimé avec les réglages de config/scenarios.yaml (grille de vraisemblance marginale, sans
    optimisation locale), ou avec des hyperparamètres `hyper` imposés (clés lambda, mu, delta, moyenne_<variable>)."""
    b = cfg["bvar"]
    variables = variables or b["variables"]
    moyenne = b["prior"]["moyenne_premier_retard"]
    if hyper:
        grille = {k: [hyper[k]] for k in ("lambda", "mu", "delta")}
        moyenne = {v: hyper.get(f"moyenne_{v}", 1.0) for v in variables}
    else:
        grille = b["hyperparametres"]
    return estimer_bvar(macro, variables, b["retards"], grille, exclusion=b["exclusion"], moyenne=moyenne,
                        decroissance=b["prior"]["decroissance_retards"], eps=b["prior"]["constante_diffuse"],
                        ordre_ar=b["prior"]["retard_ar_echelle"], affiner=False,
                        soc_variables=b["prior"].get("sum_of_coefficients_sur"))


def prevoir_principal(macro: pd.DataFrame, cfg: dict, H: int, N: int, rng: np.random.Generator,
                      hyper: dict | None = None, mu_ecart=None, variables: list | None = None) -> dict:
    """Modèle principal : BVAR 3 variables (hyperparamètres par vraisemblance marginale, ou `hyper` imposés)
    + écart AR(1) ; même prolongation et mêmes planchers que le pipeline. `variables` : autre jeu de variables
    (par exemple les prix en niveau de log, pour comparaison)."""
    sim = cfg["simulation"]
    m = estimer_selon_config(macro, cfg, variables, hyper)
    e = EcartAR1.estimer(macro["ecart"], cfg["ecart_15_30"]["moyenne"] if mu_ecart is None else mu_ecart,
                         cfg["ecart_15_30"]["plancher"])
    traj = en_niveaux(m.simuler(macro[m.variables].to_numpy(float), sim["fin_retour"], N, rng), m.variables, macro)
    traj = _planchers(traj, VARS, sim.get("planchers", {}))
    traj = prolonger(traj, ancrages(macro), sim["horizon_explicite"], sim["fin_retour"], max(H, sim["fin_retour"]),
                     sim.get("mode_retour", "melange"), VARS)[:, :H]
    ec = e.simuler(N, H, rng, horizon_chocs=sim["horizon_explicite"])
    out = {v: traj[:, :, j] for j, v in enumerate(VARS)}
    out["pmms15"] = e.pmms15(out["pmms30"], ec)
    out["_modele"] = m
    out["_ecart_negatif"] = float((ec < 0).any(axis=1).mean())
    return out


class VARDiff:
    """Challenger 1 : VAR en différences premières avec constante, retards par BIC, chocs gaussiens
    (estimation par MCO, sans incertitude sur les paramètres)."""

    def __init__(self, variables, retards_max: int = 13):
        self.variables, self.retards_max = list(variables), retards_max

    def estimer(self, macro: pd.DataFrame) -> "VARDiff":
        d = macro[self.variables].diff().dropna().to_numpy(float)
        T0 = len(d) - self.retards_max
        crit = {}
        for p in range(1, self.retards_max + 1):
            Y, X = matrices_var(d[self.retards_max - p:], p)                  # même échantillon pour tous les p
            B = np.linalg.lstsq(X, Y, rcond=None)[0]
            E = Y - X @ B
            S = E.T @ E / len(E)
            crit[p] = np.linalg.slogdet(S)[1] + np.log(T0) / T0 * B.size
        self.p = min(crit, key=crit.get)
        Y, X = matrices_var(d, self.p)
        self.B = np.linalg.lstsq(X, Y, rcond=None)[0]
        E = Y - X @ self.B
        self.Sigma = E.T @ E / (len(E) - X.shape[1])
        self.bic = crit
        return self

    def simuler(self, macro: pd.DataFrame, H: int, N: int, rng) -> np.ndarray:
        y = macro[self.variables].to_numpy(float)
        d = np.diff(y, axis=0)
        n = len(self.variables)
        L = np.linalg.cholesky(self.Sigma)
        passe = np.repeat(d[-self.p:][None], N, 0)
        niveau = np.repeat(y[-1][None], N, 0)
        out = np.empty((N, H, n))
        for h in range(H):
            x = np.concatenate([np.ones((N, 1)), passe[:, ::-1].reshape(N, -1)], axis=1)
            dx = x @ self.B + rng.standard_normal((N, n)) @ L.T
            niveau = niveau + dx
            out[:, h] = niveau
            passe = np.concatenate([passe[:, 1:], dx[:, None]], axis=1)
        return out


def prevoir_var_diff(macro: pd.DataFrame, cfg: dict, H: int, N: int, rng) -> dict:
    sim, variables = cfg["simulation"], VARS
    m = VARDiff(variables, cfg["bvar"]["retards"]).estimer(macro)
    traj = _planchers(m.simuler(macro, sim["fin_retour"], N, rng), variables, sim.get("planchers", {}))
    traj = prolonger(traj, ancrages(macro), sim["horizon_explicite"], sim["fin_retour"], max(H, sim["fin_retour"]),
                     sim.get("mode_retour", "melange"), variables)[:, :H]
    e = EcartAR1.estimer(macro["ecart"], cfg["ecart_15_30"]["moyenne"], cfg["ecart_15_30"]["plancher"])
    ec = e.simuler(N, H, rng, horizon_chocs=sim["horizon_explicite"])
    out = {v: traj[:, :, j] for j, v in enumerate(variables)}
    out["pmms15"] = e.pmms15(out["pmms30"], ec)
    out["_modele"] = m
    out["_ecart_negatif"] = float((ec < 0).any(axis=1).mean())
    return out


def prevoir_bvar4(macro: pd.DataFrame, cfg: dict, H: int, N: int, rng) -> dict:
    """Challenger 2 : BVAR à 4 variables (les 3 du principal + l'écart 30/15 en niveau, prior marche aléatoire,
    dans le bloc sum-of-coefficients) ; PMMS15 = PMMS30 − max(écart, 0)."""
    sim = cfg["simulation"]
    base = cfg["bvar"]["variables"]
    variables = base[:1] + ["ecart"] + base[1:]
    c4 = {**cfg, "bvar": {**cfg["bvar"], "prior": {**cfg["bvar"]["prior"],
          "sum_of_coefficients_sur": list(cfg["bvar"]["prior"].get("sum_of_coefficients_sur") or base) + ["ecart"]}}}
    m = estimer_selon_config(macro, c4, variables)
    brut = m.simuler(macro[variables].to_numpy(float), sim["fin_retour"], N, rng)
    j_e = variables.index("ecart")
    traj = np.concatenate([en_niveaux(brut, variables, macro), brut[:, :, [j_e]]], axis=2)
    noms = VARS + ["ecart"]
    traj = _planchers(traj, noms, sim.get("planchers", {}))
    anc = dict(ancrages(macro), ecart=float(macro["ecart"].mean()))
    traj = prolonger(traj, anc, sim["horizon_explicite"], sim["fin_retour"], max(H, sim["fin_retour"]),
                     sim.get("mode_retour", "melange"), noms)[:, :H]
    out = {v: traj[:, :, j] for j, v in enumerate(noms)}
    out["_ecart_negatif"] = float((out["ecart"] < 0).any(axis=1).mean())
    out["pmms15"] = out["pmms30"] - np.maximum(out.pop("ecart"), cfg["ecart_15_30"]["plancher"])
    out["_modele"] = m
    return out


def prevoir_bvar_niveaux(macro: pd.DataFrame, cfg: dict, H: int, N: int, rng) -> dict:
    """Version précédente : prix en niveau de log, marche aléatoire et sum-of-coefficients sur les trois variables
    (réglages de `bvar.prior.comparaison_niveaux`), pour mesurer l'apport de la nouvelle spécification."""
    ancien = cfg["bvar"]["prior"].get("comparaison_niveaux", {"moyenne": 1.0, "sum_of_coefficients_sur": None})
    c = {**cfg, "bvar": {**cfg["bvar"], "prior": {**cfg["bvar"]["prior"], "moyenne_premier_retard": ancien["moyenne"],
                                                   "sum_of_coefficients_sur": ancien["sum_of_coefficients_sur"]}}}
    return prevoir_principal(macro, c, H, N, rng, variables=cfg["bvar"]["variables_niveaux_comparaison"])


MODELES = {"principal": prevoir_principal, "bvar_niveaux": prevoir_bvar_niveaux, "var_diff": prevoir_var_diff,
           "bvar4": prevoir_bvar4}


def backtest(macro_complet: pd.DataFrame, cfg: dict, origines, horizons, N: int, graine: int,
             modeles=MODELES) -> tuple[pd.DataFrame, dict]:
    """Estime chaque modèle sur 1991-09 → origine, simule, évalue sur les mois réalisés après l'origine."""
    lignes, infos = [], {}
    debut = macro_complet.index[0]
    for k, o in enumerate(origines):
        o = pd.Period(o, "M")
        est = macro_complet.loc[debut:o]
        depart = {v: float(est[v].iloc[-1]) for v in VARIABLES_EVAL}
        for nom, f in modeles.items():
            rng = np.random.default_rng(graine + 1000 * k)
            sims = f(est, cfg, max(horizons), N, rng)
            infos[(nom, str(o))] = {"ecart_negatif": sims.pop("_ecart_negatif"), "modele": sims.pop("_modele")}
            ev = evaluer({v: sims[v] for v in VARIABLES_EVAL}, macro_complet, o, horizons, depart)
            ev.insert(0, "modele", nom)
            lignes.append(ev)
    return pd.concat(lignes, ignore_index=True), infos


def synthese_backtest(ev: pd.DataFrame, horizons=(12, 24, 36)) -> pd.DataFrame:
    """Moyennes par modèle, variable et horizon : couverture 50 / 90 %, CRPS, erreur absolue de la médiane."""
    e = ev[ev["h"].isin(horizons)]
    return (e.groupby(["variable", "h", "modele"])
             .agg(n=("crps", "size"), couverture_50=("dans_50", "mean"), couverture_90=("dans_90", "mean"),
                  crps=("crps", "mean"), erreur_abs_mediane=("erreur_mediane", lambda x: np.mean(np.abs(x))))
             .reset_index())
