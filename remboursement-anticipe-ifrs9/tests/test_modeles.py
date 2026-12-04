"""Tests de la Phase 4 : spécifications RA (verrouillage) et défaut (V8), estimation, validation."""
import numpy as np
import pandas as pd
import pytest

import ecl_prepay.models as M
from ecl_prepay.models import estimation as E


def _pret(**kw):
    base = dict(age=24, incitation=0.0, orig_rate=5.0, orig_term=360, orig_upb=200_000.0, fico=740.0, ltv=80.0,
                ltv_courante=70.0, dti=35.0, dti_missing=0, purpose="P", occupancy="P", channel="R", burnout=0,
                mois_annee=6, n_borrowers=2, first_time_buyer="N", spread_orig=0.2, mkt_rate_orig=6.0, chomage=4.3,
                mois=pd.Period("2024-03", "M"))
    base.update(kw)
    return base


def test_verrou_noeuds_et_reconnaissance():
    p = pd.DataFrame([_pret(incitation=-3.0)])
    X = M.design_ra(p, verrouillage=True, noeuds_verrou=(2.0,))
    assert X.at[0, "verrou"] == pytest.approx(3.0) and X.at[0, "verrou_>2"] == pytest.approx(1.0)
    assert "verrou_x_log_solde" not in X                        # interaction rejetée (config)
    coefs = pd.Series(0.0, index=["const"] + list(X.columns))
    assert list(M.design_ra_pour(coefs, p).columns) == list(X.columns)


def test_noeuds_verrou_selon_les_donnees():
    assert M.noeuds_verrou_donnees(np.linspace(-1.1, 2, 500)) == ()
    assert M.noeuds_verrou_donnees(np.r_[np.full(50, -4.0), np.zeros(950)]) == (2.0,)


def test_defaut_v8_sans_taux_courant():
    p = pd.DataFrame([_pret(incitation=-3.0), _pret(incitation=2.0, spread_orig=5.0)])
    X = M.design_def(p)
    assert {"spread_octroi", "pmms_octroi", "chomage"} <= set(X.columns)
    assert not {"incitation", "taux_contrat", "prix_immo_yoy"} & set(X.columns)
    assert X["spread_octroi"].max() == pytest.approx(1.5)        # borne de config/modeles.yaml
    # l'incitation courante ne change pas la PD
    assert np.allclose(X.iloc[0].drop("spread_octroi"), X.iloc[1].drop("spread_octroi"))
    seul = pd.Series(0.0, index=["const"] + list(M.design_def(p, pmms_octroi=False).columns))
    assert "pmms_octroi" not in M.design_def_pour(seul, p)


def test_estimer_corrige_la_constante_du_sous_echantillonnage():
    rng = np.random.default_rng(0)
    n = 400_000
    x = rng.normal(size=n)
    y = (rng.random(n) < 1 / (1 + np.exp(-(-4.0 + 0.8 * x)))).astype(int)
    garde = (y == 1) | (rng.random(n) < 0.1)
    pret, mois = rng.integers(0, 50_000, n), rng.integers(0, 120, n)
    coefs, tab = E.estimer(pd.DataFrame({"x": x[garde], "nul": 0.0}), y[garde], 0.1, pret[garde], mois[garde])
    assert coefs["const"] == pytest.approx(-4.0, abs=0.08) and coefs["x"] == pytest.approx(0.8, abs=0.05)
    assert "nul" not in coefs.index                               # colonne sans variation retirée
    assert {"et_pret", "et_pret_mois", "ratio"} <= set(tab.columns)


def test_jeffreys():
    ok = E.jeffreys(10_000, 500, 0.05)
    assert ok["feu"] == "vert" and ok["p_sous_estimation"] == pytest.approx(0.5, abs=0.05)
    sous = E.jeffreys(10_000, 800, 0.05)
    assert sous["feu"] == "rouge" and sous["sens"] == "sous-estime"
