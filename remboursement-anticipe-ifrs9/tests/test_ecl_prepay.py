"""Tests de cohérence du code commun (pytest).

    pytest tests/ -q

Les tests marqués « données » ont besoin de la base de prêts en local (data/raw/) ; ils sont ignorés sinon.
"""
import numpy as np
import pandas as pd
import pytest

import ecl_prepay.models as M
from ecl_prepay.config import DATA_PATH, END_OBS, MARKET_DIR, ROOT
from ecl_prepay.data import yyyymm_to_index
from ecl_prepay.data import cramers_v, horizon_target
from ecl_prepay.ifrs9 import (Scenario, _alpha, etat_actifs, pd_12m_defaut, projeter,
                        simuler_taux_var, staging_indicatif, taux_constants_decales)
from ecl_prepay.models import chimerge, appliquer_coupures, woe_iv, grille_de_score
from ecl_prepay.market import load_market
from ecl_prepay.models import calendar_rates, life_table

donnees = pytest.mark.skipif(not DATA_PATH.exists(), reason="base de prêts absente")


# ------------------------------------------------------------------ survie
def test_life_table_identite_et_cas_simple():
    # 4 prêts : RA au mois 2, défaut au mois 3, censuré au mois 3, censuré au mois 5
    lt = life_table([2, 3, 3, 5], [1, 2, 0, 0])
    assert lt.loc[1, "n_risk"] == 4 and lt.loc[2, "d_ra"] == 1 and lt.loc[3, "d_def"] == 1
    assert lt.loc[2, "h_ra"] == pytest.approx(1 / 4)
    assert lt.loc[3, "h_def"] == pytest.approx(1 / 3)
    # incidence cumulée : CIF_RA + CIF_défaut + S = 1 à chaque date
    assert np.allclose(lt["cif_ra"] + lt["cif_def"] + lt["S"], 1)
    # le Kaplan-Meier naïf ne peut pas être inférieur à l'incidence cumulée
    assert (lt["km_ra"] >= lt["cif_ra"] - 1e-12).all()


def test_life_table_sans_risque_concurrent_egal_km():
    rng = np.random.default_rng(0)
    d = rng.integers(1, 40, 500)
    e = rng.integers(0, 2, 500)            # seulement RA (1) ou censure (0)
    lt = life_table(d, e)
    assert np.allclose(lt["cif_ra"], lt["km_ra"])


def test_horizon_target_exclut_les_censures_precoces():
    df = pd.DataFrame({"duration": [10, 40, 20, 36], "event": [1, 0, 0, 2]})
    h = horizon_target(df, 36)
    assert list(h.index) == [0, 1, 3]                      # le prêt censuré à 20 mois est exclu
    assert h["ra_36"].tolist() == [1, 0, 0] and h["def_36"].tolist() == [0, 0, 1]


def test_horizon_inclusif_et_maturite_connue():
    df = pd.DataFrame({"duration": [36, 36, 37, 36, 20, 10, 36], "event": [1, 2, 1, 0, 0, 4, 3]})
    h = horizon_target(df, 36)
    assert h.index.tolist() == [0, 1, 2, 3, 5, 6]
    assert h["ra_36"].tolist() == [1, 0, 0, 0, 0, 0]
    assert h["def_36"].tolist() == [0, 1, 0, 0, 0, 0]


def test_survie_tronquee_censure_les_evenements_futurs():
    table = life_table([2, 3, 5, 6], [1, 0, 1, 2], max_t=3)
    assert table.loc[3, "d_ra"] == table.loc[3, "d_def"] == 0
    assert table.loc[3, "S"] == 0.75
    assert table.loc[3, "cif_ra"] == 0.25
    assert table.loc[3, "cif_def"] == 0.0


def test_cramers_v_bornes():
    x = pd.Series(["a", "b"] * 50)
    assert cramers_v(x, x) == pytest.approx(1.0)
    assert cramers_v(x, pd.Series(["u"] * 50 + ["v"] * 50)) == pytest.approx(0.0, abs=1e-9)


