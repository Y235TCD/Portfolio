"""Tests de l'étude des régimes de taux (ecl_prepay.market.regimes)."""
import numpy as np
import pandas as pd
import pytest

from ecl_prepay.market.regimes import (cycles, incitation_a_l_arrete, part_dans_la_monnaie, position_portefeuille,
                                       regimes_markov)


def _serie(valeurs, debut="2000-01"):
    return pd.Series(valeurs, index=pd.period_range(debut, periods=len(valeurs), freq="M"), dtype=float)


def test_cycles_zigzag_synthetique():
    # 5 → 8 (hausse de 3), 8 → 6 (baisse de 2), 6 → 6.5 (bruit sous le seuil, non confirmé)
    v = [5, 6, 7, 8, 7.5, 7, 6, 6.2, 6.5]
    c = cycles(_serie(v), seuil=1.0)
    assert list(c["sens"][:2]) == ["hausse", "baisse"]
    assert c.loc[0, "amplitude"] == pytest.approx(3.0) and c.loc[0, "duree_mois"] == 3
    assert c.loc[1, "amplitude"] == pytest.approx(-2.0)
    assert c.loc[0, "complete"] and not c["complete"].iloc[-1]


def test_cycles_sans_mouvement_suffisant():
    assert cycles(_serie([5, 5.3, 5.1, 5.4]), seuil=1.0).empty


def test_markov_reproductible_et_probas():
    rng = np.random.default_rng(0)
    dy = np.r_[rng.normal(0, 0.05, 120), rng.normal(0, 0.3, 60), rng.normal(0, 0.05, 120)]
    dy = _serie(dy, "1995-01")
    tab1, pr1, bic1, _ = regimes_markov(dy, 2, graine=11, essais=3)
    tab2, pr2, bic2, _ = regimes_markov(dy, 2, graine=11, essais=3)
    assert bic1 == pytest.approx(bic2)
    np.testing.assert_allclose(pr1.sum(1), 1, atol=1e-8)
    assert tab1["ecart_type_pt_mois"].is_monotonic_increasing
    assert tab1["ecart_type_pt_mois"].iloc[1] > 3 * tab1["ecart_type_pt_mois"].iloc[0]
    # le régime agité est bien repéré au milieu de l'échantillon
    assert pr1["regime_2"].iloc[130:170].mean() > 0.8 and pr1["regime_2"].iloc[:100].mean() < 0.2


@pytest.fixture
def jouet():
    marche = pd.DataFrame({"pmms30": 5.0, "pmms15": 4.5},
                          index=pd.period_range("2019-01", "2020-12", freq="M"))
    prets = pd.DataFrame({
        "loan_id": ["a", "b", "c", "d"],
        "first_pay": [201901, 201901, 202001, 201901],
        "event_month": [np.nan, 202006, np.nan, np.nan],
        "event": [0, 1, 0, 0],
        "orig_rate": [6.0, 5.2, 3.9, 5.5],
        "orig_term": [360, 360, 360, 180],
        "orig_upb": [100.0, 300.0, 200.0, 400.0],
        "upb_final": [90.0, 0.0, 190.0, 350.0],
        "vintage": [2019, 2019, 2020, 2019],
    })
    return prets, marche


def test_position_portefeuille_parts_exactes(jouet):
    prets, marche = jouet
    groupes = {"15 ans et moins": [0, 180], "21 à 30 ans": [241, 999]}
    pos = position_portefeuille(prets, marche, "2019-06", 202012, 2, groupes, [0.5, -1])
    p30 = pos[(pos["groupe"] == "21 à 30 ans") & (pos["ponderation"] == "montant")].set_index("mois")
    # 2019-06 : a (6.0) et b (5.2) en portefeuille ; seul a dépasse 5.0 + 0.5
    assert p30.at[pd.Period("2019-06", "M"), "encours"] == 400
    assert p30.at[pd.Period("2019-06", "M"), "part_incitation_sup_+0.5"] == pytest.approx(100 / 400)
    # 2020-06 : a, b (sort ce mois-là, inclus) et c ; c (3.9) est sous 5.0 − 1
    assert p30.at[pd.Period("2020-06", "M"), "encours"] == 600
    assert p30.at[pd.Period("2020-06", "M"), "part_incitation_inf_-1"] == pytest.approx(200 / 600)
    # 2020-07 : b est sorti
    assert p30.at[pd.Period("2020-07", "M"), "encours"] == 300
    assert p30.at[pd.Period("2020-07", "M"), "taux_moyen_stock"] == pytest.approx((6.0 * 100 + 3.9 * 200) / 300)
    p15 = pos[(pos["groupe"] == "15 ans et moins") & (pos["ponderation"] == "nombre")]
    assert (p15["pmms_reference"] == 4.5).all() and (p15["part_incitation_sup_+0.5"] == 1).all()


