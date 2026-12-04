"""Moteur de projection IFRS 9 : ECL avec remboursement anticipé (risques concurrents).

Pour chaque prêt actif à la date d'arrêté et chaque mois futur k = 1..durée restante :

    h_RA(k)   hasard de RA         (modèle logit RA,     outputs/modeles/logit_ra_coefficients.csv)
    h_D(k)    hasard de défaut     (modèle logit défaut, outputs/modeles/logit_defaut_coefficients.csv)
              × facteur point-in-time α(k) (cours IFRS 9 : stress sur 36 mois, retour linéaire jusqu'à 72)
    S(k)      survie = Π (1 - h_RA - h_D)        (le prêt n'est ni remboursé ni en défaut)
    PD_m(k)   PD marginale = S(k-1) · h_D(k)     (risques concurrents : un prêt remboursé ne fait plus défaut)
    EAD(k)    solde amorti au début du mois k, ancré à l'encours observé à l'arrêté
    LGD(k)    max(LGD_min, 1 - (1 - décote) / LTV_courante(k)), nette de l'assurance hypothécaire (MI) tant
              que la LTV amortie dépasse 78 % (hypothèse experte, pas de données de recouvrement)
    DF(k)     (1 + TIE/12)^-k                    (actualisation au taux d'intérêt effectif)

    ECL_12m      = Σ_{k<=12} PD_m(k) · LGD(k) · EAD(k) · DF(k)
    ECL_lifetime = Σ_{k<=T}  PD_m(k) · LGD(k) · EAD(k) · DF(k)

« Sans RA » : même calcul avec h_RA = 0, c'est-à-dire l'écoulement contractuel du cours IFRS 9
(« l'EAD future se projette via le tableau d'amortissement théorique »).
"""
# Modifications 29/11/2026 : raccord minimal à la spécification V8 de la PD (pmms_octroi, chômage) en attendant la
#   réécriture de la Phase 6.
# Refonte 28/11/2026 : extrait de l'ancien paquet (ifrs9.py) sans changement du code des fonctions.
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.special import expit

from ..config import END_OBS
from ..data.panel import HPI_LAG, INCENTIVE_LAG, balance_fraction, loan_month_panel
from ..market.series import yyyymm_to_period
from ..models.defaut import PANEL_KEEP_DEFAUT, design_def
from ..models.ra import design_ra, design_ra_pour
from ..models.splines import AGE_MAX_DEF, AGE_MAX_RA
from ..scenarios.chocs import Scenario
from .lgd import LGD_DECOTE, LGD_MIN, LGD_MIN_MI, lgd_nette_mi


def etat_actifs(df: pd.DataFrame, mkt: pd.DataFrame, n: int = 200_000, random_state: int = 1) -> pd.DataFrame:
    """État des seuls prêts encore actifs en fin de mois, dans l'échantillon d'estimation."""
    date = yyyymm_to_period([END_OBS])[0]
    sample = df.sample(n, random_state=random_state) if n < len(df) else df
    actifs = sample.loc[sample["event"].eq(0) & sample["ltv"].notna()]
    panel = loan_month_panel(actifs, mkt, n=None, keep=PANEL_KEEP_DEFAUT)
    dernier = panel.loc[panel["mois"].eq(date) & panel["ltv_courante"].notna()]
    etat = dernier.merge(actifs[["loan_id", "dlq_final", "first_pay", "upb_final"]],
                         on="loan_id", how="left", validate="one_to_one")
    # À la clôture, une publication supplémentaire est disponible pour le premier mois projeté.
    prix = mkt["prix_immo"].ffill()
    etat["ltv_courante"] *= prix.loc[date - HPI_LAG] / prix.loc[date - HPI_LAG + 1]
    theorique = etat["orig_upb"] * balance_fraction(etat["orig_rate"] / 1200, etat["orig_term"], etat["age"])
    etat["encours"] = etat.pop("upb_final").where(lambda upb: upb > 0, theorique)
    return etat

def taux_constants_decales(mkt: pd.DataFrame, date: pd.Period, lag: int = INCENTIVE_LAG) -> dict:
    """Premiers mois déjà observés, puis derniers taux disponibles maintenus constants."""
    cols = ["mort30", "mort15"]
    connus = mkt.loc[date - lag + 1:date, cols]
    return {col: np.r_[connus[col].to_numpy(), mkt.loc[date, col]] for col in cols}

def _hasard(coefs: pd.Series, X: pd.DataFrame) -> np.ndarray:
    b = coefs.drop("const")
    z = coefs["const"] + X[b.index].to_numpy() @ b.to_numpy()
    return expit(z)

def _alpha(k: np.ndarray, alpha: float) -> np.ndarray:
    """Facteur point-in-time du cours IFRS 9 : α sur 1-36 mois, retour linéaire vers 1 entre 37 et 72."""
    w = np.clip((72 - k) / 36, 0, 1)
    return 1 + (alpha - 1) * w