# ------------------------------------------------------------------ modèles
def test_correction_de_constante_du_sous_echantillonnage():
    rng = np.random.default_rng(1)
    n = 400_000
    x = rng.normal(size=n)
    p = 1 / (1 + np.exp(-(-4.0 + 0.8 * x)))
    y = (rng.random(n) < p).astype(int)
    X = pd.DataFrame({"x": x})
    keep = M.sample_for_fit(y, 0.1, seed=0)
    res = M.fit_logit(X[keep], y[keep], sample_rate=0.1)
    assert res.params_corriges["const"] == pytest.approx(-4.0, abs=0.08)
    assert res.params_corriges["x"] == pytest.approx(0.8, abs=0.05)
    # les probabilités prédites sont calibrées sur la population complète
    assert M.predict_logit(res, X).mean() == pytest.approx(y.mean(), rel=0.05)


def test_variance_groupee_conserve_les_coefficients():
    rng = np.random.default_rng(3)
    x = pd.DataFrame({"x": rng.normal(size=600)})
    y = rng.binomial(1, 0.2, 600)
    simple = M.fit_logit(x, y)
    groupe = M.fit_logit(x, y, groupes=np.repeat(np.arange(100), 6))
    assert groupe.cov_type == "cluster"
    np.testing.assert_allclose(groupe.params_corriges, simple.params_corriges)


def test_taux_de_sous_echantillonnage_invalide():
    for taux in (0.0, -0.1, 1.1):
        with pytest.raises(ValueError):
            M.sample_for_fit(np.array([0, 1]), taux)


def _pret(**kw):
    base = dict(age=36, incitation=0.0, fico=760.0, ltv_courante=70.0, dti=35.0, dti_missing=0, orig_upb=200_000.0,
                orig_term=360, orig_rate=5.0, purpose="P", occupancy="P", channel="R", burnout=0, mois_annee=6,
                n_borrowers=2, first_time_buyer="N", spread_orig=0.2, mois=pd.Period("2026-03", "M"),
                mkt_rate_orig=6.0, chomage=4.3)
    base.update(kw)
    return base


def test_design_colonnes_stables_sur_une_seule_ligne():
    un = pd.DataFrame([_pret()])
    deux = pd.DataFrame([_pret(), _pret(fico=600.0, ltv_courante=120.0, purpose="C", occupancy="I")])
    assert list(M.design_ra(un).columns) == list(M.design_ra(deux).columns)
    assert list(M.design_def(un).columns) == list(M.design_def(deux).columns)
    assert not M.design_ra(deux).isna().any().any() and not M.design_def(deux).isna().any().any()


def test_plancher_incitation():
    a = M.design_ra(pd.DataFrame([_pret(incitation=-1.0)]), verrouillage=False)
    b = M.design_ra(pd.DataFrame([_pret(incitation=-4.0)]), verrouillage=False)
    assert np.allclose(a.to_numpy(), b.to_numpy())          # effet plat sous le plancher (variante d'origine)


def test_verrouillage_sans_plancher():
    """Spécification par défaut (29/11/2026) : l'incitation négative agit jusqu'au plafond du verrou, puis gèle."""
    v = lambda i: M.design_ra(pd.DataFrame([_pret(incitation=i)]))["verrou"].iloc[0]
    assert v(0.5) == 0 and v(-1.0) == pytest.approx(1.0) and v(-3.0) == pytest.approx(3.0)
    assert v(-6.0) == pytest.approx(v(-4.0))


def test_cpr_conserve_l_index():
    s = pd.Series([0.01, 0.02], index=["a", "b"])
    assert list(M.cpr(s).index) == ["a", "b"]
    assert M.cpr(0.01) == pytest.approx(1 - 0.99 ** 12)


# ------------------------------------------------------------------ IFRS 9
def test_alpha_point_in_time():
    k = np.array([1, 36, 54, 72, 100])
    assert np.allclose(_alpha(k, 2.0), [2.0, 2.0, 1.5, 1.0, 1.0])


def _coefs():
    X_ra = M.design_ra(pd.DataFrame([_pret()]))
    X_d = M.design_def(pd.DataFrame([_pret()]), covid=False)
    c_ra = pd.Series(0.0, index=["const"] + list(X_ra.columns)); c_ra["const"] = -4.6; c_ra["inc+"] = 1.0   # 29/11 : spécification à verrouillage (« inc+ » = max(0, incitation))
    c_d = pd.Series(0.0, index=["const"] + list(X_d.columns)); c_d["const"] = -7.5
    return c_ra, c_d


