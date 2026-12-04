"""Modèle principal de RA : logit en temps discret sur le panel prêt × mois.

    h_i(t) = P(RA au mois t | prêt encore présent) = Λ(β' x_i(t))

(cours d'ALM, chap. 2 : « logit discret » ; cours de modèles de durée : hasard en temps discret).

Les effets non linéaires (ancienneté, incitation) sont modélisés par des SPLINES LINÉAIRES
(fonctions « charnières » max(0, x - k)) : simples à interpréter (changement de pente
à chaque nœud) et sans problème d'extrapolation hors période.

Usage :
    from ecl_prepay.models import design_ra, fit_logit, predict_logit
    X = design_ra(panel)
    res = fit_logit(X, y, sample_rate=0.1)
    h = predict_logit(res, X)
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (models.py) sans changement du code des fonctions.
# Modifications 29/11/2026 :
#   - verrouillage (verrouillage=True, défaut lu dans config/modeles.yaml) : l'incitation négative n'est plus
#     planchée ; elle agit par verrou = max(0, −incitation) (jusqu'à −plafond_verrou) et par verrou × log du capital
#     restant (perdre un taux bas coûte plus sur un gros solde). verrouillage=False : spécification à plancher d'origine ;
#   - les interactions incitation × profil restent dans le modèle unique ;
#   - nœuds du verrou (saturation) utilisés seulement si l'échantillon d'estimation couvre la zone ; interaction
#     verrou × solde optionnelle (rejetée le 29/11, config/modeles.yaml) ;
#   - design_ra_pour reconnaît la spécification à partir des noms des coefficients.
from __future__ import annotations

import numpy as np
import pandas as pd

from .splines import (AGE_KNOTS, AGE_MAX_RA, INC_CAP, INC_FLOOR, INC_KNOTS, PLAFOND_VERROU, VERROU_X_SOLDE,
                      VERROUILLAGE, hinge, inc_knots, log_solde_restant, plancher_depuis_coefs)


def risk_classes(p: pd.DataFrame) -> pd.DataFrame:
    """Classes de capacité à refinancer (issues de l'analyse bivariée, notebook 04)."""
    fico = pd.cut(p["fico"], [0, 619, 679, 719, 900], labels=["fico<620", "fico620-679", "fico680-719", "fico720+"])
    ltvc = pd.cut(p["ltv_courante"], [-1, 60, 80, 90, 100, 1e4], labels=["ltvc<=60", "ltvc60-80", "ltvc80-90",
                                                                            "ltvc90-100", "ltvc>100"])
    fico = fico.cat.add_categories([]).fillna("fico720+")     # FICO manquant -> classe de référence
    ltvc = ltvc.fillna("ltvc60-80")
    return pd.DataFrame({"fico_cl": fico, "ltvc_cl": ltvc}, index=p.index)   # catégories fixes (toutes les colonnes)

def _incitation_verrouillage(inc_brute: np.ndarray, log_solde: np.ndarray, interaction_solde: bool = False,
                             noeuds_verrou: tuple = ()) -> tuple[np.ndarray, pd.DataFrame]:
    """Spline de l'incitation avec verrouillage : partie positive en charnières (nœuds > 0 de la config),
    partie négative par une pente propre (verrou) modulée par le capital restant."""
    inc = np.clip(inc_brute, -PLAFOND_VERROU, INC_CAP)
    pos = np.maximum(inc, 0.0)
    cols = {"inc+": pos}
    for k in (k for k in INC_KNOTS if k > 0):
        cols[f"inc_>{k:g}"] = np.maximum(0.0, inc - k)
    verrou = np.maximum(-inc, 0.0)
    cols["verrou"] = verrou
    for k in noeuds_verrou:                      # changement de pente au-delà de k points (saturation)
        cols[f"verrou_>{k:g}"] = np.maximum(0.0, verrou - k)
    if interaction_solde:
        cols["verrou_x_log_solde"] = verrou * log_solde
    return inc, pd.DataFrame(cols)


def design_ra(p: pd.DataFrame, interactions: bool = True, saison: bool = True,
              inc_floor: float = INC_FLOOR, age_max: float = AGE_MAX_RA,
              verrouillage: bool = VERROUILLAGE, verrou_x_solde: bool = VERROU_X_SOLDE,
              noeuds_verrou: tuple = ()) -> pd.DataFrame:
    """Matrice de variables explicatives du modèle de RA (sans constante).

    verrouillage=True : incitation négative modélisée (verrou), sans plancher ; False : plancher `inc_floor`."""
    age = np.minimum(p["age"].to_numpy(dtype=float), age_max)
    log_solde = log_solde_restant(p)
    if verrouillage:
        inc, spline_inc = _incitation_verrouillage(p["incitation"].to_numpy(dtype=float), log_solde, verrou_x_solde,
                                                   noeuds_verrou)
    else:
        inc = np.clip(p["incitation"].to_numpy(dtype=float), inc_floor, INC_CAP)
        spline_inc = hinge(inc, inc_knots(inc_floor), "inc")
    parts = [hinge(age, AGE_KNOTS, "age"), spline_inc]

    cl = risk_classes(p)
    dummies = pd.get_dummies(cl, drop_first=False, dtype=float)
    dummies = dummies.drop(columns=["fico_cl_fico720+", "ltvc_cl_ltvc60-80"])     # références
    other = pd.DataFrame({
        "harp": p["dti_missing"].to_numpy(dtype=float),
        "log_montant": np.log(p["orig_upb"].to_numpy(dtype=float) / 200_000),
        "duree_15ans": (p["orig_term"].to_numpy() <= 180).astype(float),
        "refi_cashout": (p["purpose"].to_numpy() == "C").astype(float),
        "refi_sans_cashout": (p["purpose"].to_numpy() == "N").astype(float),
        "investissement": (p["occupancy"].to_numpy() == "I").astype(float),
        "residence_secondaire": (p["occupancy"].to_numpy() == "S").astype(float),
        "courtier_correspondant": (p["channel"].to_numpy() != "R").astype(float),
        "log_burnout": np.log1p(p["burnout"].to_numpy(dtype=float)),
        # un petit solde se rembourse facilement : le RA monte quand le capital restant baisse
        "log_solde_restant": log_solde,
    })
    parts += [dummies.reset_index(drop=True), other]

    if interactions:
        inc_pos = np.maximum(inc, 0)
        parts.append(pd.DataFrame({
            "inc+_x_fico<680": inc_pos * cl["fico_cl"].isin(["fico<620", "fico620-679"]).to_numpy(),
            "inc+_x_ltvc>90": inc_pos * cl["ltvc_cl"].isin(["ltvc90-100", "ltvc>100"]).to_numpy(),
            "inc+_x_15ans": inc_pos * other["duree_15ans"].to_numpy(),
            "inc+_x_log_montant": inc_pos * other["log_montant"].to_numpy(),
            "inc+_x_log_burnout": inc_pos * other["log_burnout"].to_numpy(),
            # refinancer un petit solde rapporte peu : l'incitation joue moins quand le solde est faible
            "inc+_x_log_solde": inc_pos * other["log_solde_restant"].to_numpy(),
        }))
    if saison:
        m = p["mois_annee"].to_numpy()
        parts.append(pd.DataFrame({f"mois_{k:02d}": (m == k).astype(float) for k in range(2, 13)}))

    X = pd.concat([x.reset_index(drop=True) for x in parts], axis=1)
    X.index = p.index
    return X

def design_ra_pour(coefs, p: pd.DataFrame, **kw) -> pd.DataFrame:
    """Matrice du modèle de RA cohérente avec des coefficients donnés (même spécification : verrouillage, ou même
    plancher donc mêmes nœuds)."""
    if "verrou" in coefs.index:
        noeuds = tuple(float(c.split(">")[1]) for c in coefs.index if c.startswith("verrou_>"))
        return design_ra(p, verrouillage=True, verrou_x_solde="verrou_x_log_solde" in coefs.index,
                         noeuds_verrou=noeuds, **kw)
    return design_ra(p, inc_floor=plancher_depuis_coefs(coefs), verrouillage=False, **kw)
