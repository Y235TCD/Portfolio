# Refonte 28/11/2026 : extrait de l'ancien paquet (panel.py) sans changement du code des fonctions ; décalages lus dans config/donnees.yaml.
# Modifications 29/11/2026 : mkt_rate = PMMS de même durée interpolé (market/incitation.py, choix figé du 29/11) au lieu
#   de « 15 ans si durée ≤ 180, sinon 30 ans » ; seuil du burnout lu dans config/modeles.yaml.
"""Panel prêt × mois : une ligne par prêt et par mois de présence dans le portefeuille.

C'est la base des modèles de durée en temps discret (logit, cours d'ALM chap. 2)
et des covariables qui varient dans le temps (Cox, cours de modèles de durée).

Attention à la taille : 805 000 prêts × ~51 mois ≈ 41 millions de lignes.
On travaille donc sur un ÉCHANTILLON (paramètre n).

Usage :
    from ecl_prepay.data import loan_month_panel
    p = loan_month_panel(df, mkt, n=100_000)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import charger_config
from .loans import yyyymm_to_index
from ..market.incitation import pmms_de_meme_duree

_DECALAGES = charger_config("donnees")["decalages"]

# Décalage entre le taux de marché observé et le remboursement effectif (en mois) :
# demande de refinancement, instruction, signature (≈ 45 à 60 jours).
INCENTIVE_LAG = _DECALAGES["incitation"]
# Les covariables sont figées avant le début du mois de risque.
# Case-Shiller de t-2 est généralement publié vers la fin de t.
HPI_LAG = _DECALAGES["prix_immo"]
UNEMPLOYMENT_LAG = _DECALAGES["chomage"]
BURNOUT_SEUIL = float(charger_config("modeles")["ra"]["burnout_seuil"])


def _market_by_index(mkt: pd.DataFrame, col: str) -> pd.Series:
    return pd.Series(mkt[col].to_numpy(), index=[p.year * 12 + p.month for p in mkt.index])


def balance_fraction(r, term, paid):
    """Fraction du capital restant après `paid` mensualités, au taux mensuel `r`."""
    k = np.minimum(paid, term)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(r > 0, ((1 + r) ** term - (1 + r) ** k) / ((1 + r) ** term - 1), 1 - k / term)


def loan_month_panel(df: pd.DataFrame, mkt: pd.DataFrame, n: int | None = 100_000,
                     random_state: int = 0, lag: int = INCENTIVE_LAG,
                     keep: tuple = ("vintage", "orig_term", "orig_rate", "orig_upb", "fico", "ltv",
                                    "dti", "dti_missing", "purpose", "occupancy", "channel"),
                     hpi_lag: int = HPI_LAG, hpi_etats: pd.DataFrame | None = None) -> pd.DataFrame:
    """Construit le panel prêt × mois (sur un échantillon de n prêts, ou tous si n=None).

    Colonnes :
      loan_id, age (ancienneté en mois, 1 = mois du 1er paiement), mois (Period M)
      mkt_rate   taux PMMS de même durée que le contrat (interpolé 15 / 30 ans), observé `lag` mois avant
      incitation taux du contrat - mkt_rate (points de %) : > 0 = refinancer est intéressant
      ra, defaut indicatrices de l'événement CE mois-ci (0 sauf le dernier mois du prêt)
      + les variables d'octroi listées dans `keep`
    `hpi_lag` : décalage (mois) de l'indice de prix utilisé pour la LTV courante.
    `hpi_etats` : grille FHFA par État (ecl_prepay.market.load_hpi_etats) ; la LTV courante est alors
    réévaluée avec l'indice de l'État du bien (indice national si l'État est absent).
    """
    d = df if n is None or n >= len(df) else df.sample(n, random_state=random_state)
    dur = d["duration"].astype(int).to_numpy()
    rows = np.repeat(np.arange(len(d)), dur)
    starts = np.cumsum(dur) - dur
    age = np.arange(len(rows)) - np.repeat(starts, dur) + 1
    cal = yyyymm_to_index(d["first_pay"]).to_numpy()[rows] + age - 1

    ev = np.zeros(len(rows), dtype=int)
    ev[np.cumsum(dur) - 1] = d["event"].to_numpy()

    m30 = _market_by_index(mkt, "mort30").reindex(cal - lag).to_numpy()
    m15 = _market_by_index(mkt, "mort15").reindex(cal - lag).to_numpy()
    term = d["orig_term"].to_numpy()[rows]
    mkt_rate = pmms_de_meme_duree(term, m15, m30)

    p = pd.DataFrame({
        "loan_id": d["loan_id"].to_numpy()[rows],
        "age": age,
        "mois": pd.PeriodIndex.from_fields(year=(cal - 1) // 12, month=(cal - 1) % 12 + 1, freq="M"),
        "mkt_rate": mkt_rate,
        "ra": (ev == 1).astype(np.int8),
        "defaut": (ev == 2).astype(np.int8),
    })
    for c in keep:
        p[c] = d[c].to_numpy()[rows]
    p["incitation"] = p["orig_rate"] - p["mkt_rate"]
    p["cal"] = cal                                     # mois absolu (année*12 + mois), pratique pour les découpages
    p["mois_annee"] = (cal - 1) % 12 + 1               # saisonnalité (déménagements l'été)

    # --- Burnout : nombre de mois PASSÉS avec une incitation > 0,5 point sans avoir remboursé.
    # Un emprunteur qui n'a pas refinancé malgré une forte incitation est moins réactif ensuite.
    itm = (p["incitation"].to_numpy() > BURNOUT_SEUIL).astype(np.int32)
    cs = np.cumsum(itm)
    base = np.repeat(cs[starts] - itm[starts], dur)
    p["burnout"] = cs - itm - base

    # --- LTV courante estimée = LTV d'octroi × solde théorique restant × prix d'octroi / prix actuels.
    # Solde théorique d'un prêt à annuités constantes après k mensualités : ((1+r)^N - (1+r)^k) / ((1+r)^N - 1).
    r = p["orig_rate"].to_numpy() / 1200
    N = p["orig_term"].to_numpy()
    bal = balance_fraction(r, N, age - 1)
    p["solde_theorique"] = bal
    hpi = _market_by_index(mkt, "prix_immo")
    first = yyyymm_to_index(d["first_pay"]).to_numpy()[rows]
    hpi_orig = hpi.reindex(first - 3).to_numpy()       # mois de fixation du prix (≈ signature)
    hpi_now = hpi.reindex(cal - hpi_lag).to_numpy()
    facteur = hpi_orig / hpi_now
    if hpi_etats is not None:
        etat = d["state"].to_numpy()[rows]
        col = pd.Index(hpi_etats.columns).get_indexer(etat)
        g = hpi_etats.to_numpy()
        lig = lambda c: pd.Index(hpi_etats.index).get_indexer(c)
        i0, i1 = lig(first - 3), lig(cal - hpi_lag)
        ok = (col >= 0) & (i0 >= 0) & (i1 >= 0)
        f_etat = np.full(len(rows), np.nan)
        f_etat[ok] = g[i0[ok], col[ok]] / g[i1[ok], col[ok]]
        facteur = np.where(np.isfinite(f_etat), f_etat, facteur)
    p["ltv_courante"] = p["ltv"].to_numpy() * bal * facteur
    p["chomage"] = _market_by_index(mkt, "chomage").ffill().reindex(cal - UNEMPLOYMENT_LAG).to_numpy()   # oct. 2025 manquant (shutdown)
    p["prix_immo_yoy"] = _market_by_index(mkt, "prix_immo_yoy").reindex(cal - hpi_lag).to_numpy()
    return p
