"""Tests du générateur de scénarios (BVAR, écart 30/15, prolongation, quadrature, tirage stratifié).

    pytest tests/test_scenarios.py -q
"""
import numpy as np
import pandas as pd
import pytest

from ecl_prepay.config import MARKET_DIR, charger_config
from ecl_prepay.scenarios import couche1 as C
from ecl_prepay.scenarios.bvar import (estimer_bvar, log_vraisemblance_marginale, matrices_var,
                                       observations_fictives)
from ecl_prepay.scenarios.ecart import EcartAR1

fhfa = pytest.mark.skipif(not (MARKET_DIR / "fred" / "HPIPONM226S.csv").exists(), reason="série FHFA absente")


def _var1(T=3000, seed=0):
    rng = np.random.default_rng(seed)
    A = np.array([[0.9, 0.05], [-0.1, 0.8]]); c = np.array([0.2, 0.1])
    y = np.zeros((T, 2))
    for t in range(1, T):
        y[t] = c + A @ y[t - 1] + rng.normal(0, 0.3, 2)
    return pd.DataFrame(y, columns=["a", "b"], index=pd.period_range("1800-01", periods=T, freq="M")), A, c


def test_matrices_var_alignement():
    y = np.arange(12, dtype=float).reshape(6, 2)
    Y, X = matrices_var(y, 2)
    assert Y.shape == (4, 2) and X.shape == (4, 5)
    np.testing.assert_array_equal(X[0], [1, 2, 3, 0, 1])       # [1, y_{t-1}, y_{t-2}] pour t = 2


def test_bvar_retrouve_un_var_connu():
    d, A, c = _var1()
    m = estimer_bvar(d, ["a", "b"], 1, {"lambda": [5.0], "mu": [None], "delta": [None]}, affiner=False)
    np.testing.assert_allclose(m.B[1:].T, A, atol=0.03)
    np.testing.assert_allclose((m.S / (m.dof - 3)).diagonal(), [0.09, 0.09], rtol=0.06)


def test_prior_minnesota_tres_serre_impose_la_marche_aleatoire():
    d, *_ = _var1()
    m = estimer_bvar(d, ["a", "b"], 1, {"lambda": [1e-4], "mu": [None], "delta": [None]}, affiner=False)
    np.testing.assert_allclose(m.B[1:].T, np.eye(2), atol=1e-3)


def test_vraisemblance_marginale_finie_et_prior_propre():
    d, *_ = _var1(400)
    Y, X = matrices_var(d.to_numpy(), 2)
    Yd, Xd = observations_fictives(np.array([0.3, 0.3]), d.iloc[:2].mean().to_numpy(), 2, 0.2, 1.0, 1.0)
    assert Yd.shape[0] - X.shape[1] > 1
    assert np.isfinite(log_vraisemblance_marginale(Y, X, Yd, Xd))


def test_vraisemblance_marginale_prefere_le_bon_retard():
    d, *_ = _var1(600)
    g = {"lambda": [0.5], "mu": [None], "delta": [None]}
    assert estimer_bvar(d, ["a", "b"], 1, g, affiner=False).log_ml > estimer_bvar(d, ["a", "b"], 4, g, affiner=False).log_ml


def test_simulation_dimensions_et_reproductibilite():
    d, *_ = _var1(500)
    m = estimer_bvar(d, ["a", "b"], 2, {"lambda": [0.5], "mu": [1.0], "delta": [1.0]}, affiner=False)
    s1 = m.simuler(d.to_numpy(), 12, 50, np.random.default_rng(1))
    s2 = m.simuler(d.to_numpy(), 12, 50, np.random.default_rng(1))
    assert s1.shape == (50, 12, 2) and np.array_equal(s1, s2)