def test_projection_ifrs9_coherente():
    etat = pd.DataFrame([dict(_pret(), loan_id="A", ltv=75.0), dict(_pret(orig_rate=7.0, incitation=1.0), loan_id="B", ltv=75.0)])
    c_ra, c_d = _coefs()
    taux = {"mort30": 6.0, "mort15": 5.5}
    r, prof = projeter(etat, Scenario("central"), c_ra, c_d, taux)
    # le RA réduit la PD lifetime, l'ECL lifetime et la durée de vie
    assert (r["pd_life"] < r["pd_life_sans_ra"]).all()
    assert (r["ecl_life"] < r["ecl_life_sans_ra"]).all()
    assert (r["vie_attendue"] < r["vie_attendue_sans_ra"]).all()
    # ECL 12 mois <= ECL lifetime ; probabilités dans [0, 1] ; RA + défaut <= 1
    assert (r["ecl_12m"] <= r["ecl_life"] + 1e-9).all()
    assert ((r["pd_life"] + r["ra_life"]) <= 1 + 1e-9).all()
    # le prêt B (taux 7 %, dans la monnaie) rembourse plus vite que le prêt A
    assert r.loc[1, "ra_life"] > r.loc[0, "ra_life"]
    # l'écoulement démarre à l'encours total et décroît
    assert prof["ead_vivant"].iloc[0] == pytest.approx(r["encours"].sum(), rel=1e-6)
    assert prof["ead_vivant"].is_monotonic_decreasing


def test_projection_sensible_aux_scenarios():
    etat = pd.DataFrame([dict(_pret(orig_rate=6.5, incitation=0.5), loan_id="A", ltv=75.0)])
    c_ra, c_d = _coefs()
    taux = {"mort30": 6.0, "mort15": 5.5}
    base, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False)
    baisse, _ = projeter(etat, Scenario("b", choc_taux=-1.0), c_ra, c_d, taux, profil=False)
    stress, _ = projeter(etat, Scenario("s", alpha_pd=2.0), c_ra, c_d, taux, profil=False)
    assert baisse["vie_attendue"].iloc[0] < base["vie_attendue"].iloc[0]       # baisse des taux -> plus de RA
    assert baisse["ecl_life"].iloc[0] < base["ecl_life"].iloc[0]
    assert stress["ecl_life"].iloc[0] > base["ecl_life"].iloc[0]               # PD stressée -> ECL plus élevé
    assert base["ecl_life_sans_ra"].iloc[0] == pytest.approx(baisse["ecl_life_sans_ra"].iloc[0])   # sans RA : insensible aux taux


def test_trajectoire_constante_identique_au_taux_constant():
    etat = pd.DataFrame([dict(_pret(orig_rate=6.5, incitation=0.5), loan_id="A", ltv=75.0),
                         dict(_pret(orig_rate=4.0, incitation=-2.0, age=100), loan_id="B", ltv=75.0)])
    c_ra, c_d = _coefs()
    taux = {"mort30": 6.0, "mort15": 5.5}
    a, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False)
    chemin = {"mort30": np.full(360, 6.0), "mort15": np.full(360, 5.5)}
    b, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False, chemin_taux=chemin)
    pd.testing.assert_frame_equal(a, b)
    # une trajectoire de taux qui baisse accélère le RA du prêt A ; le prêt B (4 %) ne passe jamais dans la monnaie
    baisse = {"mort30": np.linspace(6.0, 4.0, 360), "mort15": np.linspace(5.5, 3.5, 360)}
    c, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False, chemin_taux=baisse)
    assert c.loc[0, "vie_attendue"] < a.loc[0, "vie_attendue"]
    assert c.loc[1, "vie_attendue"] == pytest.approx(a.loc[1, "vie_attendue"])


def test_flux_actualises_egaux_a_l_encours_sans_defaut():
    # un prêt remboursé par anticipation l'est au pair : sans défaut, la valeur actuelle des flux attendus,
    # actualisés au taux du contrat, vaut l'encours, quel que soit le RA
    etat = pd.DataFrame([dict(_pret(orig_rate=6.0, incitation=1.0), loan_id="A", ltv=75.0)])
    c_ra, c_d = _coefs()
    c_d["const"] = -60.0
    r, prof = projeter(etat, Scenario("c"), c_ra, c_d, {"mort30": 5.0, "mort15": 4.5})
    df_ = (1 + 6.0 / 1200) ** (-prof.index.to_numpy())
    assert (prof["flux"] * df_).sum() == pytest.approx(r["encours"].iloc[0], rel=1e-9)
    assert (prof["flux_sans_ra"] * df_).sum() == pytest.approx(r["encours"].iloc[0], rel=1e-9)


