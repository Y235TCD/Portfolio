"""Taux de marché de même durée que le contrat, pour l'incitation à refinancer.

Ajout 29/11/2026 (accord de Youss). Freddie Mac ne publie que les PMMS 15 et 30 ans. Pour un contrat de durée T
(en mois), le taux de marché de référence est

    PMMS(T) = PMMS15 + w(T) · (PMMS30 − PMMS15)

où w(T), le poids du 30 ans, est interpolé linéairement entre des nœuds calés sur les données
(config/donnees.yaml, pmms_de_meme_duree) : 0 à 15 ans, ≈ 0,66 à 20 ans, 1 à 30 ans, borné en dehors.

Pourquoi pas ⅓ à 20 ans (interpolation linéaire sur la durée) : à l'octroi, à profil d'emprunteur égal, le taux des
prêts à 20 ans se place aux deux tiers de l'écart entre PMMS 15 et 30 ans (contrôle `poids_implicite`, recalculé à
chaque exécution de l'étude des taux). Le ⅓ gonflerait l'incitation des prêts à 20 ans de 0,2 à 0,3 point.

Cette règle est la seule utilisée dans le projet : étude des taux et modèles de remboursement anticipé.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import charger_config

Noeuds = tuple[list, list]


def noeuds_interpolation() -> Noeuds:
    c = charger_config("donnees")["pmms_de_meme_duree"]
    return list(map(float, c["noeuds_mois"])), list(map(float, c["poids_30_ans"]))


def poids_30_ans(terme_mois, noeuds: Noeuds | None = None) -> np.ndarray:
    """Poids du PMMS 30 ans dans le taux de référence d'un contrat de `terme_mois` mois."""
    x, w = noeuds or noeuds_interpolation()
    return np.interp(np.asarray(terme_mois, dtype=float), x, w)


def pmms_de_meme_duree(terme_mois, pmms15, pmms30, noeuds: Noeuds | None = None) -> np.ndarray:
    """Taux de marché de même durée que le contrat (vectorisé ; les tableaux doivent être compatibles)."""
    w = poids_30_ans(terme_mois, noeuds)
    p15 = np.asarray(pmms15, dtype=float)
    return p15 + w * (np.asarray(pmms30, dtype=float) - p15)


def poids_implicite(prets: pd.DataFrame, marche: pd.DataFrame, decalage_octroi: int, termes=(180, 240, 360),
                    noeuds: Noeuds | None = None) -> pd.DataFrame:
    """Contrôle : poids du PMMS 30 ans implicite dans la tarification à l'octroi, pour chaque durée de `termes`.

    Régression sur les prêts de ces durées : (taux du contrat − PMMS15 à l'octroi) = niveau propre à la durée
    + pente propre à la durée × écart (PMMS30 − PMMS15) + profil (FICO, LTV, DTI, log du montant, objet) + effets
    année. Le poids implicite de la durée T est (niveau_T − niveau_15) / (niveau_30 − niveau_15), évalué à
    l'écart moyen : 0 pour la plus courte, 1 pour la plus longue. Une version brute (sans profil) est donnée à côté.
    PMMS observés `decalage_octroi` mois avant le 1er paiement.
    """
    import statsmodels.formula.api as smf

    t = pd.PeriodIndex(prets["first_pay"].astype(int).astype(str), freq="M") - decalage_octroi
    mk = marche.reindex(t)
    d = pd.DataFrame({"terme": prets["orig_term"].to_numpy(), "taux": prets["orig_rate"].to_numpy(float),
                      "p15": mk["pmms15"].to_numpy(), "p30": mk["pmms30"].to_numpy(),
                      "fico": prets["fico"].to_numpy(float), "ltv": prets["ltv"].to_numpy(float),
                      "dti": prets["dti"].to_numpy(float), "upb": prets["orig_upb"].to_numpy(float),
                      "objet": prets["purpose"].astype(str).to_numpy(), "an": prets["vintage"].to_numpy()})
    d = d[d["terme"].isin(termes)].dropna()
    d["ecart"] = d["p30"] - d["p15"]
    d["y"] = d["taux"] - d["p15"]
    d["g"] = d["terme"].map({t_: f"t{int(t_):03d}" for t_ in termes})
    e = d["ecart"].mean()
    r = smf.ols("y ~ 0 + C(g) + C(g):ecart + fico + ltv + dti + np.log(upb) + C(objet) + C(an)", data=d).fit()
    niv = {g: r.params[f"C(g)[{g}]"] + r.params[f"C(g)[{g}]:ecart"] * e for g in sorted(d["g"].unique())}
    m15, m30 = (d.loc[d["g"] == min(niv), "y"].mean(), (d.loc[d["g"] == max(niv), "taux"] - d.loc[d["g"] == max(niv), "p30"]).mean())
    lignes = []
    for g in sorted(niv):
        s = d[d["g"] == g]
        lignes.append({"terme_mois": int(g[1:]), "prets": len(s), "ecart_moyen": s["ecart"].mean(),
                       "marge_sur_pmms15": s["y"].mean(), "marge_sur_pmms30": (s["taux"] - s["p30"]).mean(),
                       "poids_implicite_brut": (s["y"].mean() - (m15 + m30) / 2) / s["ecart"].mean(),
                       "poids_implicite_profil_egal": (niv[g] - niv[min(niv)]) / (niv[max(niv)] - niv[min(niv)]),
                       "poids_retenu": float(poids_30_ans(int(g[1:]), noeuds)),
                       "poids_lineaire_duree": float(np.clip((int(g[1:]) - 180) / 180, 0, 1))})
    return pd.DataFrame(lignes)