def test_ecart_ar1_estimation_et_plancher():
    rng = np.random.default_rng(3)
    e = np.empty(5000); e[0] = 0.6
    for t in range(1, len(e)):
        e[t] = 0.57 + 0.97 * (e[t - 1] - 0.57) + 0.04 * rng.standard_normal()
    m = EcartAR1.estimer(pd.Series(e))
    assert abs(m.rho - 0.97) < 0.01 and abs(m.sigma - 0.04) < 0.002
    traj = m.simuler(2000, 60, rng)
    assert traj.shape == (2000, 60)
    assert (m.pmms15(np.full_like(traj, 5.0), traj) <= 5.0).all()          # PMMS15 ≤ PMMS30 (plancher à 0)
    moy = m.moyenne(400)
    assert abs(moy[-1] - m.mu) < 1e-3 and abs(moy[0] - (m.mu + m.rho * (m.e0 - m.mu))) < 1e-12


@pytest.mark.parametrize("mode", ["melange", "interpolation"])
def test_prolongation_continue_et_ancree(mode):
    rng = np.random.default_rng(0)
    n, h_exp, fin, tot = 20, 36, 72, 360
    h_sim = fin if mode == "melange" else h_exp
    traj = np.cumsum(rng.normal(0, 0.1, (n, h_sim, 3)), axis=1) + np.array([6.0, 600.0, 4.0])
    anc = {"pmms30": 5.8, "chomage": 5.6, "croissance_log_hpi": 0.35}
    out = C.prolonger(traj, anc, h_exp, fin, tot, mode)
    assert out.shape == (n, tot, 3)
    np.testing.assert_array_equal(out[:, :h_exp], traj[:, :h_exp])
    np.testing.assert_allclose(out[:, fin - 1:, 0], 5.8)                     # taux à l'ancrage dès le mois 72
    np.testing.assert_allclose(out[:, fin - 1:, 2], 5.6)
    np.testing.assert_allclose(np.diff(out[:, fin:, 1], axis=1), 0.35)        # croissance des prix de long terme
    saut = np.abs(out[:, h_exp, :] - out[:, h_exp - 1, :]).max()
    assert saut < 1.0                                                         # pas de cassure au mois h_exp


def test_quadrature_loi_normale_redonne_gauss_hermite():
    x = np.random.default_rng(0).standard_normal(400_000)
    noeuds, poids = C.quadrature_gauss(x, 3)
    np.testing.assert_allclose(noeuds, [-np.sqrt(3), 0, np.sqrt(3)], atol=0.03)
    np.testing.assert_allclose(poids, [1 / 6, 2 / 3, 1 / 6], atol=0.01)


def test_quadrature_exacte_jusqu_au_degre_5_sur_la_loi_empirique():
    x = np.random.default_rng(1).gamma(3.0, size=5000)                         # loi asymétrique
    noeuds, poids = C.quadrature_gauss(x, 3)
    assert abs(poids.sum() - 1) < 1e-12 and (poids > 0).all()
    for d in range(6):
        assert abs(np.sum(poids * noeuds ** d) - np.mean(x ** d)) < 1e-6 * max(1, np.mean(x ** d))


def test_tirage_stratifie_par_decile():
    s = np.random.default_rng(2).standard_normal(10_000)
    idx = C.tirage_stratifie(s, 1000, 10, np.random.default_rng(0))
    assert len(idx) == 1000 and len(set(idx)) == 1000
    deciles = np.searchsorted(np.quantile(s, np.linspace(0, 1, 11))[1:-1], s[idx], side="right")
    assert (np.bincount(deciles, minlength=10) == 100).all()


@fhfa
def test_macro_sans_trou_sur_la_fenetre():
    from ecl_prepay.market import load_macro
    cfg = charger_config("scenarios")["donnees"]
    m = load_macro()
    assert str(m.index[0]) == cfg["debut"] and str(m.index[-1]) == cfg["fin"]
    assert not m.isna().any().any() and (m["ecart"] > 0).all()
    assert len(m) == len(pd.period_range(cfg["debut"], cfg["fin"], freq="M"))