def test_projection_stock_observe_taux_nul_et_echeance():
    etat = pd.DataFrame([_pret(loan_id="A", orig_term=180, orig_rate=0.0, age=179, encours=800.0)])
    c_ra, c_d = _coefs()
    taux = {"mort30": 6.0, "mort15": 5.0}
    r, prof = projeter(etat, Scenario("central"), c_ra, c_d, taux)
    assert prof.index.tolist() == [1]
    assert r.loc[0, "encours"] == prof.loc[1, "ead_vivant"] == 800.0
    assert pd_12m_defaut(etat, c_d)[0] == pytest.approx(r.loc[0, "pd_12m_sans_ra"])
    assert r.loc[0, "ecl_12m"] == pytest.approx(r.loc[0, "pd_12m"] * 0.10 * 800.0)


def test_projection_probabilites_concurrentes_sous_stress():
    etat = pd.DataFrame([_pret(loan_id="A")])
    c_ra, c_d = _coefs()
    c_ra["const"] = c_d["const"] = 4.0
    r, prof = projeter(etat, Scenario("stress", alpha_pd=2.5), c_ra, c_d, {"mort30": 6.0, "mort15": 5.0})
    assert r.loc[0, "pd_life"] + r.loc[0, "ra_life"] == pytest.approx(1.0)
    assert r.loc[0, "vie_attendue"] == 1.0
    assert (prof.loc[2:, ["pd_m", "ra_m", "flux"]] == 0).all().all()
    assert prof.loc[1, "flux"] > 0


def test_projection_choc_apres_les_mois_deja_connus():
    mkt = load_market()
    date = pd.Period("2026-03", "M")
    chemin = taux_constants_decales(mkt, date)
    assert chemin["mort30"].tolist() == pytest.approx(mkt.loc["2026-02":"2026-03", "mort30"].tolist()
                                                     + [mkt.loc[date, "mort30"]])
    etat = pd.DataFrame([_pret(loan_id="A", orig_rate=7.0)])
    c_ra, c_d = _coefs()
    commun = dict(mkt_rate0={}, chemin_taux=chemin, mois_taux_connus=2, horizon_max=3)
    _, base = projeter(etat, Scenario("central"), c_ra, c_d, **commun)
    _, stress = projeter(etat, Scenario("baisse", choc_taux=-1.0), c_ra, c_d, **commun)
    pd.testing.assert_frame_equal(base.loc[:2], stress.loc[:2])
    assert stress.loc[3, "ra_m"] > base.loc[3, "ra_m"]


def test_simulation_var_forme_et_decalage():
    mkt = load_market()
    ch, info = simuler_taux_var(mkt, fin="2026-03", n_chemins=50, horizon=120, retour=(36, 72), seed=0)
    assert ch["mort30"].shape == (50, 120)
    # les deux premiers mois sont des taux déjà observés (décalage de l'incitation)
    assert np.allclose(ch["mort30"][:, :2], mkt.loc["2026-02":"2026-03", "mort30"].to_numpy())
    # après le retour à la moyenne, toutes les trajectoires sont au niveau de long terme
    assert np.allclose(ch["mort30"][:, -1], info["niveau_long"]["mort30"])
    assert (ch["mort15"] <= ch["mort30"] + 1e-12).all()


# ------------------------------------------------------------------ scoring
def test_chimerge_retrouve_une_rupture():
    rng = np.random.default_rng(0)
    x = pd.Series(rng.uniform(0, 100, 20_000))
    y = pd.Series((rng.random(20_000) < np.where(x > 60, 0.20, 0.05)).astype(int))
    c = chimerge(x, y, max_classes=6)
    assert any(abs(v - 60) < 3 for v in c)                 # la vraie rupture est trouvée
    cl = appliquer_coupures(x, c)
    t, iv = woe_iv(cl, y)
    assert iv > 0.1 and t["effectif"].sum() == 20_000


def test_grille_de_score_sur_1000_points():
    coefs = pd.Series({"a = 2": 1.0, "a = 3": 2.0, "b = oui": -0.5})
    g = grille_de_score(coefs, {"a": ["a = 1", "a = 2", "a = 3"], "b": ["b = non", "b = oui"]})
    meilleur = g.groupby("variable")["points"].max().sum()
    assert meilleur == 1000
    pts = g.set_index("modalite")["points"]
    assert pts["a = 1"] > pts["a = 2"] > pts["a = 3"] == 0      # risque croissant -> moins de points
    assert pts["b = oui"] > pts["b = non"]


