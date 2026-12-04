"""Couche 1 : scénarios macro IFRS 9 pondérés, tirés de la distribution prédictive du BVAR.

1. Le BVAR simule N trajectoires de (PMMS 30, 100 × log FHFA, chômage) sur `horizon_explicite` mois (V5).
2. Au-delà, retour linéaire vers l'ancrage de long terme jusqu'à `fin_retour`, plat ensuite (`prolonger`).
3. Indice de sévérité de chaque trajectoire (V13) : z(Δ chômage) − z(Δ log FHFA) sur 36 mois, standardisé.
4. Quadrature de Gauss à 3 points sur la loi EMPIRIQUE de l'indice (V3) : nœuds et poids reproduisent
   exactement ses moments d'ordre 0 à 5 (pour une loi normale : nœuds 0 et ±√3, poids 2/3 et 1/6).
5. Scénario associé à un nœud = moyenne des `voisins` trajectoires dont l'indice est le plus proche.
6. Comparaison : régions 20 / 60 / 20 (moyenne de chaque région, poids = masse de la région).
7. ECL de référence (V12) : 1 000 trajectoires tirées par strate de sévérité (`tirage_stratifie`).

Le sens des taux dans l'adverse n'est pas imposé (V2) : il sort du BVAR.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

VARS = ["pmms30", "log_hpi", "chomage"]


def ancrages(macro: pd.DataFrame) -> dict:
    """Ancrages de long terme : moyennes de la fenêtre d'estimation (taux, chômage) et croissance mensuelle
    moyenne des prix (en points de 100 × log)."""
    return {"pmms30": float(macro["pmms30"].mean()), "chomage": float(macro["chomage"].mean()),
            "croissance_log_hpi": float(macro["log_hpi"].diff().mean())}


def prolonger(traj: np.ndarray, ancrage: dict, h_exp: int, fin_retour: int, horizon_total: int,
              mode: str = "melange", variables: list = VARS) -> np.ndarray:
    """Prolonge des trajectoires simulées jusqu'à `horizon_total` mois (V5), avec un poids de l'ancrage
    w_h = (h − h_exp) / (fin_retour − h_exp), borné à [0, 1].

    mode « melange » (défaut ; `traj` doit couvrir `fin_retour` mois) : entre h_exp et fin_retour, chaque
      trajectoire du BVAR continue et se mélange à l'ancrage, x_h = (1 − w_h) x_sim,h + w_h ancrage ;
      pas de cassure au mois h_exp.
    mode « interpolation » (`traj` couvre h_exp mois) : trait droit de la valeur au mois h_exp vers l'ancrage.
    Prix : la même règle s'applique à la croissance mensuelle de 100 × log FHFA (le niveau reste continu).
    Au-delà de fin_retour : ancrage (taux, chômage) et croissance de long terme (prix).
    """
    n, h_sim, nv = traj.shape
    if mode == "melange" and h_sim < fin_retour:
        raise ValueError("mode « melange » : simuler jusqu'à fin_retour")
    out = np.empty((n, horizon_total, nv))
    out[:, :h_exp] = traj[:, :h_exp]
    h = np.arange(h_exp + 1, horizon_total + 1)
    w = np.clip((h - h_exp) / (fin_retour - h_exp), 0, 1)
    k = min(h_sim, horizon_total) - h_exp if mode == "melange" else 0          # mois simulés au-delà de h_exp
    for j, v in enumerate(variables):
        x = traj[:, :, j]
        if v == "log_hpi":
            if mode == "melange":
                g_sim = np.diff(x[:, h_exp - 1:h_exp + k], axis=1)
                g_sim = np.concatenate([g_sim, np.zeros((n, len(h) - k))], axis=1)
            else:
                g0 = (x[:, h_exp - 1] - x[:, h_exp - 13]) / 12
                g_sim = np.repeat(g0[:, None], len(h), 1)
            g = (1 - w)[None] * g_sim + w[None] * ancrage["croissance_log_hpi"]
            out[:, h_exp:, j] = x[:, h_exp - 1:h_exp] + np.cumsum(g, axis=1)
        else:
            if mode == "melange":
                base = np.concatenate([x[:, h_exp:h_exp + k], np.repeat(x[:, -1:], len(h) - k, 1)], axis=1)
            else:
                base = np.repeat(x[:, h_exp - 1:h_exp], len(h), 1)
            out[:, h_exp:, j] = (1 - w)[None] * base + w[None] * ancrage[v]
    return out


def en_niveaux(traj: np.ndarray, variables: list, macro: pd.DataFrame) -> np.ndarray:
    """Convertit des trajectoires du modèle (variables de `variables`) en (pmms30, log_hpi, chomage).

    Si les prix sont modélisés en différence du log (`dlog_hpi`), le niveau est reconstruit exactement par cumul
    depuis le dernier niveau observé : log_hpi_{t+h} = log_hpi_t + Σ dlog_hpi.
    """
    out = np.empty(traj.shape[:2] + (len(VARS),))
    for j, v in enumerate(VARS):
        if v in variables:
            out[:, :, j] = traj[:, :, variables.index(v)]
        elif v == "log_hpi" and "dlog_hpi" in variables:
            out[:, :, j] = float(macro["log_hpi"].iloc[-1]) + np.cumsum(traj[:, :, variables.index("dlog_hpi")], axis=1)
        else:
            raise ValueError(f"variable {v} absente du modèle")
    return out


def indice_severite(traj: np.ndarray, y0: np.ndarray, horizon: int, poids: dict,
                    variables: list = VARS) -> np.ndarray:
    """Indice standardisé : poids_u·z(Δ chômage) − poids_h·z(Δ log FHFA), variations sur `horizon` mois."""
    iu, ih = variables.index("chomage"), variables.index("log_hpi")
    du = traj[:, horizon - 1, iu] - y0[iu]
    dh = traj[:, horizon - 1, ih] - y0[ih]
    z = lambda a: (a - a.mean()) / a.std()
    s = poids["chomage"] * z(du) - poids["log_hpi"] * z(dh)
    return (s - s.mean()) / s.std()


def quadrature_gauss(x: np.ndarray, n: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """Quadrature de Gauss à n points pour la loi empirique de x (Stieltjes puis Golub-Welsch).

    Retourne (nœuds, poids) tels que Σ w_k f(x_k) = moyenne de f(x) exactement pour tout polynôme de degré ≤ 2n−1.
    """
    x = np.asarray(x, float)
    w = np.full(len(x), 1 / len(x))
    a, b = [], []
    p_prec, p = np.zeros_like(x), np.ones_like(x)
    norme_prec = None
    for j in range(n):
        norme = np.sum(w * p * p)
        a.append(np.sum(w * x * p * p) / norme)
        if j:
            b.append(norme / norme_prec)
        p_suiv = (x - a[-1]) * p - (b[-1] if j else 0.0) * p_prec
        p_prec, p, norme_prec = p, p_suiv, norme
    J = np.diag(a) + np.diag(np.sqrt(b), 1) + np.diag(np.sqrt(b), -1)
    noeuds, vecteurs = np.linalg.eigh(J)
    return noeuds, vecteurs[0] ** 2


def tirage_stratifie(s: np.ndarray, n: int, strates: int, rng: np.random.Generator) -> np.ndarray:
    """Indices de n trajectoires : n / strates tirées au hasard dans chaque quantile de l'indice s."""
    bornes = np.quantile(s, np.linspace(0, 1, strates + 1))
    classe = np.clip(np.searchsorted(bornes, s, side="right") - 1, 0, strates - 1)
    par_strate = n // strates
    return np.concatenate([rng.choice(np.flatnonzero(classe == c), par_strate, replace=False) for c in range(strates)])


