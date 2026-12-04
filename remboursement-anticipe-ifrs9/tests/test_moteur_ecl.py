"""Tests du moteur ECL (Phase 6) sur un portefeuille et un marché synthétiques."""
import numpy as np
import pandas as pd
import pytest

import ecl_prepay.models as M
from ecl_prepay.ifrs9 import moteur as Mo

ARRETE = pd.Period("2026-03", "M")


def _marche(prix_futur=1.0, chomage_futur=4.3, n_traj=1, h=360):
    mois = pd.period_range("2008-01", ARRETE, freq="M")
    hist = pd.DataFrame({"mort30": 6.0, "mort15": 5.4, "prix_immo": 400.0, "chomage": 4.3}, index=mois)
    fut = {"pmms30": np.full((n_traj, h), 6.0), "pmms15": np.full((n_traj, h), 5.4),
           "hpi": np.full((n_traj, h), 400.0 * prix_futur), "chomage": np.full((n_traj, h), chomage_futur)}
    return Mo.marche_scenarios(hist, ARRETE, fut)


def _prets(n=3):
    return pd.DataFrame({
        "loan_id": [f"P{i}" for i in range(n)], "event": 0, "upb_final": 200_000.0, "ltv": 80.0, "mkt_rate_orig": 6.0,
        "first_pay": 202203, "rem_months_final": 300, "orig_term": 360, "orig_rate": 6.5, "orig_upb": 220_000.0,
        "fico": 740.0, "dti": 35.0, "dti_missing": 0, "purpose": "P", "occupancy": "P", "channel": "R", "n_borrowers": 2,
        "first_time_buyer": "N", "mi_pct": 0.0, "spread_orig": 0.5, "dlq_final": ["00", "00", "01"][:n], "vintage": 2022})


def _coefs(const_ra=-4.0, const_d=-7.0):
    p = pd.DataFrame([dict(age=24, incitation=0.0, orig_rate=6.5, orig_term=360, orig_upb=2e5, fico=740.0, ltv_courante=70.0,
                           dti=35.0, dti_missing=0, purpose="P", occupancy="P", channel="R", burnout=0, mois_annee=6,
                           n_borrowers=2, first_time_buyer="N", spread_orig=0.5, mkt_rate_orig=6.0, chomage=4.3)])
    c_ra = pd.Series(0.0, index=["const"] + list(M.design_ra(p).columns)); c_ra["const"] = const_ra
    c_d = pd.Series(0.0, index=["const"] + list(M.design_def(p, covid=False).columns)); c_d["const"] = const_d
    return c_ra, c_d


def test_etat_arrete():
    m = _marche()
    e = Mo.etat_arrete(_prets(), m, ARRETE)
    assert (e["age0"] == 2026 * 12 + 3 - (2022 * 12 + 3) + 1).all()
    assert e["valeur_bien0"].iloc[0] == pytest.approx(220_000 / 0.8)       # prix plats
    assert list(e["retard"]) == [0, 0, 1]


def test_ecl_coherente_et_effet_du_ra():
    m = _marche()
    e = Mo.etat_arrete(_prets(), m, ARRETE)
    c_ra, c_d = _coefs()
    r = Mo.projeter(e, m, c_ra, c_d, ARRETE, ajustement=False)
    assert (r["ecl12"] <= r["ecl_vie"]).all()
    assert (r["ecl_vie"] < r["ecl_vie_sans_ra"]).all()                    # le RA réduit l'ECL à vie
    assert (r["ecl_vie"] == r["ecl_vie_modele"]).all()                    # sans ajustement : identiques
    h_d = 1 / (1 + np.exp(7.0))
    assert r["pd12_sans_ra"].iloc[0] == pytest.approx(1 - (1 - h_d) ** 12, rel=1e-6)
    sans_defaut = Mo.projeter(e, m, c_ra, _coefs(const_d=-60)[1], ARRETE, ajustement=False)
    assert sans_defaut["ecl_vie"].max() < 1e-12


def test_ajustement_chomage_et_prix():
    c_ra, c_d = _coefs()
    e = Mo.etat_arrete(_prets(1), _marche(), ARRETE)
    base = Mo.projeter(e, _marche(), c_ra, c_d, ARRETE)
    chom = Mo.projeter(e, _marche(chomage_futur=6.3), c_ra, c_d, ARRETE)
    assert chom["ecl_vie"].iloc[0] > base["ecl_vie"].iloc[0]
    assert chom["ecl_vie_modele"].iloc[0] == pytest.approx(base["ecl_vie_modele"].iloc[0])   # le modèle seul ne bouge pas
    baisse = Mo.projeter(e, _marche(prix_futur=0.7), c_ra, c_d, ARRETE)
    assert baisse["ecl_vie"].iloc[0] > base["ecl_vie"].iloc[0]                             # LGD plus forte