def test_woe_normalise_le_lissage_sur_toutes_les_classes():
    classe = pd.Series(["a", "a", "a", "b", "b", "c"])
    y = pd.Series([0, 0, 1, 0, 1, 0])
    t, iv = woe_iv(classe, y)
    bons = (np.array([2, 1, 1]) + 0.5) / (4 + 3 * 0.5)
    mauvais = (np.array([1, 1, 0]) + 0.5) / (2 + 3 * 0.5)
    np.testing.assert_allclose(t["woe"], np.log(bons / mauvais))
    assert iv == pytest.approx(((bons - mauvais) * np.log(bons / mauvais)).sum())


def test_arrondis_de_la_grille_totalisent_exactement_1000():
    b = pd.Series({"a = 2": 1.0, "b = 2": 1.0, "c = 2": 1.0})
    variables = {v: [f"{v} = 1", f"{v} = 2"] for v in "abc"}
    grille = grille_de_score(b, variables)
    assert grille.groupby("variable")["points"].max().sum() == 1000


# ------------------------------------------------------------------ marché
def test_marche_complet_sur_la_periode():
    mkt = load_market()
    m = mkt.loc["2010-01":"2026-03", ["mort30", "mort15", "t10", "t2"]]
    assert not m.isna().any().any()
    assert (m["mort30"] > m["mort15"]).mean() > 0.99
    assert 2.5 < mkt["mort30"].min() < 3.0 and 7.0 < mkt["mort30"].max() < 8.0


# ------------------------------------------------------------------ données réelles
@donnees
def test_base_et_panel():
    from ecl_prepay.data import load_loans, features, POST_EVENT_COLS
    from ecl_prepay.data import loan_month_panel
    df = load_loans()
    assert df["loan_id"].is_unique and (df["duration"] >= 1).all()
    # durée = écart de dates + 1, pour les événements comme pour les censurés
    fin = df["event_month"].fillna(END_OBS).astype(int)
    assert ((yyyymm_to_index(fin) - yyyymm_to_index(df["first_pay"]) + 1) == df["duration"]).all()
    # aucune variable mesurée à l'événement dans les variables explicatives
    assert not set(features(df).columns) & set(POST_EVENT_COLS)

    ech = df.sample(3000, random_state=0)
    p = loan_month_panel(ech, load_market(), n=None)
    assert len(p) == int(ech["duration"].sum())                     # une ligne par mois de présence
    assert p["ra"].sum() == (ech["event"] == 1).sum() and p["defaut"].sum() == (ech["event"] == 2).sum()
    dernier = p.groupby("loan_id").tail(1)
    assert (p["ra"].sum() == dernier["ra"].sum())                   # l'événement est toujours sur le dernier mois
    assert (p["burnout"] >= 0).all() and (p.groupby("loan_id")["burnout"].first() == 0).all()
    assert p[["incitation", "mkt_rate", "solde_theorique"]].notna().all().all()
    # le taux de RA calendaire du panel est cohérent avec calendar_rates
    cal = calendar_rates(ech)
    assert int(cal["d_ra"].sum()) == int((ech["event"] == 1).sum())


@donnees
def test_etat_actifs_exclut_les_sorties_du_mois_d_arrete():
    from ecl_prepay.data import load_loans
    from ecl_prepay.market import add_origination_spread

    mkt = load_market()
    df = load_loans()
    actifs = df.loc[df["event"].eq(0) & df["ltv"].notna()].head(20)
    sortis = df.loc[df["event_month"].eq(END_OBS) & df["ltv"].notna()].head(20)
    etat = etat_actifs(add_origination_spread(pd.concat([actifs, sortis]), mkt), mkt)
    assert etat["loan_id"].tolist() == actifs["loan_id"].tolist()
    assert etat["encours"].tolist() == actifs["upb_final"].tolist()