def test_incitation_et_part_dans_la_monnaie(jouet):
    prets, marche = jouet
    actifs = incitation_a_l_arrete(prets, marche, 202012, 2)
    assert set(actifs["loan_id"]) == {"a", "c", "d"}
    assert actifs.set_index("loan_id").at["d", "incitation"] == pytest.approx(1.0)   # 5.5 − PMMS15 4.5
    courbe = part_dans_la_monnaie(actifs, np.array([5.0, 3.0]), 0.5, 0.5)
    # PMMS30 5.0 : a (6.0 > 5.5) et d (5.5 > 5.0) → (90 + 350) / 630
    assert courbe["part"].iloc[0] == pytest.approx(440 / 630)
    assert courbe["part"].iloc[1] == pytest.approx(1.0)


# ── Corrélations selon le régime et variations du PMMS (29/11/2026) ──────────────────────────────────────────────
from ecl_prepay.market.regimes import (_blocs, bilan_episodes, correlation_ponderee, correlations_par_regime,
                                       quantiles_variations, taux_selon_chomage)


def test_correlation_ponderee():
    rng = np.random.default_rng(1)
    x, y = rng.normal(size=200), rng.normal(size=200)
    assert correlation_ponderee(x, y) == pytest.approx(np.corrcoef(x, y)[0, 1])
    # poids nuls hors d'un sous-échantillon = corrélation sur ce sous-échantillon
    w = np.r_[np.ones(100), np.zeros(100)]
    assert correlation_ponderee(x, y, w) == pytest.approx(np.corrcoef(x[:100], y[:100])[0, 1])


def test_blocs_bootstrap():
    i = _blocs(50, 12, np.random.default_rng(0))
    assert len(i) == 50 and i.min() >= 0 and i.max() < 50
    assert all((i[k + 1] - i[k]) % 50 == 1 for k in range(11))   # le premier bloc est contigu


def _macro_jouet(n=120):
    rng = np.random.default_rng(3)
    idx = pd.period_range("2000-01", periods=n, freq="M")
    chom = 5 + np.cumsum(rng.normal(0, 0.1, n))
    return pd.DataFrame({"pmms30": 6 - 0.8 * (chom - 5) + rng.normal(0, 0.05, n), "chomage": chom,
                         "log_hpi": 100 * np.log(200) + np.cumsum(rng.normal(0.3, 0.5, n))}, index=idx)


def test_correlations_par_regime_signe_et_intervalle():
    m = _macro_jouet()
    p = pd.Series(0.5, index=m.index)
    c = correlations_par_regime(m, p, [12], bloc=12, tirages=200, graine=0)
    r = c[(c["decoupage"] == "ensemble") & (c["paire"] == "pmms30–chomage")].iloc[0]
    assert r["correlation"] < -0.9 and r["ic90_bas"] <= r["correlation"] <= r["ic90_haut"]
    # poids égaux à 0,5 : calme et agité donnent la même corrélation que l'ensemble
    assert c.groupby("paire")["correlation"].nunique().eq(1).all()


def test_bilan_episodes():
    m = _macro_jouet()
    e = bilan_episodes(m, {"test": ["2001-01", "2001-12"]}).iloc[0]
    assert e["duree_mois"] == 12
    assert e["chomage_pt"] == pytest.approx(m.at[pd.Period("2001-12", "M"), "chomage"] - m.at[pd.Period("2000-12", "M"), "chomage"])


