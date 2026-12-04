"""Taux de marché à l'octroi et spread à l'octroi (prix du risque, figé à la signature).

Usage :
    from ecl_prepay.market import add_origination_spread
    df = add_origination_spread(df, mkt)    # ajoute mkt_rate_orig et spread_orig
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (market.py) sans changement du code des fonctions ; décalage d'octroi lu dans config/donnees.yaml.
# Modifications 29/11/2026 : mkt_rate_orig = PMMS de même durée interpolé (market/incitation.py) ; V8.
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import charger_config
from .incitation import pmms_de_meme_duree
from .series import yyyymm_to_period


# Décalage entre la fixation du taux et le 1er paiement (en mois).
# Un prêt signé en janvier a son 1er paiement en mars, et le taux est bloqué
# quelques semaines avant la signature. Valeur validée empiriquement dans
# notebooks/annexes/A1_delais_marche_prix_etats.ipynb (corrélation maximale) ; valeur dans config/donnees.yaml.
ORIGINATION_LAG = charger_config("donnees")["decalages"]["octroi"]

def add_origination_spread(df: pd.DataFrame, mkt: pd.DataFrame, lag: int = ORIGINATION_LAG) -> pd.DataFrame:
    """Ajoute le taux de marché à l'octroi et le spread à l'octroi.

    mkt_rate_orig : PMMS de même durée que le contrat (interpolé 15 / 30 ans) du mois (1er paiement - lag)
    spread_orig   : taux du contrat - mkt_rate_orig, en points de %
    """
    out = df.copy()
    month = yyyymm_to_period(out["first_pay"]) - lag
    m30 = mkt["mort30"].reindex(month).to_numpy()
    m15 = mkt["mort15"].reindex(month).to_numpy()
    out["mkt_rate_orig"] = pmms_de_meme_duree(out["orig_term"].to_numpy(), m15, m30)
    out["spread_orig"] = out["orig_rate"] - out["mkt_rate_orig"]
    return out