@dataclass
class ResultatScenarios:
    trajectoires: np.ndarray      # (N, horizon_total, nv) prolongées
    ecarts: np.ndarray            # (N, horizon_total) écart 30/15 simulé
    severite: np.ndarray          # (N,)
    noeuds: np.ndarray
    poids: np.ndarray
    scenarios: pd.DataFrame       # format long : methode, scenario, h, mois, variables, poids
    resume: dict = field(default_factory=dict)


def _scenario(traj, ecart_moyen, idx, nom, methode, poids, mois, ecart_modele):
    m = traj[idx].mean(0)
    d = pd.DataFrame(m, columns=VARS)
    d.insert(0, "h", np.arange(1, len(d) + 1))
    d.insert(1, "mois", mois)
    d["ecart"] = ecart_moyen
    d["pmms15"] = ecart_modele.pmms15(d["pmms30"].to_numpy(), ecart_moyen)
    d["hpi"] = np.exp(d["log_hpi"] / 100)
    d.insert(0, "scenario", nom)
    d.insert(0, "methode", methode)
    d["poids"] = poids
    return d


def construire(bvar, ecart_modele, macro: pd.DataFrame, cfg: dict, rng: np.random.Generator) -> ResultatScenarios:
    """Simule, prolonge, mesure la sévérité et construit les scénarios (quadrature et régions)."""
    sim, sev_cfg, sc_cfg = cfg["simulation"], cfg["severite"], cfg["scenarios"]
    N, h_exp, h_tot = sim["tirages"], sim["horizon_explicite"], sim["horizon_total"]
    y = macro[VARS].to_numpy(float)
    mode = sim.get("mode_retour", "melange")
    traj = bvar.simuler(macro[bvar.variables].to_numpy(float), sim["fin_retour"] if mode == "melange" else h_exp, N, rng)
    traj = en_niveaux(traj, bvar.variables, macro)
    planchers = sim.get("planchers", {})
    touches = {}
    for v, pl in planchers.items():
        j = VARS.index(v)
        touches[v] = float((traj[:, :, j] < pl).any(axis=1).mean())
        traj[:, :, j] = np.maximum(traj[:, :, j], pl)
    anc = ancrages(macro)
    traj = prolonger(traj, anc, h_exp, sim["fin_retour"], h_tot, mode)
    ecarts = ecart_modele.simuler(N, h_tot, rng, horizon_chocs=h_exp)
    s = indice_severite(traj, y[-1], sev_cfg["horizon"], sev_cfg["poids"])

    noeuds, poids = quadrature_gauss(s, sc_cfg["noeuds"])
    mois = pd.period_range(macro.index[-1] + 1, periods=h_tot, freq="M")
    e_moy = ecart_modele.moyenne(h_tot)
    noms = ["favorable", "central", "adverse"] if sc_cfg["noeuds"] == 3 else [f"noeud_{k + 1}" for k in range(len(noeuds))]
    blocs, voisins = [], []
    for nom, x, w in zip(noms, noeuds, poids):
        idx = np.argsort(np.abs(s - x))[:sc_cfg["voisins"]]
        voisins.append(idx)
        blocs.append(_scenario(traj, e_moy, idx, nom, "quadrature", w, mois, ecart_modele))
    q_bas, q_haut = np.quantile(s, sc_cfg["comparaison_regions"])
    regions = {"favorable": s <= q_bas, "central": (s > q_bas) & (s < q_haut), "adverse": s >= q_haut}
    for nom, masque in regions.items():
        blocs.append(_scenario(traj, e_moy, np.flatnonzero(masque), nom, "regions", masque.mean(), mois, ecart_modele))
    scen = pd.concat(blocs, ignore_index=True)

    rang = lambda x: float((s < x).mean())
    resume = {
        "noeuds": noeuds.tolist(), "poids": poids.tolist(), "percentiles_noeuds": [rang(x) for x in noeuds],
        "voisins_plage_percentiles": [[rang(s[i].min()), rang(s[i].max())] for i in voisins],
        "ancrages": anc, "part_trajectoires_sous_plancher": touches,
        "asymetrie_severite": float(((s - s.mean()) ** 3).mean() / s.std() ** 3),
        "kurtosis_severite": float(((s - s.mean()) ** 4).mean() / s.std() ** 4),
    }
    return ResultatScenarios(trajectoires=traj, ecarts=ecarts, severite=s, noeuds=noeuds, poids=poids,
                             scenarios=scen, resume=resume)