def test_taux_selon_chomage_et_quantiles():
    t = taux_selon_chomage(np.array([0.5, -0.2, -0.4, -1.0]), np.array([-0.5, 0.5, 0.8, 2.0]), [0.0, 1.0])
    assert list(t["part"]) == [0.25, 0.5, 0.25]
    assert t["dpmms_moyenne"].iloc[1] == pytest.approx(-0.3) and t["part_baisse_taux"].iloc[2] == 1
    s = _serie([5, 5, 7.5, 7.5, 5])                     # Δ sur 2 mois : +2,5 ; +2,5 ; −2,5
    q = quantiles_variations(s, 2, [0.5], [-2, 2])
    assert q["n_mois"] == 3 and q["freq_+2pt"] == pytest.approx(2 / 3) and q["freq_-2pt"] == pytest.approx(1 / 3)


def test_markov_ecarte_les_solutions_degenerees():
    # série avec quelques mois exactement constants : une solution à variance nulle serait la plus vraisemblable
    rng = np.random.default_rng(5)
    dy = _serie(np.r_[rng.normal(0, 0.1, 150), np.zeros(4), rng.normal(0, 0.3, 80)], "1995-01")
    tab, _, _, _ = regimes_markov(dy, 3, graine=1, essais=8)
    assert tab["ecart_type_pt_mois"].min() >= 0.1 * dy.std(ddof=0)


# ── PMMS de même durée (29/11/2026) ──────────────────────────────────────────────────────────────────────────────
from ecl_prepay.market.incitation import pmms_de_meme_duree, poids_30_ans, poids_implicite


def test_poids_30_ans_noeuds():
    n = ([180, 240, 360], [0.0, 0.66, 1.0])
    np.testing.assert_allclose(poids_30_ans([120, 180, 210, 240, 300, 360, 480], n), [0, 0, 0.33, 0.66, 0.83, 1, 1])
    assert pmms_de_meme_duree(240, 5.0, 6.0, n) == pytest.approx(5.66)


def test_poids_30_ans_suit_la_config():
    from ecl_prepay.config import charger_config
    c = charger_config("donnees")["pmms_de_meme_duree"]
    np.testing.assert_allclose(poids_30_ans(c["noeuds_mois"]), c["poids_30_ans"])


def test_poids_implicite_retrouve_le_poids_simule():
    rng = np.random.default_rng(2)
    mois = pd.period_range("2010-01", "2019-12", freq="M")
    p30 = 4 + rng.normal(0, 0.5, len(mois)).cumsum() * 0.1
    ecart = 0.4 + rng.uniform(0, 0.6, len(mois))
    marche = pd.DataFrame({"pmms30": p30, "pmms15": p30 - ecart}, index=mois)
    n = 6000
    i = rng.integers(3, len(mois), n)
    terme = rng.choice([180, 240, 360], n)
    w = np.select([terme == 180, terme == 240], [0.0, 0.7], 1.0)
    fico = rng.normal(750, 30, n)
    prets = pd.DataFrame({"first_pay": [int(m.strftime("%Y%m")) for m in mois[i]], "orig_term": terme,
                          "orig_rate": marche["pmms15"].to_numpy()[i - 3] + w * ecart[i - 3] + 0.3 - 0.002 * (fico - 750)
                          + rng.normal(0, 0.05, n),
                          "fico": fico, "ltv": rng.uniform(50, 95, n), "dti": rng.uniform(20, 45, n),
                          "orig_upb": rng.uniform(1e5, 4e5, n), "purpose": rng.choice(list("CNP"), n),
                          "vintage": mois[i].year})
    r = poids_implicite(prets, marche, 3).set_index("terme_mois")
    assert r.at[240, "poids_implicite_profil_egal"] == pytest.approx(0.7, abs=0.05)
    assert r.at[180, "poids_implicite_profil_egal"] == 0 and r.at[360, "poids_implicite_profil_egal"] == 1