@donnees
def test_indice_immobilier_disponible_avant_le_mois_de_risque():
    from ecl_prepay.data import load_loans
    from ecl_prepay.data import HPI_LAG, loan_month_panel

    mkt = load_market()
    df = load_loans().head(10)
    panel = loan_month_panel(df, mkt, n=None)
    premier = panel.iloc[0]
    pret = df.iloc[0]
    origine = pd.Period(year=pret["first_pay"] // 100, month=pret["first_pay"] % 100, freq="M") - 3
    attendu = pret["ltv"] * mkt.loc[origine, "prix_immo"] / mkt.loc[premier["mois"] - HPI_LAG, "prix_immo"]
    assert premier["ltv_courante"] == pytest.approx(attendu)


# ------------------------------------------------------------------ robustesse (notebooks 17 et 18)
def test_plafond_d_anciennete_gele_le_hasard():
    vieux, tres_vieux = pd.DataFrame([_pret(age=130)]), pd.DataFrame([_pret(age=200)])
    ages = lambda X: X.filter(regex=r"^age").to_numpy()
    assert np.allclose(ages(M.design_ra(vieux)), ages(M.design_ra(tres_vieux)))
    assert not np.allclose(ages(M.design_ra(vieux, age_max=240)), ages(M.design_ra(tres_vieux, age_max=240)))
    assert np.allclose(M.design_def(pd.DataFrame([_pret(age=160)])).to_numpy(), M.design_def(pd.DataFrame([_pret(age=190)])).to_numpy())


def test_projection_plafond_par_defaut_inchange():
    etat = pd.DataFrame([dict(_pret(age=100), loan_id="A", ltv=75.0)])
    c_ra, c_d = _coefs()
    c_ra["age_>60"] = -0.01
    taux = {"mort30": 6.0, "mort15": 5.5}
    r0, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False)
    r1, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False, age_max_ra=M.AGE_MAX_RA, age_max_def=M.AGE_MAX_DEF)
    r2, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False, age_max_ra=360)
    pd.testing.assert_frame_equal(r0, r1)
    assert r2.loc[0, "ra_life"] < r0.loc[0, "ra_life"]          # pente négative prolongée : moins de RA


def test_staging_seuil_monotone():
    etat = pd.DataFrame([dict(_pret(ltv_courante=x, age=24), loan_id=str(i), ltv=70.0, dlq_final="0")
                         for i, x in enumerate([40.0, 70.0, 95.0, 110.0, 130.0])])
    _, c_d = _coefs()
    c_d["ltvc_ltvc>100"], c_d["ltvc_ltvc90-100"] = 1.5, 0.8
    parts = [staging_indicatif(etat, c_d, seuil=s)["stage"].eq(2).sum() for s in (1.1, 1.5, 3.0, np.inf)]
    assert parts == sorted(parts, reverse=True) and parts[-1] == 0
    assert staging_indicatif(etat, c_d, seuil=np.inf, seuil_absolu=0.0)["stage"].eq(2).all()
    assert staging_indicatif(etat, c_d, alpha=3.0)["stage"].eq(2).sum() >= parts[1]


def test_indice_par_etat_interpole_et_complet():
    from ecl_prepay.market import load_hpi_etats
    g = load_hpi_etats()
    assert g.shape[1] >= 51 and not g.loc[2010 * 12 + 1:2026 * 12 + 3].isna().any().any()
    h = pd.read_csv(MARKET_DIR / "fhfa" / "hpi_at_state.csv", names=["state", "year", "quarter", "hpi"])
    ligne = h[(h["state"] == "CA") & (h["year"] == 2015) & (h["quarter"] == 2)].iloc[0]
    assert g.at[2015 * 12 + 5, "CA"] == pytest.approx(ligne["hpi"])          # mois central du trimestre


@donnees
def test_panel_par_etat_retombe_sur_le_national():
    from ecl_prepay.data import load_loans
    from ecl_prepay.market import load_hpi_etats
    from ecl_prepay.data import loan_month_panel

    mkt = load_market()
    df = load_loans().head(200)
    nat = loan_month_panel(df, mkt, n=None)
    vide = load_hpi_etats().iloc[:, :0]                 # aucun État disponible -> indice national
    assert np.allclose(loan_month_panel(df, mkt, n=None, hpi_etats=vide)["ltv_courante"], nat["ltv_courante"], equal_nan=True)
    geo = loan_month_panel(df, mkt, n=None, hpi_etats=load_hpi_etats())
    assert geo["ltv_courante"].notna().mean() >= nat["ltv_courante"].notna().mean()
    assert not np.allclose(geo["ltv_courante"], nat["ltv_courante"], equal_nan=True)


