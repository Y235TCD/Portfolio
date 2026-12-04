"""Staging IFRS 9 indicatif : seuil relatif sur la PD 12 mois et backstop des 30 jours de retard.

Seuil relatif : config/ifrs9.yaml. Constat de l'audit (Phase 0) : évalué avec α = 1, pas avec la PD pondérée.
"""
# Modifications 29/11/2026 : raccord minimal à la spécification V8 de la PD (pmms_octroi, chômage) en attendant la
#   réécriture de la Phase 6.
# Refonte 28/11/2026 : extrait de l'ancien paquet (ifrs9.py) sans changement du code des fonctions ; seuil lu dans config/ifrs9.yaml.
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import charger_config
from ..data.panel import balance_fraction
from ..models.defaut import design_def
from .projection import _alpha, _hasard

SEUIL_SICR = charger_config("ifrs9")["staging"]["seuil_relatif"]


def pd_12m_defaut(etat: pd.DataFrame, coefs_def: pd.Series, alpha: float = 1.0,
                 ltv_orig: bool = False, prix_immo_annuel: float = 0.0, prix_immo_choc: float = 0.0) -> np.ndarray:
    """PD sans RA jusqu'à 12 mois, bornée par l'échéance. `ltv_orig` fige le prix du bien à l'octroi.
    `prix_immo_annuel`, `prix_immo_choc` : trajectoire de prix du scénario, identique à `projeter`
    (tendance annuelle et choc étalé linéairement sur 24 mois)."""
    n = len(etat)
    rows = np.repeat(np.arange(n), 12)
    k = np.tile(np.arange(1, 13), n)
    L = etat.iloc[rows].reset_index(drop=True)
    P = L.copy()
    P["age"] = L["age"].to_numpy() + k
    r = L["orig_rate"].to_numpy() / 1200
    N = L["orig_term"].to_numpy()
    bal = balance_fraction(r, N, P["age"].to_numpy() - 1)
    if ltv_orig:
        P["ltv_courante"] = L["ltv"].to_numpy() * bal
    else:
        ouverture = balance_fraction(r, N, L["age"].to_numpy() - 1)
        prix = (1 + prix_immo_annuel) ** (k / 12) * (1 + prix_immo_choc * np.minimum(k, 24) / 24)
        P["ltv_courante"] = L["ltv_courante"].to_numpy() * bal / ouverture / prix
    h = np.clip(_hasard(coefs_def, design_def(P, spread="spread_octroi" in coefs_def.index, pmms_octroi="pmms_octroi" in coefs_def.index,
                                    macro="chomage" in coefs_def.index, covid=False)) * _alpha(k, alpha), 0.0, 1.0)
    h[P["age"].to_numpy() > N] = 0.0
    return 1.0 - np.prod(1.0 - h.reshape(n, 12), axis=1)

def staging_indicatif(etat: pd.DataFrame, coefs_def: pd.Series, seuil: float = SEUIL_SICR, alpha: float = 1.0,
                      seuil_absolu: float | None = None, hausse_min: float = 0.0,
                      prix_immo_annuel: float = 0.0, prix_immo_choc: float = 0.0) -> pd.DataFrame:
    """Seuil relatif d'exercice (PD 12 mois actuelle > `seuil` × PD de référence) et présomption
    de dégradation à partir de 30 jours de retard. `alpha` applique un facteur point-in-time à la PD
    actuelle (staging sous scénario) ; `seuil_absolu` ajoute un critère PD 12 mois actuelle > seuil ;
    `hausse_min` exige en plus une hausse absolue de PD (ex. 0,005 = 50 pb) pour le critère relatif ;
    `prix_immo_*` appliquent à la PD actuelle la trajectoire de prix du scénario (staging par scénario)."""
    orig = pd_12m_defaut(etat, coefs_def, ltv_orig=True)
    actuelle = pd_12m_defaut(etat, coefs_def, alpha=alpha, prix_immo_annuel=prix_immo_annuel,
                             prix_immo_choc=prix_immo_choc)
    signal_pd = (actuelle > seuil * orig) & (actuelle - orig > hausse_min)
    if seuil_absolu is not None:
        signal_pd = signal_pd | (actuelle > seuil_absolu)
    retard = pd.to_numeric(etat["dlq_final"], errors="coerce").ge(1).to_numpy()
    return pd.DataFrame({"pd_reference": orig, "pd_actuelle": actuelle, "signal_pd": signal_pd,
                         "retard_30j": retard, "stage": np.where(signal_pd | retard, 2, 1)}, index=etat.index)
