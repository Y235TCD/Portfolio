# Refonte 28/11/2026 : extrait de l'ancien paquet (data.py) sans changement du code des fonctions.
"""Chargement et nettoyage commun de la base de prêts.

Usage :
    from ecl_prepay.data import load_loans
    df = load_loans()

Tout le monde part de cette fonction : mêmes noms de colonnes, mêmes
valeurs manquantes, même définition de la durée et des événements.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import DATA_PATH, END_OBS, EVENTS

# Noms bruts -> noms courts
RENAME = {
    "classic_fico_": "fico",
    "first_time_homebuyer_indicator_": "first_time_buyer",
    "metropolitan_statistical_area_ms": "msa",
    "mortgage_insurance_percentage_mi": "mi_pct",
    "number_of_units_": "n_units",
    "occupancy_status_": "occupancy",
    "original_combined_loan_to_value_": "cltv",
    "original_debt_to_income_dti_rati": "dti",
    "original_upb_": "orig_upb",
    "original_loan_to_value_ltv_": "ltv",
    "original_interest_rate_": "orig_rate",
    "channel_": "channel",
    "property_state_": "state",
    "property_type_": "property_type",
    "postal_code_": "zip3",
    "loan_identifier_": "loan_id",
    "loan_purpose_": "purpose",
    "original_loan_term_": "orig_term",
    "number_of_borrowers_": "n_borrowers",
    "seller_name_": "seller",
    "first_payment_date_": "first_pay",
    "maturity_date_": "maturity",
    "dtt_evenement": "event",
    "dtt_mois_evenement": "event_month",
    "dtt_loan_age_evenement": "event_age",
    "dtt_curr_upb_final": "upb_final",
    "dtt_dlq_status_final": "dlq_final",
    "dtt_zb_code_final": "zb_code",
    "dtt_zb_dt_final": "zb_date",
    "dtt_rem_months_final": "rem_months_final",
    "dtt_upb_avant_evt": "upb_before_event",
}

# Codes "Not Available" du dictionnaire Freddie Mac -> NaN
NA_CODES = {
    "fico": [9999],
    "mi_pct": [999],
    "n_units": [99],
    "cltv": [999],
    "dti": [999],
    "ltv": [999],
    "n_borrowers": [99],
    "first_time_buyer": ["9"],
    "occupancy": ["9"],
    "channel": ["9"],
    "property_type": ["99"],
    "purpose": ["9"],
    "zip3": ["000"],
}

# Variables mesurées AU MOMENT DE L'ÉVÉNEMENT : elles servent à construire
# la cible, JAMAIS de variables explicatives (fuite d'information).
POST_EVENT_COLS = [
    "event_month", "event_age", "upb_final", "dlq_final", "zb_code",
    "zb_date", "rem_months_final", "upb_before_event",
]

STR_COLS = ["loan_id", "zip3", "msa", "dlq_final", "first_time_buyer",
            "occupancy", "channel", "property_type", "purpose", "state", "seller"]


def yyyymm_to_index(x: pd.Series) -> pd.Series:
    """YYYYMM -> nombre de mois absolu (pour calculer des écarts en mois)."""
    return (x // 100) * 12 + (x % 100)


def load_raw(path=DATA_PATH) -> pd.DataFrame:
    """Lecture brute avec noms courts, sans retraitement."""
    df = pd.read_csv(path, sep=";", low_memory=False,
                     dtype={c: str for c in RENAME if RENAME[c] in STR_COLS})
    return df.rename(columns=RENAME)


def load_loans(path=DATA_PATH, drop_unobserved: bool = True) -> pd.DataFrame:
    """Base nettoyée, une ligne par prêt.

    Colonnes ajoutées :
      vintage       année d'origination (année du 1er paiement)
      orig_quarter  trimestre d'origination, ex. '2015Q3' (depuis loan_id)
      event_label   libellé de l'événement
      duration      ancienneté (mois) à l'événement, ou à END_OBS si censuré
      prepaid       1 si RA volontaire (event == 1)
      defaulted     1 si défaut (event == 2)

    drop_unobserved : retire les prêts dont le 1er paiement est après END_OBS
    (durée <= 0, aucune information de survie).
    """
    df = load_raw(path)

    for col, codes in NA_CODES.items():
        df[col] = df[col].replace(codes, np.nan)

    df["vintage"] = df["first_pay"] // 100
    df["orig_quarter"] = "20" + df["loan_id"].str[1:3] + df["loan_id"].str[3:5]
    df["event_label"] = df["event"].map(EVENTS)

    # Durée en mois, calculée À PARTIR DES DATES pour tous les prêts :
    #   duration = mois(événement ou END_OBS) - mois(1er paiement) + 1
    # On n'utilise pas dtt_loan_age_evenement : sa convention change en octobre 2025
    # (environ 19 000 événements de 10/2025 à 03/2026 ont un âge sans le "+1").
    # Les dates donnent le temps depuis le premier paiement initial. Le compteur
    # Freddie Mac peut repartir de zéro après une modification (cf. dictionnaire).
    start = yyyymm_to_index(df["first_pay"])
    end = df["event_month"].fillna(END_OBS).astype(int)
    df["duration"] = (yyyymm_to_index(end) - start + 1).astype(float)

    # DTI manquant = refinancements "relief / HARP" (2010-2018), où le DTI
    # n'était pas exigé. Manquant informatif : on le garde comme indicatrice.
    df["dti_missing"] = df["dti"].isna().astype(int)

    df["prepaid"] = (df["event"] == 1).astype(int)
    df["defaulted"] = (df["event"] == 2).astype(int)

    if drop_unobserved:
        df = df[df["duration"] > 0].reset_index(drop=True)

    return df


def features(df: pd.DataFrame) -> pd.DataFrame:
    """Colonnes utilisables comme variables explicatives (sans fuite)."""
    excluded = set(POST_EVENT_COLS) | {
        "event", "event_label", "duration", "prepaid", "defaulted", "loan_id",
    }
    return df[[c for c in df.columns if c not in excluded and not c.startswith("dtt_")]]
