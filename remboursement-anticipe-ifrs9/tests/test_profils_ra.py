"""Tests de models/profils.py : PP12 de prêts types (Phase 8)."""
import numpy as np
import pandas as pd
import pytest

from ecl_prepay.config import ROOT, charger_config
from ecl_prepay.models.profils import pp12_profil, table_profils

COEFS = ROOT / "outputs" / "modeles" / "ra_livre_coefficients.csv"


@pytest.mark.skipif(not COEFS.exists(), reason="coefficients du modèle livré absents (lancer S4)")
def test_profils_ordre_economique():
    """À 1 pt d'incitation : PP12 décroît avec la LTV courante, croît avec le FICO ; PP12 croît avec l'incitation."""
    c = charger_config("modeles")["profils_ra"]
    co = pd.read_csv(COEFS, index_col=0)["coef"]
    ref = c["reference"]
    pp = pp12_profil(co, ref, np.array([-2.0, 0.0, 1.0, 2.0]))
    assert np.all(np.diff(pp) > 0) and np.all((pp > 0) & (pp < 1))
    ltv = [pp12_profil(co, {**ref, "ltv_courante": v}, np.array([1.0]))[0] for v in (70, 95, 110)]
    assert ltv[0] > ltv[1] > ltv[2]
    fico = [pp12_profil(co, {**ref, "fico": v}, np.array([1.0]))[0] for v in (600, 700, 760)]
    assert fico[0] < fico[1] < fico[2]
    t = table_profils(co, ref, {"F": {"r": {}, "b": {"fico": 600}}}, [1.0])
    assert t["reference"].sum() == 1 and len(t) == 2