def eventail(res: ResultatScenarios, mois: pd.PeriodIndex, horizon: int,
             quantiles=(0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95), ecart_modele=None) -> pd.DataFrame:
    """Quantiles des trajectoires, mois par mois, pour chaque variable (PMMS 15 ans inclus si `ecart_modele`)."""
    lignes = []
    series = {v: res.trajectoires[:, :horizon, j] for j, v in enumerate(VARS)}
    if ecart_modele is not None:
        series["pmms15"] = ecart_modele.pmms15(series["pmms30"], res.ecarts[:, :horizon])
    for v, x in series.items():
        q = np.quantile(x, quantiles, axis=0)
        d = pd.DataFrame(q.T, columns=[f"p{int(100 * a):02d}" for a in quantiles])
        d.insert(0, "mois", mois[:horizon]); d.insert(0, "h", np.arange(1, horizon + 1)); d.insert(0, "variable", v)
        lignes.append(d)
    return pd.concat(lignes, ignore_index=True)


def controle_hors_periode(res: ResultatScenarios, realise: pd.DataFrame, debut: pd.Period, ecart_modele) -> pd.DataFrame:
    """Rang (percentile) des valeurs réalisées après la date d'arrêté dans la distribution simulée."""
    lignes = []
    for t in realise.index:
        h = (t - debut).n                      # 1 = premier mois après l'arrêté
        if h < 1 or h > res.trajectoires.shape[1]:
            continue
        sims = {v: res.trajectoires[:, h - 1, j] for j, v in enumerate(VARS)}
        sims["pmms15"] = ecart_modele.pmms15(sims["pmms30"], res.ecarts[:, h - 1])
        for v, x in sims.items():
            obs = realise.at[t, v]
            if pd.notna(obs):
                lignes.append({"mois": t, "h": h, "variable": v, "realise": float(obs), "mediane": float(np.median(x)),
                               "percentile": float((x < obs).mean())})
    return pd.DataFrame(lignes)
