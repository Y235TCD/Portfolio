"""Estimation et validation des logits RA et défaut (Phase 4, 29/11/2026).

Étapes :
  1. `preparer_prets` : base de prêts avec spread et PMMS à l'octroi, tirage de `prets` prêts, part de test.
  2. `panel_echantillonne` : panel prêt × mois construit par lots (la base complète dépasse la mémoire), coupé à une
     année de fin ; on garde tous les événements et une fraction des non-événements (constante corrigée ensuite).
  3. `estimer` : logit avec erreurs-types groupées par prêt, et par prêt et par mois (deux dimensions).
  4. `jeffreys` : test de calibration annuel (convention BCE) ; `cohortes` : PP12 et PD12 des prêts vivants au
     1er janvier, observé contre prédit.
Paramètres : config/modeles.yaml (section estimation).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import beta

from ..config import charger_config
from ..data import load_loans
from ..data.panel import loan_month_panel
from ..market.spread import add_origination_spread
from .defaut import PANEL_KEEP_DEFAUT
from .pp12 import cohorte_pp12


def parametres() -> dict:
    return charger_config("modeles")["estimation"]


def preparer_prets(mkt: pd.DataFrame, n: int, part_test: float, graine: int) -> pd.DataFrame:
    """Prêts avec LTV connue, spread et PMMS à l'octroi ; colonne `test` (prêts jamais vus à l'estimation)."""
    df = add_origination_spread(load_loans(), mkt)
    df = df[df["ltv"].notna() & df["mkt_rate_orig"].notna()].reset_index(drop=True)
    p = df.sample(min(n, len(df)), random_state=graine).reset_index(drop=True)
    p["test"] = np.random.default_rng(graine).random(len(p)) < part_test
    return p


def panel_echantillonne(prets: pd.DataFrame, mkt: pd.DataFrame, annee_fin: int, taux: dict, graine: int,
                        taille_lot: int) -> pd.DataFrame:
    """Panel prêt × mois jusqu'à `annee_fin` incluse, sous-échantillonné.

    Colonnes ajoutées : garde_ra (RA, ou non-événement tiré au taux `taux['ra']`), garde_def (défaut, ou tiré au
    taux `taux['defaut']`). Un même tirage uniforme sert aux deux : l'échantillon défaut est inclus dans l'échantillon
    RA pour les non-événements."""
    rng = np.random.default_rng(graine)
    morceaux = []
    for debut in range(0, len(prets), taille_lot):
        p = loan_month_panel(prets.iloc[debut:debut + taille_lot], mkt, n=None, keep=PANEL_KEEP_DEFAUT)
        p = p[p["ltv_courante"].notna() & p["incitation"].notna() & ((p["cal"] - 1) // 12 <= annee_fin)]
        u = rng.random(len(p))
        p = p.assign(garde_ra=(p["ra"].to_numpy() == 1) | (u < taux["ra"]),
                     garde_def=(p["defaut"].to_numpy() == 1) | (u < taux["defaut"]))
        morceaux.append(p[p["garde_ra"] | p["garde_def"]])
    return pd.concat(morceaux, ignore_index=True)


def estimer(X: pd.DataFrame, y, taux: float, groupes_pret, groupes_mois):
    """Logit ; constante corrigée du sous-échantillonnage. Retourne (coefficients corrigés, tableau d'inférence).

    Les colonnes sans variation dans l'échantillon (par exemple l'indicatrice COVID avant 2020) sont retirées.
    Erreurs-types : groupées par prêt, et groupées par prêt et par mois (Cameron, Gelbach et Miller, 2011)."""
    garde = X.columns[X.std(ddof=0).to_numpy() > 0]
    Xc = sm.add_constant(X[garde], has_constant="add")
    y = np.asarray(y, dtype=float)
    r1 = sm.Logit(y, Xc).fit(disp=0, maxiter=300, cov_type="cluster", cov_kwds={"groups": np.asarray(groupes_pret)})
    r2 = sm.Logit(y, Xc).fit(disp=0, maxiter=300, cov_type="cluster",
                             cov_kwds={"groups": np.column_stack([pd.factorize(groupes_pret)[0],
                                                                  pd.factorize(groupes_mois)[0]])})
    coefs = r2.params.copy()
    coefs["const"] += np.log(taux)
    tab = pd.DataFrame({"coef": coefs, "et_pret": r1.bse, "et_pret_mois": r2.bse})
    tab["ratio"] = tab["et_pret_mois"] / tab["et_pret"]
    tab["z"] = r2.params / r2.bse
    tab["p_valeur"] = r2.pvalues
    return coefs, tab


def jeffreys(n: int, d: int, p: float) -> dict:
    """Test de Jeffreys (convention BCE) : probabilité a posteriori Beta(d + ½, n − d + ½) que le vrai taux soit
    inférieur à la prédiction p. Petit : le modèle sous-estime ; proche de 1 : il surestime."""
    c = float(beta.cdf(p, d + 0.5, n - d + 0.5))
    ecart = 100 * (p - d / n)
    p_min = min(c, 1 - c)
    feu = "rouge" if (p_min < 0.01 and abs(ecart) > 1) else ("orange" if (p_min < 0.05 or abs(ecart) > 1) else "vert")
    sens = ("surestime" if (1 - c < 0.05 and ecart > 0) else "sous-estime" if (c < 0.05 and ecart < 0) else "—")
    return {"prets": n, "observe_pct": 100 * d / n, "predit_pct": 100 * p, "ecart_pts": ecart,
            "p_sous_estimation": c, "p_sur_estimation": 1 - c, "feu": feu, "sens": sens}


def cohortes(prets: pd.DataFrame, mkt: pd.DataFrame, annees, coefs_ra: pd.Series, coefs_def: pd.Series,
             modele: str) -> pd.DataFrame:
    """PP12 et PD12 prédites (taux et macro réalisés) et issues observées, cohorte par cohorte."""
    sorties = [cohorte_pp12(prets, mkt, a, coefs_ra, coefs_def) for a in annees]
    return pd.concat(sorties, ignore_index=True).assign(modele=modele)


def _panel_cohorte(prets: pd.DataFrame, mkt: pd.DataFrame, annee: int):
    """Prêts vivants au 1er janvier de `annee`, prolongés fictivement 12 mois (comme cohorte_pp12)."""
    from ..data.loans import yyyymm_to_index
    jan = annee * 12 + 1
    debut = yyyymm_to_index(prets["first_pay"])
    fin = yyyymm_to_index(prets["event_month"].fillna(999912).astype(int))
    vivant = (debut <= jan) & (fin >= jan)
    c = prets.loc[vivant].copy()
    fin_c = fin[vivant]
    base = pd.DataFrame({"loan_id": c["loan_id"].to_numpy(),
                         "obs_ra": (c["event"].eq(1) & (fin_c <= jan + 11)).astype(int).to_numpy(),
                         "obs_def": (c["event"].eq(2) & (fin_c <= jan + 11)).astype(int).to_numpy(),
                         "fico": c["fico"].to_numpy()})
    c["event"] = 0
    c["duration"] = (jan + 11 - debut[vivant] + 1).astype(float)
    pn = loan_month_panel(c, mkt, n=None, keep=PANEL_KEEP_DEFAUT)
    pn = pn[pn["cal"] >= jan].reset_index(drop=True)
    pn["k"] = pn["cal"] - jan + 1
    pn = pn.sort_values(["loan_id", "k"]).reset_index(drop=True)
    complet = pn.groupby("loan_id")["ltv_courante"].transform(lambda s: s.notna().all())
    return base, pn[complet].reset_index(drop=True)


def cohortes_multi(prets: pd.DataFrame, mkt: pd.DataFrame, annees, modeles: dict) -> pd.DataFrame:
    """Comme `cohortes`, pour plusieurs modèles {nom: (coefs_ra, coefs_def)} évalués sur le même panel de cohorte.
    Sortie : une ligne par prêt, cohorte et modèle (pp12, pd12, incitation de janvier, observé)."""
    from .defaut import design_def_pour
    from .pp12 import hasard, incidence_cumulee
    from .ra import design_ra_pour
    sorties = []
    for a in annees:
        base, pn = _panel_cohorte(prets, mkt, a)
        g = pn["loan_id"].to_numpy()
        inc0 = pn.loc[pn["k"].eq(1)].set_index("loan_id")["incitation"].rename("incitation_janvier")
        for nom, (cra, cdf) in modeles.items():
            h_ra = hasard(cra, design_ra_pour(cra, pn))
            h_d = hasard(cdf, design_def_pour(cdf, pn))
            o = base.join(incidence_cumulee(h_ra, h_d, g).rename("pp12"), on="loan_id", how="inner")
            o = o.join(incidence_cumulee(h_d, h_ra, g).rename("pd12"), on="loan_id").join(inc0, on="loan_id")
            sorties.append(o.assign(annee=a, modele=nom))
    return pd.concat(sorties, ignore_index=True)
