"""Tests du module de validation des scénarios (réponses aux chocs, CRPS, VAR en différences, métriques).

    pytest tests/test_validation_scenarios.py -q
"""
import numpy as np
import pandas as pd
from scipy.stats import norm

from ecl_prepay.scenarios import validation as V
from ecl_prepay.scenarios.bvar import matrices_var


def test_crps_echantillon_retrouve_la_formule_normale():
    x = np.random.default_rng(0).standard_normal(200_000)
    for y in (-1.0, 0.0, 2.0):
        exact = y * (2 * norm.cdf(y) - 1) + 2 * norm.pdf(y) - 1 / np.sqrt(np.pi)      # Gneiting et Raftery (2007)
        assert abs(V.crps_echantillon(x, y) - exact) < 5e-3


def test_crps_plus_petit_pour_la_bonne_distribution():
    rng = np.random.default_rng(1)
    bonne, decalee = rng.normal(0, 1, 5000), rng.normal(2, 1, 5000)
    assert V.crps_echantillon(bonne, 0.1) < V.crps_echantillon(decalee, 0.1)


def test_reponses_chocs_var1_analytique():
    A = np.array([[0.5, 0.1], [0.2, 0.7]])
    S = np.array([[1.0, 0.3], [0.3, 0.5]])
    B = np.vstack([np.zeros((1, 2)), A.T])                       # format (k, n) de matrices_var
    r = V.reponses_chocs(B, S, 1, ["a", "b"], ["a", "b"], 5)
    P = np.linalg.cholesky(S)
    for h in range(6):
        np.testing.assert_allclose(r[h], np.linalg.matrix_power(A, h) @ P, atol=1e-12)


def test_reponses_chocs_ordre_cholesky_inverse():
    A = np.array([[0.5, 0.0], [0.0, 0.5]]); S = np.array([[1.0, 0.5], [0.5, 1.0]])
    B = np.vstack([np.zeros((1, 2)), A.T])
    r = V.reponses_chocs(B, S, 1, ["a", "b"], ["b", "a"], 0)[0]
    # chocs dans l'ordre (b, a) : le choc de « a » (colonne 1) ne touche pas b (ligne 1) à l'impact,
    # le choc de « b » (colonne 0) touche « a » (ligne 0) par la corrélation des résidus
    assert abs(r[1, 1]) < 1e-12 and r[0, 0] > 0


def test_verdict_signes_quatre_categories():
    q = np.zeros((3, 13, 3, 3))
    vars_, ordre = ["pmms30", "log_hpi", "chomage"], ["chomage", "log_hpi", "pmms30"]
    i, j = vars_.index("log_hpi"), ordre.index("pmms30")          # attendu < 0
    for bas, med, haut, attendu in [(-2, -1, -0.5, "conforme"), (0.5, 1, 2, "contraire"),
                                    (-1, -0.2, 0.5, "bon signe, non significatif"), (-0.5, 0.2, 1, "nul (bande contenant 0)")]:
        q[:, 12, i, j] = [bas, med, haut]
        v = V.verdict_signes(q, vars_, ordre, horizons=(12,))
        assert v[(v.choc == "pmms30") & (v.reponse == "log_hpi")].verdict.iloc[0] == attendu


def test_var_diff_retrouve_ses_retards_et_coefficients():
    rng = np.random.default_rng(2)
    T = 4000
    d = np.zeros((T, 2))
    for t in range(2, T):
        d[t] = np.array([0.4 * d[t - 1, 0] + 0.2 * d[t - 2, 0], 0.5 * d[t - 1, 1]]) + rng.normal(0, 0.1, 2)
    niveaux = pd.DataFrame(np.cumsum(d, axis=0), columns=["x", "y"], index=pd.period_range("1700-01", periods=T, freq="M"))
    m = V.VARDiff(["x", "y"], 6).estimer(niveaux)
    assert m.p == 2
    np.testing.assert_allclose(m.B[1:3, 0], [0.4, 0.0], atol=0.04)
    sims = m.simuler(niveaux, 12, 200, rng)
    assert sims.shape == (200, 12, 2)


def test_evaluer_couverture_et_pit():
    idx = pd.period_range("2020-01", periods=6, freq="M")
    realise = pd.DataFrame({"v": [0.0, 0.0, 0.0, 0.0, 0.0, 3.0]}, index=idx)
    sims = {"v": np.random.default_rng(0).standard_normal((4000, 5))}
    ev = V.evaluer(sims, realise, idx[0], [1, 5], {"v": 0.0})
    assert ev.set_index("h").at[1, "dans_90"] and not ev.set_index("h").at[5, "dans_90"]
    assert abs(ev.set_index("h").at[1, "pit"] - 0.5) < 0.05


def test_autocorrelations_ar1():
    rng = np.random.default_rng(3)
    x = np.zeros(20_000)
    for t in range(1, len(x)):
        x[t] = 0.6 * x[t - 1] + rng.standard_normal()
    ac = V.autocorrelations(x, (1, 2))
    assert abs(ac[1] - 0.6) < 0.02 and abs(ac[2] - 0.36) < 0.02


def test_matrices_var_coherent_avec_var_diff():
    y = np.arange(20, dtype=float).reshape(10, 2)
    Y, X = matrices_var(np.diff(y, axis=0), 1)
    assert (Y == 2).all() and (X[:, 1:] == 2).all()