def test_horizon_par_pret_identique_a_l_horizon_commun():
    etat = pd.DataFrame([dict(_pret(), loan_id="A", ltv=75.0), dict(_pret(age=60), loan_id="B", ltv=75.0)])
    c_ra, c_d = _coefs()
    taux = {"mort30": 6.0, "mort15": 5.5}
    r0, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False, horizon_max=24)
    r1, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False, horizon_max=np.array([24, 24]))
    r2, _ = projeter(etat, Scenario("c"), c_ra, c_d, taux, profil=False, horizon_max=np.array([24, 12]))
    pd.testing.assert_frame_equal(r0, r1)
    assert r2.loc[0, "ecl_life"] == pytest.approx(r0.loc[0, "ecl_life"])
    assert r2.loc[1, "ecl_life"] < r0.loc[1, "ecl_life"] and r2.loc[1, "vie_contractuelle"] == 12


def test_pd_12_mois_suit_la_trajectoire_de_prix():
    etat = pd.DataFrame([dict(_pret(ltv_courante=95.0), loan_id="A", ltv=80.0)])
    _, c_d = _coefs()
    c_d["ltvc_ltvc>100"], c_d["ltvc_ltvc90-100"] = 1.5, 0.8
    base = pd_12m_defaut(etat, c_d)
    assert pd_12m_defaut(etat, c_d, prix_immo_choc=0.0, prix_immo_annuel=0.0) == pytest.approx(base)
    assert pd_12m_defaut(etat, c_d, prix_immo_choc=-0.15)[0] > base[0]
    assert pd_12m_defaut(etat, c_d, ltv_orig=True, prix_immo_choc=-0.15) == pytest.approx(pd_12m_defaut(etat, c_d, ltv_orig=True))


def test_solde_restant_plancher_et_monotone():
    jeune, vieux, echu = (pd.DataFrame([_pret(age=a, orig_term=180)]) for a in (12, 150, 180))
    v = [M.design_ra(x)["log_solde_restant"].iloc[0] for x in (jeune, vieux, echu)]
    assert v[0] > v[1] >= v[2] == pytest.approx(np.log(M.SOLDE_PLANCHER))
    assert M.design_ra(pd.DataFrame([_pret(age=1)]))["log_solde_restant"].iloc[0] == pytest.approx(0.0)


def test_incidence_cumulee_12_mois():
    """Sans défaut, l'incidence cumulée du RA vaut 1 - Π(1 - h) ; le défaut la réduit."""
    from ecl_prepay.models import incidence_cumulee
    h = np.full(24, 0.01)
    g = np.repeat(["a", "b"], 12)
    sans = incidence_cumulee(h, np.zeros(24), g)
    assert np.allclose(sans.to_numpy(), 1 - 0.99 ** 12)
    avec = incidence_cumulee(h, np.full(24, 0.005), g)
    assert (avec < sans).all() and (avec > 0).all()


def test_lgd_nette_assurance_hypothecaire():
    """L'assurance réduit la LGD tant que la LTV amortie dépasse 78 %, jamais sous le plancher."""
    from ecl_prepay.ifrs9 import lgd_nette_mi
    brute = np.array([0.30, 0.30, 0.30, 0.12])
    nette = lgd_nette_mi(brute, mi_pct=np.array([25, 25, 0, 30]), ltv_amortie=np.array([90, 70, 90, 95]))
    assert np.allclose(nette, [0.05, 0.30, 0.30, 0.05])


def test_plancher_incitation_fixe_par_les_donnees():
    """Plancher -1 : spécification d'origine. Plancher plus bas : nœuds négatifs, retrouvés depuis les coefficients."""
    assert M.inc_knots(-1.0) == M.INC_KNOTS
    assert M.inc_knots(-3.0) == (-2.0, -1.0) + M.INC_KNOTS
    assert M.plancher_donnees([-5.0] * 10 + [0.0] * 290) == -4.0
    assert M.plancher_donnees(np.linspace(-1.1, 2, 300)) == -1.0
    for plancher in (-1.0, -2.0, -3.0, -4.0):
        X = M.design_ra(pd.DataFrame([_pret(incitation=-2.5)]), inc_floor=plancher, verrouillage=False)
        coefs = pd.Series(0.0, index=["const"] + list(X.columns))
        assert M.plancher_depuis_coefs(coefs) == plancher


