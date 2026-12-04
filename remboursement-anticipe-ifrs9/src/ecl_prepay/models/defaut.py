"""Modèle de défaut (cause-specific) : logit en temps discret, le RA étant un risque concurrent.
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (models.py) sans changement du code des fonctions ; nœuds et fenêtre COVID lus dans config/.
# Modifications 29/11/2026 (V8, choix figés) :
#   - taux : PMMS de même durée à l'octroi (pmms_octroi) + spread à l'octroi (taux du contrat − ce PMMS) ; le taux du
#     contrat seul et l'incitation (taux courant) sont retirés ;
#   - macro : chômage (t−2) seulement ; les prix n'entrent que par la LTV courante (prix_immo_yoy retiré) ;
#   - bornes du spread et valeurs de remplissage lues dans config/modeles.yaml ;
#   - design_def_pour : même spécification que des coefficients donnés.
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import charger_config
from .splines import AGE_MAX_DEF, hinge

_DEF = charger_config("modeles")["defaut"]
_COVID = charger_config("donnees")["covid"]


# =====================================================================================
# Modèle de DÉFAUT (cause-specific) : logit en temps discret sur le même panel.
# Le RA est un risque concurrent : un prêt remboursé sort du panel.
# =====================================================================================

DEF_AGE_KNOTS = tuple(_DEF["noeuds_age"])

COVID_DEBUT, COVID_FIN = _COVID["debut"], _COVID["fin"]     # fenêtre des « défauts » liés aux reports d'échéances (CARES Act)

PANEL_KEEP_DEFAUT = ("vintage", "orig_term", "orig_rate", "orig_upb", "fico", "ltv", "dti", "dti_missing",
                     "purpose", "occupancy", "channel", "n_borrowers", "first_time_buyer", "mi_pct", "spread_orig",
                     "mkt_rate_orig")
SPREAD_MIN, SPREAD_MAX = (float(x) for x in _DEF["bornes_spread"])
_REMPLISSAGE = _DEF["remplissage"]

def covid_flag(p: pd.DataFrame) -> np.ndarray:
    m = p["mois"]
    return ((m >= pd.Period(COVID_DEBUT, "M")) & (m <= pd.Period(COVID_FIN, "M"))).to_numpy().astype(float)

def design_def(p: pd.DataFrame, spread: bool = True, pmms_octroi: bool = True, macro: bool = True,
               covid: bool = True, age_max: float = AGE_MAX_DEF) -> pd.DataFrame:
    """Variables du modèle de défaut (sans constante). Spécification V8 : aucun taux courant."""
    age = np.minimum(p["age"].to_numpy(dtype=float), age_max)
    parts = [hinge(age, DEF_AGE_KNOTS, "age")]

    fico = pd.Categorical(pd.cut(p["fico"].fillna(_REMPLISSAGE["fico"]), [0, 619, 679, 719, 759, 900],
                                 labels=["fico<620", "fico620-679", "fico680-719", "fico720-759", "fico760+"]))
    ltvc = pd.Categorical(pd.cut(p["ltv_courante"].fillna(_REMPLISSAGE["ltv_courante"]), [-1, 60, 80, 90, 100, 1e4],
                                 labels=["ltvc<=60", "ltvc60-80", "ltvc80-90", "ltvc90-100", "ltvc>100"]))
    dti = pd.Categorical(pd.cut(p["dti"], [0, 30, 36, 43, 50, 100],
                                labels=["dti<=30", "dti30-36", "dti36-43", "dti43-50", "dti>50"]))
    cl = pd.DataFrame({"fico": fico, "ltvc": ltvc, "dti": dti})
    d = pd.get_dummies(cl, dtype=float).drop(columns=["fico_fico760+", "ltvc_ltvc60-80", "dti_dti<=30"])
    parts.append(d)
    parts.append(pd.DataFrame({
        "harp": p["dti_missing"].to_numpy(dtype=float),
        "plusieurs_emprunteurs": (p["n_borrowers"].to_numpy(dtype=float) >= 2).astype(float),
        "primo_accedant": (p["first_time_buyer"].to_numpy() == "Y").astype(float),
        "investissement": (p["occupancy"].to_numpy() == "I").astype(float),
        "refi_cashout": (p["purpose"].to_numpy() == "C").astype(float),
        "log_montant": np.log(p["orig_upb"].to_numpy(dtype=float) / 200_000),
        "duree_15ans": (p["orig_term"].to_numpy() <= 180).astype(float),
    }))
    if spread:      # prime de risque fixée par le prêteur
        parts.append(pd.DataFrame({"spread_octroi": np.clip(p["spread_orig"].to_numpy(dtype=float), SPREAD_MIN, SPREAD_MAX)}))
    if pmms_octroi:  # coût du crédit de la génération (poids de la mensualité)
        parts.append(pd.DataFrame({"pmms_octroi": p["mkt_rate_orig"].to_numpy(dtype=float)}))
    if macro:
        parts.append(pd.DataFrame({"chomage": p["chomage"].to_numpy(dtype=float)}))
    if covid:
        parts.append(pd.DataFrame({"covid_forbearance": covid_flag(p)}))
    X = pd.concat([x.reset_index(drop=True) for x in parts], axis=1)
    X.index = p.index
    return X


def design_def_pour(coefs, p: pd.DataFrame) -> pd.DataFrame:
    """Matrice du modèle de défaut cohérente avec des coefficients donnés."""
    return design_def(p, spread="spread_octroi" in coefs.index, pmms_octroi="pmms_octroi" in coefs.index,
                      macro="chomage" in coefs.index, covid="covid_forbearance" in coefs.index)
