# Refonte 28/11/2026 : extrait de l'ancien paquet (scoring.py) sans changement du code des fonctions.
"""Outils du cours de scoring (chapitre 6) : discrétisation χ², WoE / IV, grille de score.

    from ecl_prepay.models import chimerge, appliquer_coupures, woe_iv, grille_de_score

* ChiMerge (Kerber, 1992) : on part de classes fines (quantiles), puis on fusionne pas à pas
  les deux classes ADJACENTES dont les taux de la cible sont les moins différents (χ² le plus petit),
  tant que ce χ² est sous le seuil (3,84 = χ²(1) à 5 %) ou qu'il reste trop de classes,
  ou qu'une classe est trop petite. Le seuil porte sur les classes voisines.
* WoE (weight of evidence) et IV (information value) mesurent le pouvoir discriminant d'une variable.
* La grille de score convertit les coefficients d'un logit sur indicatrices en points (0 à 1000) :
  plus le score est élevé, plus le risque est faible.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SEUIL_CHI2_5PCT = 3.841


def _chi2_adjacent(a: np.ndarray, b: np.ndarray) -> float:
    """χ² d'indépendance du tableau 2 × 2 (classe a / classe b) × (non-événement / événement)."""
    t = np.array([a, b], dtype=float)
    tot = t.sum()
    if tot == 0:
        return 0.0
    att = t.sum(1, keepdims=True) * t.sum(0, keepdims=True) / tot
    with np.errstate(divide="ignore", invalid="ignore"):
        c = np.where(att > 0, (t - att) ** 2 / att, 0.0)
    return float(c.sum())


def chimerge(x: pd.Series, y: pd.Series, n_init: int = 40, max_classes: int = 6,
             seuil: float = SEUIL_CHI2_5PCT, part_min: float = 0.05) -> list[float]:
    """Coupures (bornes supérieures incluses, sans la dernière) de la discrétisation ChiMerge.

    x : variable quantitative (les valeurs manquantes sont ignorées : à traiter comme une classe à part),
    y : cible binaire 0/1. Retourne la liste triée des coupures c_1 < ... < c_{m-1} :
    classe j = ]c_{j-1}, c_j].
    """
    d = pd.DataFrame({"x": x, "y": y}).dropna()
    qs = np.unique(np.quantile(d["x"], np.linspace(0, 1, n_init + 1)[1:-1]))
    coupures = list(qs)

    def comptes(cps):
        cl = np.searchsorted(np.asarray(cps), d["x"].to_numpy(), side="left")
        tab = pd.crosstab(cl, d["y"]).reindex(range(len(cps) + 1), fill_value=0)
        for col in (0, 1):
            if col not in tab:
                tab[col] = 0
        return tab[[0, 1]].to_numpy()

    n = len(d)
    while coupures:
        t = comptes(coupures)
        chi = np.array([_chi2_adjacent(t[i], t[i + 1]) for i in range(len(t) - 1)])
        taille = t.sum(1)
        trop_petite = taille < part_min * n
        if chi.min() >= seuil and len(t) <= max_classes and not trop_petite.any():
            break
        if trop_petite.any():
            # on fusionne la plus petite classe avec sa voisine la plus proche (χ² le plus petit)
            j = int(np.argmin(taille))
            voisins = [i for i in (j - 1, j) if 0 <= i < len(chi)]
            i = min(voisins, key=lambda v: chi[v])
        else:
            i = int(np.argmin(chi))
        del coupures[i]                      # fusion des classes i et i+1
    return [float(c) for c in coupures]


def appliquer_coupures(x: pd.Series, coupures: list[float], manquant: str | None = "manquant",
                       fmt: str = "{:g}") -> pd.Series:
    """Classe ordonnée « ≤ c1 », « c1–c2 », ..., « > c_m » ; NaN → classe `manquant` (si donnée)."""
    bornes = [-np.inf] + list(coupures) + [np.inf]
    lab = []
    for a, b in zip(bornes[:-1], bornes[1:]):
        if a == -np.inf:
            lab.append("≤ " + fmt.format(b))
        elif b == np.inf:
            lab.append("> " + fmt.format(a))
        else:
            lab.append(fmt.format(a) + "–" + fmt.format(b))
    s = pd.cut(x, bornes, labels=lab)
    if manquant is not None and x.isna().any():
        s = s.cat.add_categories(manquant).fillna(manquant)
    return s


def woe_iv(classe: pd.Series, y: pd.Series) -> tuple[pd.DataFrame, float]:
    """Tableau effectif / taux / WoE par classe, et IV de la variable.
    WoE = ln(part des non-événements / part des événements) : WoE > 0 = classe peu risquée."""
    t = pd.crosstab(classe, y).reindex(columns=[0, 1], fill_value=0)
    bons = (t[0] + 0.5) / (t[0].sum() + 0.5 * len(t))
    mauvais = (t[1] + 0.5) / (t[1].sum() + 0.5 * len(t))
    out = pd.DataFrame({"effectif": t.sum(1), "part": t.sum(1) / t.values.sum(), "taux": t[1] / t.sum(1),
                        "woe": np.log(bons / mauvais)})
    out["iv"] = (bons - mauvais) * out["woe"]
    return out, float(out["iv"].sum())


def grille_de_score(coefs: pd.Series, variables: dict[str, list[str]], total: int = 1000) -> pd.DataFrame:
    """Grille de score à partir d'un logit (risque) sur indicatrices.

    `variables` : {variable: [noms des indicatrices, y compris la modalité de référence]} ;
    une modalité absente de `coefs` (la référence) a un coefficient 0.
    Points de la modalité j de la variable v :  total × (max_v − β_vj) / Σ_v (max_v − min_v).
    La meilleure modalité (risque le plus faible) de chaque variable reçoit le plus de points ;
    la somme des maxima vaut `total`.
    """
    lignes = []
    for v, mods in variables.items():
        b = pd.Series({m: float(coefs.get(m, 0.0)) for m in mods})
        lignes.append(pd.DataFrame({"variable": v, "modalite": b.index, "coef": b.values,
                                    "ecart_max": b.max() - b.values, "etendue": b.max() - b.min()}))
    g = pd.concat(lignes, ignore_index=True)
    somme = g.groupby("variable")["etendue"].first().sum()
    contrib = g.groupby("variable")["etendue"].first() / somme
    # Les arrondis indépendants des maxima pouvaient donner 999 ou 1001 points.
    maxima = np.floor(total * contrib).astype(int)
    reste = total - maxima.sum()
    arrondir = (total * contrib - maxima).nlargest(reste).index
    maxima.loc[arrondir] += 1
    etendue = g["etendue"].where(g["etendue"] > 0, 1.0)
    g["points"] = np.round(g["variable"].map(maxima) * g["ecart_max"] / etendue).astype(int)
    g["contribution_variable"] = g["variable"].map(contrib)
    return g[["variable", "modalite", "coef", "points", "contribution_variable"]]