def test_bai_perron_retrouve_deux_ruptures():
    """Série à trois régimes de moyenne : la programmation dynamique retrouve les dates, le LWZ choisit m = 2."""
    from ecl_prepay.models import bai_perron, sup_wald
    rng = np.random.default_rng(3)
    y = np.r_[np.zeros(60), np.full(50, 3.0), np.full(70, 1.0)] + rng.normal(0, 0.5, 180)
    bp = bai_perron(y, m_max=4, h=12)
    assert bp["m_lwz"] == 2
    assert bp["table"].loc[2, "dates"] == [59, 109]
    sw = sup_wald(y)
    assert sw["rejet_1pct"]
    # sans rupture, pas de rejet à 1 %
    assert not sup_wald(rng.normal(0, 1, 180))["rejet_1pct"]


def test_chow_wald_detecte_une_rupture_de_pente():
    """Logit avec une pente qui change après la date de rupture : le Wald rejette ; sans rupture, non."""
    import statsmodels.api as sm
    from ecl_prepay.models import chow_wald
    rng = np.random.default_rng(4)
    n = 20_000
    x = rng.normal(size=n)
    d = (np.arange(n) >= n // 2).astype(float)
    for pente2, rejet in ((1.5, True), (0.5, False)):
        y = rng.random(n) < 1 / (1 + np.exp(-(-1 + 0.5 * x + (pente2 - 0.5) * x * d)))
        X = pd.DataFrame({"x": x, "d": d, "x_d": x * d})
        res = sm.Logit(y.astype(float), sm.add_constant(X)).fit(disp=0)
        assert (chow_wald(res, ["d", "x_d"])["p"] < 0.01) == rejet


def test_ruptures_multiples_bosse_temporaire():
    """Une bosse temporaire (hausse puis retour) : UDmax rejette, la DP date les deux ruptures."""
    from ecl_prepay.models import test_ruptures_multiples
    rng = np.random.default_rng(5)
    y = np.r_[np.zeros(100), np.full(15, 2.5), np.zeros(65)] + rng.normal(0, 1, 180)
    t = test_ruptures_multiples(y, m_max=3, h=12, n_sim=150)
    assert t.attrs["UDmax"]["p-valeur"] < 0.01
    assert abs(t.loc[2, "dates"][0] - 99) <= 2 and abs(t.loc[2, "dates"][1] - 114) <= 2


# ------------------------------------------------------------------ LGD structurelle (V7, 29/11/2026)
def test_lgd_structurelle_calage_litterature():
    from ecl_prepay.ifrs9.lgd import lgd_structurelle
    sans_delai = lambda ltv: float(lgd_structurelle(ltv, 6.0, frais=0.10, decote=0.23, delai_mois=0, plancher=0.10))
    assert sans_delai(85) == pytest.approx(1.10 - 0.77 / 0.85, abs=1e-9)      # ≈ 19 % : avant crise
    assert 0.38 < sans_delai(110) < 0.42                                       # ≈ 40 % : pic de crise
    assert sans_delai(40) == pytest.approx(0.10)                               # plancher
    assert sans_delai(400) == pytest.approx(1.10 - 0.77 / 4.0)
    avec = float(lgd_structurelle(85, 6.0, frais=0.10, decote=0.23, delai_mois=19, plancher=0.10))
    assert avec > sans_delai(85)                                               # le délai coûte
    assert float(lgd_structurelle(1e4, 6.0)) <= 1.0


def test_lgd_structurelle_lit_la_config():
    from ecl_prepay.config import charger_config
    from ecl_prepay.ifrs9.lgd import LGD_DECOTE, LGD_DELAI, LGD_FRAIS
    c = charger_config("ifrs9")["lgd"]
    assert (LGD_FRAIS, LGD_DECOTE, LGD_DELAI) == (c["frais"], c["decote"], c["delai_mois"])


# ------------------------------------------------------------------ ajustement chômage (option C, 29/11/2026)
def test_ajustement_chomage():
    from ecl_prepay.ifrs9.ajustements import facteur_chomage, hasard_defaut_ajuste
    assert float(facteur_chomage(4.3, 1.15, 4.3)) == pytest.approx(1.0)
    assert float(facteur_chomage(5.3, 1.15, 4.3)) == pytest.approx(1.15)
    assert float(facteur_chomage(7.8, 1.15, 4.3)) == pytest.approx(1.15 ** 3.5)
    assert float(facteur_chomage(3.3, 1.15, 4.3)) == pytest.approx(1 / 1.15)          # symétrique
    assert float(hasard_defaut_ajuste(0.9, 20.0, 1.15, 4.3)) == 1.0                    # borné
    assert float(facteur_chomage(5.3)) == pytest.approx(1.15)                          # lit la config