def test_staging_et_reference_a_l_octroi():
    c_ra, c_d = _coefs()
    m = _marche()
    e = Mo.etat_arrete(_prets(), m, ARRETE)
    ref = Mo.pd12_octroi(e, m, c_d, ajustement=False)
    act = Mo.projeter(e, m, c_ra, c_d, ARRETE, ajustement=False)["pd12_sans_ra"].to_numpy()
    assert np.allclose(ref, act)                                          # rien n'a changé : même PD
    st = Mo.staging(np.array([0.01, 0.02, 0.01]), np.array([0.01, 0.01, 0.01]), np.array([0, 0, 1]), 1.5, 1)
    assert list(st) == [1, 2, 2]


def test_sensibilite_staging_filet_et_monotonie():
    """Le filet « retard » est toujours appliqué ; un seuil plus haut ne met jamais plus de prêts en stage 2."""
    import pandas as pd
    from ecl_prepay.ifrs9.moteur import sensibilite_staging
    p = pd.DataFrame({"pd12_sans_ra": [0.010, 0.012, 0.030, 0.005], "pd12_octroi": [0.010, 0.010, 0.010, 0.010],
                      "retard": [0, 0, 0, 1], "upb_final": [100.0] * 4, "ecl12": [1.0] * 4, "ecl_vie": [3.0] * 4})
    t = sensibilite_staging(p, [1.1, 1.5, 3.5], [0.5], 1, 1.5)
    rel = t[t["type"] == "relative"]
    assert list(rel["prets_sicr_pd"]) == [2, 1, 0]
    assert rel["part_prets_s2"].is_monotonic_decreasing and rel["part_prets_s2"].min() == 0.25   # filet seul
    assert t.loc[t["retenue"], "regle"].tolist() == ["relative × 1.5"]
    assert t.loc[t["type"] == "absolue", "prets_sicr_pd"].item() == 1                         # +2 pt > 0,5 pt
    assert np.isclose(rel["ecl_retenue"].iloc[-1], 3 * 1 + 3.0)


def test_options_ra_constant_et_lgd():
    """h_ra_constant : RA identique, indépendant des taux ; lgd_params : une décote plus forte augmente l'ECL."""
    from ecl_prepay.ifrs9 import moteur as Mo
    import pandas as pd
    arr = pd.Period("2026-03", "M")
    m = _marche()
    e = Mo.etat_arrete(_prets(), m, arr)
    cra, cd = _coefs()
    base = Mo.projeter(e, m, cra, cd, arr, horizon_max=120)
    cst = Mo.projeter(e, m, cra, cd, arr, horizon_max=120, h_ra_constant=0.01)
    assert np.allclose(cst["pp12"], cst["pp12"].iloc[0])                    # même RA pour tous les prêts
    assert np.allclose(cst["ecl_vie_sans_ra"], base["ecl_vie_sans_ra"])      # sans RA : inchangé
    haute = Mo.projeter(e, m, cra, cd, arr, horizon_max=120, lgd_params={"decote": 0.40, "frais": 0.20})
    assert haute["ecl_vie"].sum() > base["ecl_vie"].sum()


def test_ead_au_dernier_paiement():
    """04/12/2026 : EAD figée au dernier paiement (+ intérêts courus) ; m = 1 sans intérêts = ancienne convention."""
    arr = pd.Period("2026-03", "M")
    m = _marche()
    e = Mo.etat_arrete(_prets(), m, arr)
    cra, cd = _coefs()
    kw = dict(horizon_max=120, ajustement=False)
    ancienne = Mo.projeter(e, m, cra, cd, arr, ead_params={"echeances_impayees": 1, "interets_courus": False}, **kw)
    capital = Mo.projeter(e, m, cra, cd, arr, ead_params={"echeances_impayees": 3, "interets_courus": False}, **kw)
    complete = Mo.projeter(e, m, cra, cd, arr, ead_params={"echeances_impayees": 3, "interets_courus": True}, **kw)
    assert (capital["ecl_vie"] > ancienne["ecl_vie"]).all()             # solde plus ancien, donc plus élevé
    assert (complete["ecl_vie"] > capital["ecl_vie"]).all()             # intérêts impayés en plus
    assert np.allclose(complete["pd12_sans_ra"], ancienne["pd12_sans_ra"])   # la PD ne bouge pas
    assert np.allclose(complete["pp12"], ancienne["pp12"])