@fhfa
def test_scenarios_bout_en_bout_petit_echantillon():
    """Chaîne complète sur 2 000 tirages : poids, ordre de sévérité, PMMS15 < PMMS30, horizons."""
    from ecl_prepay.market import load_macro
    from ecl_prepay.scenarios.bvar import estimer_bvar as est
    cfg = charger_config("scenarios")
    cfg = {**cfg, "simulation": {**cfg["simulation"], "tirages": 2000}}
    macro = load_macro()
    b = cfg["bvar"]
    m = est(macro, b["variables"], b["retards"], {"lambda": [0.3], "mu": [0.5], "delta": [0.1]},
            exclusion=b["exclusion"], affiner=False)
    e = EcartAR1.estimer(macro["ecart"])
    r = C.construire(m, e, macro, cfg, np.random.default_rng(0))
    q = r.scenarios[r.scenarios["methode"] == "quadrature"]
    assert abs(q.groupby("scenario")["poids"].first().sum() - 1) < 1e-9
    h36 = q[q["h"] == 36].set_index("scenario")
    assert h36.at["adverse", "chomage"] > h36.at["central", "chomage"] > h36.at["favorable", "chomage"]
    assert h36.at["adverse", "hpi"] < h36.at["central", "hpi"] < h36.at["favorable", "hpi"]
    assert (q["pmms15"] < q["pmms30"]).all() and q["h"].max() == cfg["simulation"]["horizon_total"]


def test_sum_of_coefficients_limite_aux_variables_choisies():
    sigma, ybar = np.array([0.2, 0.5, 0.6]), np.array([6.0, 0.3, 5.0])
    Yd_tout, Xd_tout = observations_fictives(sigma, ybar, 2, 0.3, 0.5, 1.0)
    Yd, Xd = observations_fictives(sigma, ybar, 2, 0.3, 0.5, 1.0, soc_masque=[True, False, False])
    assert Yd_tout.shape[0] - Yd.shape[0] == 2                     # deux lignes SOC en moins
    assert np.isfinite(log_vraisemblance_marginale(*matrices_var(np.random.default_rng(0).normal(size=(300, 3)), 2),
                                                   Yd, Xd))


def test_moyenne_du_prior_par_variable_et_choix_par_vraisemblance():
    rng = np.random.default_rng(4)
    T = 2000
    y = np.zeros((T, 2))
    for t in range(1, T):
        y[t] = [y[t - 1, 0] + rng.normal(0, 0.1), 0.5 * y[t - 1, 1] + rng.normal(0, 0.1)]
    d = pd.DataFrame(y, columns=["niveau", "croissance"], index=pd.period_range("1800-01", periods=T, freq="M"))
    m = estimer_bvar(d, ["niveau", "croissance"], 1, {"lambda": [0.01], "mu": [None], "delta": [None]},
                     moyenne={"niveau": 1.0, "croissance": [0.0, 0.5, 1.0]}, affiner=False)
    assert m.hyper["moyenne_croissance"] == 0.5 and m.hyper["moyenne_niveau"] == 1.0
    assert abs(m.B[2, 1] - 0.5) < 0.02                              # prior très serré : coefficient = moyenne choisie


def test_en_niveaux_reconstruit_le_log_des_prix_par_cumul():
    macro = pd.DataFrame({"pmms30": [6.0], "log_hpi": [600.0], "chomage": [4.0]},
                         index=pd.period_range("2026-03", periods=1, freq="M"))
    traj = np.zeros((2, 3, 3))
    traj[:, :, 1] = [[0.5, 0.5, 0.5], [-1.0, 0.0, 1.0]]
    out = C.en_niveaux(traj, ["pmms30", "dlog_hpi", "chomage"], macro)
    np.testing.assert_allclose(out[0, :, 1], [600.5, 601.0, 601.5])
    np.testing.assert_allclose(out[1, :, 1], [599.0, 599.0, 600.0])
    np.testing.assert_allclose(C.en_niveaux(out, C.VARS, macro), out)     # déjà en niveaux : inchangé
