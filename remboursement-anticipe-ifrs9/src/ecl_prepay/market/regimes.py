"""Régimes de taux immobiliers et position du portefeuille face au marché (Phase 3).

  * `cycles`        : phases de hausse et de baisse du PMMS (points de retournement : un sommet ou un creux
                      est retenu s'il est suivi d'un mouvement d'au moins `seuil` points) ;
  * `regimes_markov`: modèle de Markov à changement de régime sur les variations mensuelles du PMMS
                      (moyenne et variance propres à chaque régime) ;
  * `position_portefeuille` : mois par mois, taux moyen du stock de prêts, PMMS de même durée, et part des
                      prêts selon leur incitation à refinancer (taux du contrat − PMMS décalé).

Le portefeuille est 100 % à taux fixe (JOURNAL.md, 28/11/2026) : le seul canal des taux vers le crédit est le
remboursement anticipé, via l'incitation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.loans import yyyymm_to_index
from .incitation import poids_30_ans


def cycles(serie: pd.Series, seuil: float = 1.0) -> pd.DataFrame:
    """Phases de hausse et de baisse entre points de retournement (filtre « zigzag »).

    Un sommet (ou un creux) est retenu dès que la série en redescend (ou en remonte) d'au moins `seuil`.
    La dernière phase, non confirmée par un retournement, est marquée `complete = False`.
    Retourne une ligne par phase : debut, fin, sens, niveaux, amplitude (points), durée (mois), vitesse (pt/an).
    """
    x = serie.dropna()
    v, idx = x.to_numpy(float), x.index
    pivots, tendance, haut, bas, ext = [], 0, 0, 0, 0
    for i in range(1, len(v)):
        if tendance == 0:                                   # tant que le premier mouvement n'est pas établi
            haut = i if v[i] > v[haut] else haut
            bas = i if v[i] < v[bas] else bas
            if v[i] - v[bas] >= seuil:
                pivots, tendance, ext = [bas], 1, i
            elif v[haut] - v[i] >= seuil:
                pivots, tendance, ext = [haut], -1, i
        elif tendance == 1:
            if v[i] > v[ext]:
                ext = i
            elif v[ext] - v[i] >= seuil:
                pivots.append(ext); tendance, ext = -1, i
        else:
            if v[i] < v[ext]:
                ext = i
            elif v[i] - v[ext] >= seuil:
                pivots.append(ext); tendance, ext = 1, i
    if not pivots:
        return pd.DataFrame()
    pivots.append(ext)
    if ext != len(v) - 1:
        pivots.append(len(v) - 1)
    lignes = []
    for j, (a, b) in enumerate(zip(pivots[:-1], pivots[1:])):
        duree = (idx[b] - idx[a]).n
        lignes.append({"debut": idx[a], "fin": idx[b], "sens": "hausse" if v[b] > v[a] else "baisse",
                       "niveau_debut": v[a], "niveau_fin": v[b], "amplitude": v[b] - v[a], "duree_mois": duree,
                       "vitesse_pt_an": 12 * (v[b] - v[a]) / duree if duree else np.nan,
                       "complete": j < len(pivots) - 2 - (ext != len(v) - 1)})
    return pd.DataFrame(lignes)


def regimes_markov(dy: pd.Series, k: int, graine: int = 0, essais: int = 8, ecart_type_min: float = 0.1):
    """Régimes de Markov sur les variations mensuelles : moyenne et variance par régime.

    Les solutions dégénérées (un régime dont l'écart-type est inférieur à `ecart_type_min` fois celui de la série,
    où la vraisemblance tend vers l'infini) sont écartées. Ajout 29/11/2026 : sans ce garde-fou, une estimation à
    3 régimes pouvait retenir un régime de variance nulle et fausser le choix par BIC.

    Retourne (tableau des régimes trié par volatilité croissante, probabilités lissées, BIC, résultat statsmodels).
    """
    from statsmodels.tsa.regime_switching.markov_regression import MarkovRegression

    import warnings
    mod = MarkovRegression(dy.to_numpy(float), k_regimes=k, trend="c", switching_variance=True)
    # Plusieurs départs à graines fixées (certains aboutissent à un régime dégénéré et échouent) :
    # on garde la meilleure vraisemblance, ce qui rend le résultat reproductible.
    res = None
    for essai in range(essais):
        np.random.seed(graine + essai)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                r = mod.fit(search_reps=10 if essai else 0, disp=False)
        except (np.linalg.LinAlgError, ValueError):
            continue
        sig = np.sqrt([r.params[r.model.param_names.index(f"sigma2[{j}]")] for j in range(k)])
        if np.min(sig) < ecart_type_min * float(np.std(dy)):
            continue                                       # solution dégénérée
        if np.isfinite(r.llf) and (res is None or r.llf > res.llf + 1e-9):
            res = r
    if res is None:
        raise RuntimeError(f"aucune estimation du modèle de Markov à {k} régimes n'a abouti")
    noms = res.model.param_names
    moy = np.array([res.params[noms.index(f"const[{j}]")] for j in range(k)])
    var = np.array([res.params[noms.index(f"sigma2[{j}]")] for j in range(k)])
    P = res.regime_transition                            # P[i, j, 0] = P(régime i | régime j précédent)
    persistance = np.array([P[j, j, 0] for j in range(k)])
    probas = pd.DataFrame(res.smoothed_marginal_probabilities, index=dy.index)
    ordre = np.argsort(var)
    tab = pd.DataFrame({"regime": range(1, k + 1), "moyenne_pt_mois": moy[ordre], "ecart_type_pt_mois": np.sqrt(var[ordre]),
                        "persistance": persistance[ordre], "duree_moyenne_mois": 1 / (1 - persistance[ordre]),
                        "part_du_temps": probas.to_numpy()[:, ordre].mean(0)})
    probas = probas.iloc[:, ordre]
    probas.columns = [f"regime_{j}" for j in range(1, k + 1)]
    return tab, probas, float(res.bic), res


def position_portefeuille(prets: pd.DataFrame, marche: pd.DataFrame, debut: str, fin: int, decalage: int,
                          groupes: dict, seuils: list, noeuds=None) -> pd.DataFrame:
    """Position du stock de prêts face au marché, mois par mois et par groupe de durée.

    `prets` : load_loans (first_pay, event_month, orig_rate, orig_term, orig_upb). Un prêt est en portefeuille du
    mois de son 1er paiement à celui de son événement (ou `fin`, AAAAMM). `marche` : colonnes pmms30 et pmms15,
    index Period mensuel. Incitation = taux du contrat − PMMS de même durée observé `decalage` mois plus tôt
    (interpolé selon la durée du contrat, voir market/incitation.py).
    Comptages exacts par tableau de différences sur les couples (taux, poids du 30 ans).
    Modifié 29/11/2026 : PMMS de même durée interpolé prêt par prêt, nœuds calés sur les données (avant : PMMS 15
    ou 30 ans par groupe).
    """
    mois = pd.period_range(debut, pd.Period(str(fin), "M") if not isinstance(fin, pd.Period) else fin, freq="M")
    m0, M = mois[0].year * 12 + mois[0].month, len(mois)
    s = np.maximum(yyyymm_to_index(prets["first_pay"]).to_numpy() - m0, 0)
    e = yyyymm_to_index(prets["event_month"].fillna(fin).astype(int)).to_numpy() - m0
    garde = (e >= 0) & (s < M)
    p = prets.loc[garde]
    s, e = s[garde], np.minimum(e[garde], M - 1)
    couples = np.c_[p["orig_rate"].to_numpy(float), poids_30_ans(p["orig_term"].to_numpy(), noeuds)]
    uniques, rang = np.unique(couples, axis=0, return_inverse=True)
    rang = rang.ravel()
    taux, w30 = uniques[:, 0], uniques[:, 1]
    mkt = marche.reindex(mois - decalage)
    p15, p30 = mkt["pmms15"].to_numpy(), mkt["pmms30"].to_numpy()
    ref_couple = p15[:, None] + w30[None, :] * (p30 - p15)[:, None]          # mois × couple
    lignes = []
    for nom, (bas, haut) in groupes.items():
        g = ((p["orig_term"] >= bas) & (p["orig_term"] <= haut)).to_numpy()
        for poids_nom, w in [("nombre", np.ones(g.sum())), ("montant", p.loc[g, "orig_upb"].to_numpy(float))]:
            A = np.zeros((M + 1, len(taux)))
            np.add.at(A, (s[g], rang[g]), w)
            np.add.at(A, (e[g] + 1, rang[g]), -w)
            A = np.cumsum(A, axis=0)[:M]
            tot = A.sum(1)
            den = np.where(tot > 0, tot, np.nan)
            ref = (A * ref_couple).sum(1) / den                                  # PMMS de référence moyen du groupe
            d = pd.DataFrame({"mois": mois, "groupe": nom, "ponderation": poids_nom, "encours": tot,
                              "taux_moyen_stock": (A @ taux) / den, "pmms_reference": ref})
            d["incitation_moyenne"] = d["taux_moyen_stock"] - d["pmms_reference"]
            inc = taux[None, :] - ref_couple
            for sl in seuils:
                cle = f"part_incitation_sup_{sl:+g}" if sl >= 0 else f"part_incitation_inf_{sl:+g}"
                masque = inc > sl if sl >= 0 else inc < sl
                d[cle] = (A * masque).sum(1) / den
            lignes.append(d)
    return pd.concat(lignes, ignore_index=True)


def incitation_a_l_arrete(prets: pd.DataFrame, marche: pd.DataFrame, fin: int, decalage: int,
                          noeuds=None) -> pd.DataFrame:
    """Prêts actifs à la date d'arrêté `fin` (AAAAMM) : incitation = taux du contrat − PMMS de même durée
    observé `decalage` mois plus tôt (interpolé selon la durée, voir market/incitation.py), encours, génération."""
    a = prets.loc[prets["event"].eq(0) & prets["upb_final"].gt(0),
                  ["loan_id", "vintage", "orig_rate", "orig_term", "upb_final"]].copy()
    t = pd.Period(str(fin), "M") - decalage
    w = poids_30_ans(a["orig_term"].to_numpy(), noeuds)
    a["pmms_reference"] = marche.at[t, "pmms15"] + w * (marche.at[t, "pmms30"] - marche.at[t, "pmms15"])
    a["incitation"] = a["orig_rate"] - a["pmms_reference"]
    return a


def part_dans_la_monnaie(actifs: pd.DataFrame, pmms30: np.ndarray, ecart_30_15: float, seuil: float,
                         ponderation: str = "encours", noeuds=None) -> pd.DataFrame:
    """Part du portefeuille actif dont l'incitation dépasserait `seuil` si le PMMS 30 ans valait chaque niveau de
    `pmms30` (PMMS 15 ans = PMMS 30 − `ecart_30_15` ; durées intermédiaires interpolées), à composition inchangée."""
    w = actifs["upb_final"].to_numpy(float) if ponderation == "encours" else np.ones(len(actifs))
    taux = actifs["orig_rate"].to_numpy(float)
    w30 = poids_30_ans(actifs["orig_term"].to_numpy(), noeuds)
    lignes = []
    for niveau in pmms30:
        ref = niveau - (1 - w30) * ecart_30_15
        lignes.append({"pmms30": float(niveau), "part": float(w[taux > ref + seuil].sum() / w.sum())})
    return pd.DataFrame(lignes)


# ── Ajout 29/11/2026 : corrélations selon le régime (V2) et variations du PMMS à 1 et 3 ans (V4) ──────────────────

PAIRES = [("pmms30", "chomage"), ("pmms30", "prix"), ("chomage", "prix")]


def variations_macro(m: pd.DataFrame, h: int) -> pd.DataFrame:
    """Variations sur `h` mois : PMMS 30 ans et chômage en points, prix en % (100 × Δlog FHFA)."""
    return pd.DataFrame({"pmms30": m["pmms30"].diff(h), "chomage": m["chomage"].diff(h),
                         "prix": m["log_hpi"].diff(h)}).dropna()


def correlation_ponderee(x: np.ndarray, y: np.ndarray, w: np.ndarray | None = None) -> float:
    """Corrélation de Pearson avec poids (w = None : poids égaux)."""
    w = np.ones(len(x)) if w is None else np.asarray(w, float)
    w = w / w.sum()
    mx, my = w @ x, w @ y
    cxy = w @ ((x - mx) * (y - my))
    return float(cxy / np.sqrt((w @ (x - mx) ** 2) * (w @ (y - my) ** 2)))


def _blocs(n: int, bloc: int, rng) -> np.ndarray:
    """Indices d'un tirage bootstrap par blocs circulaires de longueur `bloc`."""
    k = int(np.ceil(n / bloc))
    debuts = rng.integers(0, n, k)
    return ((debuts[:, None] + np.arange(bloc)[None, :]) % n).ravel()[:n]


def correlations_par_regime(m: pd.DataFrame, p_agite: pd.Series, horizons: list, bloc: int, tirages: int,
                            graine: int = 0) -> pd.DataFrame:
    """Corrélations entre les variations de taux, chômage et prix : sur toute la période, dans le régime calme et
    dans le régime agité. Chaque mois est pondéré par sa probabilité de régime, moyennée sur la fenêtre de la
    variation. Intervalle à 90 % par bootstrap par blocs."""
    lignes = []
    for h in horizons:
        d = variations_macro(m, h)
        pa = p_agite.rolling(h, min_periods=h).mean().reindex(d.index)
        d = d.loc[pa.notna()]
        pa = pa.dropna().to_numpy()
        poids = {"ensemble": np.ones(len(d)), "régime calme": 1 - pa, "régime agité": pa}
        rng = np.random.default_rng(graine)
        tirages_idx = [_blocs(len(d), bloc, rng) for _ in range(tirages)]
        for nom, w in poids.items():
            for a, b in PAIRES:
                x, y = d[a].to_numpy(), d[b].to_numpy()
                boot = [correlation_ponderee(x[i], y[i], w[i]) for i in tirages_idx]
                lignes.append({"horizon_mois": h, "decoupage": nom, "paire": f"{a}–{b}",
                               "correlation": correlation_ponderee(x, y, w),
                               "ic90_bas": float(np.nanquantile(boot, 0.05)), "ic90_haut": float(np.nanquantile(boot, 0.95)),
                               "mois_equivalents": float(w.sum() ** 2 / (w ** 2).sum())})
    return pd.DataFrame(lignes)


def bilan_episodes(m: pd.DataFrame, episodes: dict) -> pd.DataFrame:
    """Variation de chaque série entre le mois précédant le début de l'épisode et sa fin."""
    lignes = []
    for nom, (debut, fin) in episodes.items():
        a, b = pd.Period(debut, "M") - 1, pd.Period(fin, "M")
        lignes.append({"episode": nom, "debut": debut, "fin": fin, "duree_mois": (b - a).n,
                       "pmms30_pt": m.at[b, "pmms30"] - m.at[a, "pmms30"],
                       "chomage_pt": m.at[b, "chomage"] - m.at[a, "chomage"],
                       "prix_pct": 100 * (np.exp((m.at[b, "log_hpi"] - m.at[a, "log_hpi"]) / 100) - 1)})
    return pd.DataFrame(lignes)


def correlations_decalees(m: pd.DataFrame, h: int, decalage_max: int) -> pd.DataFrame:
    """Corrélation entre ΔPMMS sur h mois en t et Δchômage (et Δprix) sur h mois en t + k, k de −max à +max.
    k > 0 : le taux bouge avant le chômage."""
    d = variations_macro(m, h)
    lignes = []
    for k in range(-decalage_max, decalage_max + 1):
        for b in ["chomage", "prix"]:
            z = pd.concat([d["pmms30"], d[b].shift(-k)], axis=1).dropna()
            lignes.append({"decalage_mois": k, "serie": b, "correlation": correlation_ponderee(z.iloc[:, 0].to_numpy(),
                                                                                                 z.iloc[:, 1].to_numpy())})
    return pd.DataFrame(lignes)


def taux_selon_chomage(dpmms: np.ndarray, dchom: np.ndarray, classes: list) -> pd.DataFrame:
    """Variation moyenne et médiane du PMMS selon la classe de variation du chômage (même horizon)."""
    bornes = [-np.inf] + list(classes) + [np.inf]
    noms = [f"chômage < {classes[0]:+g} pt"] + [f"{a:+g} à {b:+g} pt" for a, b in zip(classes[:-1], classes[1:])] \
        + [f"chômage ≥ {classes[-1]:+g} pt"]
    cl = pd.cut(dchom, bornes, labels=noms, right=False)
    t = pd.DataFrame({"classe": cl, "dpmms": dpmms}).groupby("classe", observed=False)["dpmms"]
    return pd.DataFrame({"part": t.size() / len(dpmms), "dpmms_moyenne": t.mean(), "dpmms_mediane": t.median(),
                         "part_baisse_taux": t.apply(lambda s: (s < 0).mean())}).reset_index()


def quantiles_variations(serie: pd.Series, h: int, quantiles: list, chocs: list) -> dict:
    """Quantiles des variations sur h mois et fréquence des chocs : P(Δ ≤ c) pour c < 0, P(Δ ≥ c) pour c > 0."""
    d = serie.diff(h).dropna().to_numpy()
    res = {"n_mois": int(len(d)), "periodes_independantes": round(len(d) / h, 1)}
    res.update({f"q{int(round(100 * q)):02d}": float(np.quantile(d, q)) for q in quantiles})
    res.update({f"freq_{c:+g}pt": float((d <= c).mean() if c < 0 else (d >= c).mean()) for c in chocs})
    return res


def variations_par_niveau(serie: pd.Series, h: int, niveaux: list) -> pd.DataFrame:
    """Variation sur h mois selon le niveau du taux au départ."""
    d = pd.DataFrame({"depart": serie.shift(h), "variation": serie.diff(h)}).dropna()
    d["niveau"] = pd.cut(d["depart"], niveaux, right=False,
                         labels=[f"{a}–{b} %" if b < 100 else f"≥ {a} %" for a, b in zip(niveaux[:-1], niveaux[1:])])
    g = d.groupby("niveau", observed=True)["variation"]
    return pd.DataFrame({"n_mois": g.size(), "q05": g.quantile(0.05), "mediane": g.median(), "q95": g.quantile(0.95),
                         "freq_baisse_2pt": g.apply(lambda s: (s <= -2).mean()),
                         "freq_hausse_2pt": g.apply(lambda s: (s >= 2).mean())}).reset_index()