def projeter(etat: pd.DataFrame, sc: Scenario, coefs_ra: pd.Series, coefs_def: pd.Series,
             mkt_rate0: dict, horizon_max: int | np.ndarray = 360, chunk: int = 4000, profil: bool = True,
             lgd_decote: float = LGD_DECOTE, lgd_min: float = LGD_MIN,
             chemin_taux: dict | None = None, mois_taux_connus: int = 0,
             age_max_ra: float = AGE_MAX_RA, age_max_def: float = AGE_MAX_DEF,
             assurance_mi: bool = True, lgd_min_mi: float = LGD_MIN_MI):
    """Projette chaque prêt de `etat` (une ligne par prêt actif, état à la date d'arrêté).

    `etat` doit contenir les colonnes du panel (ecl_prepay.data.panel) au dernier mois observé.
    `encours`, s'il est fourni, ancre l'amortissement au solde de clôture observé.
    `mkt_rate0` = {"mort30": taux, "mort15": taux} à la date d'arrêté (déjà décalé de INCENTIVE_LAG).
    `chemin_taux` (facultatif) = {"mort30": array, "mort15": array} : taux de marché (déjà décalés) pour
    les mois k = 1, 2, ... ; remplace alors `mkt_rate0`. Le choc s'applique après `mois_taux_connus`.
    `age_max_ra`, `age_max_def` : ancienneté au-delà de laquelle les hasards sont gelés (sensibilité des queues).
    `horizon_max` : entier, ou tableau aligné sur `etat` (un horizon par prêt, strictement positif).

    Sorties par prêt : ecl_life, ecl_12m, pd_life, pd_12m, ra_life, vie_attendue (mois),
    ead_actualisee (Σ S(k-1)·EAD(k)·DF(k) : encours-mois attendus actualisés, base de la valeur client),
    ra_actualise (Σ S(k-1)·h_RA(k)·EAD(k)·DF(k) : capital remboursé par anticipation, actualisé),
    et les mêmes colonnes suffixées « _sans_ra » ; encours, vie_contractuelle, lgd_moyenne.

    Retourne (resultats_par_pret, profil_mensuel_agrégé). Le profil contient, par mois k, l'encours vivant attendu,
    les pertes, les probabilités marginales et les flux de trésorerie attendus (« flux », « flux_sans_ra »).
    """
    res, profils = [], []
    for s in range(0, len(etat), chunk):
        e = etat.iloc[s:s + chunk].reset_index(drop=True)
        h_max = horizon_max if np.isscalar(horizon_max) else np.asarray(horizon_max)[s:s + chunk]
        T = np.minimum(e["orig_term"].to_numpy() - e["age"].to_numpy(), h_max).astype(int)
        if (T <= 0).any():
            raise ValueError("La projection requiert des prêts actifs avant leur maturité et un horizon positif.")
        starts = np.cumsum(T) - T
        rows = np.repeat(np.arange(len(e)), T)
        begin = np.repeat(starts, T)
        idx = np.arange(len(rows))
        k = idx - begin + 1
        L = e.iloc[rows].reset_index(drop=True)

        # --- marché : taux constant + choc du scénario, ou trajectoire mois par mois (chemin_taux)
        if chemin_taux is None:
            m30, m15 = mkt_rate0["mort30"], mkt_rate0["mort15"]
        else:
            kk = np.minimum(k, len(chemin_taux["mort30"])) - 1          # au-delà de la trajectoire : dernier niveau
            m30, m15 = np.asarray(chemin_taux["mort30"])[kk], np.asarray(chemin_taux["mort15"])[kk]
        taux_mkt = np.where(L["orig_term"].to_numpy() <= 180, m15, m30)
        taux_mkt = taux_mkt + sc.choc_taux * (k > mois_taux_connus)
        inc = L["orig_rate"].to_numpy() - taux_mkt
        # burnout : mois passés dans la monnaie (> 0,5 pt) depuis la date d'arrêté, cumulés par prêt
        itm = (inc > 0.5).astype(float)
        cs_itm = np.r_[0.0, np.cumsum(itm)]
        burnout_proj = cs_itm[idx] - cs_itm[begin]
        burnout_arrete = L["burnout"].to_numpy() + (L["incitation"].to_numpy() > 0.5)
        # --- prix immobiliers : tendance + choc étalé sur 24 mois
        prix = (1 + sc.prix_immo_annuel) ** (k / 12) * (1 + sc.prix_immo_choc * np.minimum(k, 24) / 24)
        # --- amortissement théorique
        r = L["orig_rate"].to_numpy() / 1200
        N = L["orig_term"].to_numpy()
        age = L["age"].to_numpy() + k
        bal0 = balance_fraction(r, N, L["age"].to_numpy())
        bal_debut = balance_fraction(r, N, age - 1)
        bal_fin = balance_fraction(r, N, age)
        upb_orig = L["orig_upb"].to_numpy()
        upb0 = L["encours"].to_numpy() if "encours" in L else upb_orig * bal0
        ead = upb0 * (bal_debut / bal0)
        ead_fin = upb0 * (bal_fin / bal0)
        # Le panel mesure sa LTV en début du dernier mois. Les logits gardent cette définition du solde.
        bal_avant_arrete = balance_fraction(r, N, L["age"].to_numpy() - 1)
        ltv_modele = L["ltv_courante"].to_numpy() * (bal_debut / bal_avant_arrete) / prix

        P = pd.DataFrame({
            "age": age,
            "incitation": inc,
            "burnout": burnout_arrete + burnout_proj,
            "ltv_courante": ltv_modele,
            "mois_annee": (L["mois_annee"].to_numpy() + k - 1) % 12 + 1,
        })
        for c in ["fico", "dti", "dti_missing", "orig_upb", "orig_term", "orig_rate", "purpose", "occupancy",
                  "channel", "n_borrowers", "first_time_buyer", "spread_orig", "mkt_rate_orig", "chomage"]:
            if c in L:
                P[c] = L[c].to_numpy()

        h_ra = _hasard(coefs_ra, design_ra_pour(coefs_ra, P, age_max=age_max_ra))
        h_d = _hasard(coefs_def, design_def(P, spread="spread_octroi" in coefs_def.index, pmms_octroi="pmms_octroi" in coefs_def.index,
                                            macro="chomage" in coefs_def.index, covid=False, age_max=age_max_def)) * _alpha(k, sc.alpha_pd)
        h_d = np.clip(h_d, 0.0, 1.0)

        ltv_garantie = ltv_modele * (upb0 / (upb_orig * bal0)) / 100
        lgd = np.maximum(lgd_min, 1 - (1 - lgd_decote) / np.maximum(ltv_garantie, 1e-6))
        if assurance_mi and "mi_pct" in L:
            lgd = lgd_nette_mi(lgd, L["mi_pct"].to_numpy(dtype=float), L["ltv"].to_numpy(dtype=float) * bal_debut,
                               lgd_min_mi)
        df_ = (1 + r) ** (-k)

        out = {}
        for avec_ra, suffixe in [(True, ""), (False, "_sans_ra")]:
            hr = h_ra if avec_ra else np.zeros_like(h_d)
            # Deux logits séparés peuvent dépasser 100 % sous un stress extrême.
            total = hr + h_d
            norm = np.maximum(total, 1.0)
            hr, hd = hr / norm, h_d / norm
            surv = 1.0 - np.minimum(total, 1.0)
            # Produit des survies précédentes à l'intérieur de chaque prêt, zéros compris.
            logs = np.r_[0.0, np.cumsum(np.log(np.where(surv > 0, surv, 1.0)))]
            zeros = np.r_[0, np.cumsum(surv == 0)]
            S_prev = np.exp(logs[idx] - logs[begin])
            S_prev[zeros[idx] > zeros[begin]] = 0.0
            pd_m = S_prev * hd
            ra_m = S_prev * hr
            perte = pd_m * lgd * ead * df_
            # flux de trésorerie attendus du mois k (ALM) : échéance contractuelle si le prêt continue,
            # capital restant + intérêts s'il est remboursé par anticipation, récupération (1 - LGD) s'il fait défaut
            flux = S_prev * (surv * (ead * r + ead - ead_fin) + hr * ead * (1 + r) + hd * (1 - lgd) * ead)
            g = pd.DataFrame({"i": rows, "k": k, "perte": perte, "pd_m": pd_m, "ra_m": ra_m, "S_prev": S_prev,
                              "ead_vivant": S_prev * ead, "ead_act": S_prev * ead * df_, "ra_act": ra_m * ead * df_,
                              "flux": flux})
            agg = g.groupby("i").agg(ecl_life=("perte", "sum"), pd_life=("pd_m", "sum"), ra_life=("ra_m", "sum"),
                                     vie_attendue=("S_prev", "sum"), ead_actualisee=("ead_act", "sum"),
                                     ra_actualise=("ra_act", "sum"))
            m12 = g[g["k"] <= 12].groupby("i").agg(ecl_12m=("perte", "sum"), pd_12m=("pd_m", "sum"))
            for c in agg:
                out[c + suffixe] = agg[c].to_numpy()
            for c in m12:
                out[c + suffixe] = m12[c].reindex(range(len(e))).fillna(0).to_numpy()
            if profil and avec_ra:
                profils.append(g.groupby("k")[["ead_vivant", "perte", "pd_m", "ra_m", "flux"]].sum())
            if profil and not avec_ra:
                profils.append(g.groupby("k")[["ead_vivant", "flux"]].sum().rename(
                    columns={"ead_vivant": "ead_vivant_sans_ra", "flux": "flux_sans_ra"}))
        out["loan_id"] = e["loan_id"].to_numpy()
        out["encours"] = upb0[starts]
        out["vie_contractuelle"] = T
        out["lgd_moyenne"] = pd.Series(lgd).groupby(rows).mean().to_numpy()
        res.append(pd.DataFrame(out))
    resultats = pd.DataFrame(pd.concat(res, ignore_index=True))
    prof = pd.concat(profils).groupby(level=0).sum() if profil else None
    return resultats, prof
