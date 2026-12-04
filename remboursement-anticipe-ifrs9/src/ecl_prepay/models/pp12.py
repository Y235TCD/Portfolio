# Refonte 28/11/2026 : extrait de l'ancien paquet (horizon.py) sans changement du code des fonctions.
# Modifications 29/11/2026 : PD à 12 mois (pd12 = Σ S(k−1)·h_D(k)) ajoutée à la sortie de cohorte_pp12 ; modèle de
#   défaut appliqué avec design_def_pour (même spécification que ses coefficients) ; hasards optionnels en sortie.
"""Probabilité de remboursement anticipé à 1 an : la métrique centrale du projet.

Le modèle principal estime un hasard MENSUEL h_RA(t). On cherche la probabilité qu'un prêt
vivant à une date donnée soit remboursé par anticipation dans les 12 mois. Avec le défaut comme
risque concurrent (un prêt en défaut ne peut plus être remboursé) :

    PP12 = Σ_{k=1..12} S(k-1) · h_RA(k),      S(k) = Π_{j<=k} (1 - h_RA(j) - h_D(j))

C'est l'incidence cumulée du RA sur 12 mois, au même sens que l'Aalen-Johansen du notebook 03.

Deux jeux d'information pour les covariables des 12 mois futurs :
  « taux réalisés »  : taux de marché et prix immobiliers effectivement observés (backtest
                       conditionnel au scénario, la convention IFRS 9) ;
  « taux figés »     : seule l'information disponible au 1er janvier (dernier taux connu maintenu,
                       prix figés) : une vraie prévision ex ante.

Usage :
    from ecl_prepay.models import cohorte_pp12
    res = cohorte_pp12(prets, mkt, 2024, coefs_ra, coefs_def)
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.special import expit

from ..data.loans import yyyymm_to_index
from ..data.panel import INCENTIVE_LAG, loan_month_panel
from .defaut import PANEL_KEEP_DEFAUT, design_def_pour
from .ra import design_ra_pour


def hasard(coefs: pd.Series, X: pd.DataFrame) -> np.ndarray:
    """Hasard logit à partir d'un vecteur de coefficients (constante déjà corrigée)."""
    b = coefs.drop("const")
    return expit(coefs["const"] + X[b.index].to_numpy() @ b.to_numpy())


def incidence_cumulee(h_ra: np.ndarray, h_d: np.ndarray, groupes: np.ndarray) -> pd.Series:
    """Σ_k S(k-1)·h_RA(k) par prêt. Les lignes doivent être triées par prêt puis par mois."""
    s = pd.Series(1.0 - h_ra - h_d)
    surv = s.groupby(groupes, sort=False).cumprod()
    surv_avant = surv.groupby(groupes, sort=False).shift(1).fillna(1.0)
    return (surv_avant * h_ra).groupby(groupes, sort=False).sum()


def cohorte_pp12(prets: pd.DataFrame, mkt: pd.DataFrame, annee: int, coefs_ra: pd.Series,
                 coefs_def: pd.Series, figer: bool = False) -> pd.DataFrame:
    """PP12 prédite et RA observé à 12 mois pour les prêts vivants au 1er janvier de `annee`.

    `prets` : base prêt (load_loans + add_origination_spread). Les variables d'événement ne
    servent QU'À construire la cible observée ; la prédiction n'utilise que l'information
    d'octroi et le marché.
    Retour : loan_id, obs_ra, obs_def (issues dans les 12 mois), pp12, pd12, incitation_janvier, fico.
    """
    jan = annee * 12 + 1
    debut = yyyymm_to_index(prets["first_pay"])
    fin = yyyymm_to_index(prets["event_month"].fillna(999912).astype(int))
    vivant = (debut <= jan) & (fin >= jan)
    c = prets.loc[vivant].copy()
    fin_c = fin[vivant]
    obs_ra = (c["event"].eq(1) & (fin_c <= jan + 11)).astype(int).to_numpy()
    obs_def = (c["event"].eq(2) & (fin_c <= jan + 11)).astype(int).to_numpy()

    # Chaque prêt est prolongé fictivement jusqu'en décembre : on projette ses 12 mois de risque
    # sans savoir s'il est sorti (sinon la prédiction lirait la fin de l'histoire).
    c["event"] = 0
    c["duration"] = (jan + 11 - debut[vivant] + 1).astype(float)
    pn = loan_month_panel(c, mkt, n=None, keep=PANEL_KEEP_DEFAUT)
    pn = pn[pn["cal"] >= jan].reset_index(drop=True)
    pn["k"] = pn["cal"] - jan + 1

    if figer:
        connus = pn.loc[pn["k"].eq(INCENTIVE_LAG), ["loan_id", "mkt_rate", "ltv_courante", "solde_theorique"]]
        pn = pn.merge(connus.rename(columns={"mkt_rate": "m0", "ltv_courante": "l0", "solde_theorique": "s0"}),
                      on="loan_id", how="left")
        futur = pn["k"] > INCENTIVE_LAG
        pn.loc[futur, "mkt_rate"] = pn.loc[futur, "m0"]
        pn["incitation"] = pn["orig_rate"] - pn["mkt_rate"]
        pn.loc[futur, "ltv_courante"] = pn.loc[futur, "l0"] * pn.loc[futur, "solde_theorique"] / pn.loc[futur, "s0"]
        pn = pn.sort_values(["loan_id", "k"]).reset_index(drop=True)
        itm = (pn["incitation"] > 0.5).astype(int)
        pn["burnout"] = pn.groupby("loan_id")["burnout"].transform("first") + itm.groupby(pn["loan_id"]).cumsum() - itm

    pn = pn.sort_values(["loan_id", "k"]).reset_index(drop=True)
    complet = pn.groupby("loan_id")["ltv_courante"].transform(lambda s: s.notna().all())
    pn = pn[complet].reset_index(drop=True)
    h_ra = hasard(coefs_ra, design_ra_pour(coefs_ra, pn))
    h_d = hasard(coefs_def, design_def_pour(coefs_def, pn))
    pp12 = incidence_cumulee(h_ra, h_d, pn["loan_id"].to_numpy()).rename("pp12")
    pd12 = incidence_cumulee(h_d, h_ra, pn["loan_id"].to_numpy()).rename("pd12")
    inc0 = pn.loc[pn["k"].eq(1)].set_index("loan_id")["incitation"].rename("incitation_janvier")

    out = pd.DataFrame({"loan_id": c["loan_id"].to_numpy(), "obs_ra": obs_ra, "obs_def": obs_def,
                        "fico": c["fico"].to_numpy()})
    out = out.join(pp12, on="loan_id", how="inner").join(pd12, on="loan_id").join(inc0, on="loan_id")
    out["annee"] = annee
    out["variante"] = "taux figés (ex ante)" if figer else "taux réalisés"
    return out
