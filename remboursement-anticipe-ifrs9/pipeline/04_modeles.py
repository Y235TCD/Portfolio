# Modifications 29/11/2026 (2) : option C : modèle de défaut livré estimé sans les mois de report (config
#   defaut.exclure_mois_reports) ; la version avec indicatrice est gardée en challenger (defaut_indicatrice_coefficients.csv).
# Modifications 29/11/2026 : annexe 2020–2021 (vague de refinancement et reports d'échéances du CARES Act) :
#   écart RA par classe d'incitation, défauts par mois, AUC de la PD par année, sensibilité du modèle livré à
#   l'exclusion des mois de report (défaut) et des années 2020–2021 (RA), y compris sous un choc de −2 pt.
"""Étape 4 du pipeline : modèles de remboursement anticipé (RA) et de défaut, validation hors période.

    python pipeline/04_modeles.py
    ECL_MODELES_PRETS=30000 python pipeline/04_modeles.py     # essai rapide sur un petit échantillon

Entrées  : base de prêts, data/external/fred/ (PMMS 15 et 30 ans, FHFA désaisonnalisé, chômage), config/modeles.yaml
Sorties  : outputs/modeles/
             ra_valide_coefficients.csv       logit RA estimé 2010–2019 (preuve hors période), erreurs-types prêt
                                              et prêt × mois
             ra_plancher_coefficients.csv     challenger : incitation planchée à −1 (spécification d'origine)
             defaut_valide_coefficients.csv   logit défaut V8 estimé 2010–2019
             defaut_spread_seul_coefficients.csv  challenger V8 : sans le PMMS à l'octroi
             ra_livre_coefficients.csv        modèle livré pour l'ECL, ré-estimé 2010–2026 (même spécification)
             defaut_livre_coefficients.csv    (mois de report exclus, option C ; challenger : defaut_indicatrice_coefficients.csv)
             validation_annuelle.csv          PP12 et PD12 observées / prédites par année, test de Jeffreys
             validation_synthese.csv          estimation 2011–2019 contre test 2020–2025 : écart, AUC, log-loss
             ra_par_incitation_test.csv       PP12 observée / prédite par classe d'incitation, 2023–2025
             resume_modeles.json
             annexe_2020_2021_*.csv           annexe sur 2020–2021 : RA par incitation, défauts par mois, AUC de la PD,
                                              sensibilité du modèle livré (reports exclus, 2020–2021 exclus)
           outputs/figures/modeles_validation.png, modeles_verrouillage.png, modeles_annexe_2020_2021.png

Choix figés : estimation 2010–2019, test 2020–2025 sur des prêts jamais vus à l'estimation ; le modèle livré peut être
ré-estimé jusqu'à l'arrêté, la preuve hors période reste celle du modèle validé. PD sans taux courant (V8).
"""
from __future__ import annotations

import json
import os
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ecl_prepay.config import END_OBS, ROOT, charger_config  # noqa: E402
from ecl_prepay.market import load_market  # noqa: E402
from ecl_prepay.models import design_def, design_ra, noeuds_verrou_donnees  # noqa: E402
from ecl_prepay.models import estimation as E  # noqa: E402

SORTIES = ROOT / "outputs" / "modeles"
CLASSES_INC = ([-np.inf, -2, -1, 0, 0.5, np.inf], ["< −2", "−2 à −1", "−1 à 0", "0 à 0,5", "> 0,5"])


def _fr(x: float, d: int) -> str:
    return f"{x:.{d}f}".replace(".", ",").replace("-", "−")


def _pct(x: float, d: int = 0) -> str:
    return f"{100 * x:.{d}f} %".replace(".", ",")


def _ajuster(pan, design, y_col, garde_col, taux, nom):
    g = pan[pan[garde_col]]
    X = design(g)
    coefs, tab = E.estimer(X, g[y_col], taux, g["loan_id"].to_numpy(), g["cal"].to_numpy())
    n_ev, n_l = f"{int(g[y_col].sum()):,}".replace(",", " "), f"{len(g):,}".replace(",", " ")
    print(f"  {nom} : {n_ev} événements, {n_l} lignes, {len(coefs) - 1} variables")
    return coefs, tab


def _synthese(c: pd.DataFrame, col_p: str, col_o: str) -> pd.Series:
    from sklearn.metrics import log_loss, roc_auc_score
    p = np.clip(c[col_p].to_numpy(), 1e-6, 1 - 1e-6)
    o = c[col_o].to_numpy()
    return pd.Series({"prets_annees": len(c), "observe": o.mean(), "predit": p.mean(), "ecart_pts": 100 * (p.mean() - o.mean()),
                      "auc": roc_auc_score(o, p) if 0 < o.sum() < len(o) else np.nan, "log_loss": log_loss(o, p, labels=[0, 1])})


def figures(an, coh, cfg_e, coefs_v, coefs_p, coefs_l, inc_tab, resume, retenu):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as mtick
    import seaborn as sns
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    set_style()
    BLEU, ORANGE, GRIS = "#2a78d6", "#eb6834", INK_2
    FEUX = {"vert": "#1baf7a", "orange": "#eda100", "rouge": "#e34948"}
    pct = mtick.PercentFormatter(1, decimals=0)
    t0, t1 = cfg_e["annees_test"]

    # ── 1. Validation hors période : PP12 et PD12 par année, calibration par décile sur le test ────────────────
    fig, axes = plt.subplots(2, 2, figsize=(14.5, 9.2), gridspec_kw={"width_ratios": [1.7, 1]})
    for i, (cible, obs, titre) in enumerate([("pp12", "obs_ra", "remboursement anticipé à 12 mois (PP12)"),
                                             ("pd12", "obs_def", "défaut à 12 mois (PD12)")]):
        ax = axes[i, 0]
        a = an[an["cible"] == cible].sort_values("annee")
        ax.axvspan(t0 - 0.5, t1 + 0.5, color="#f3f2ee", lw=0, zorder=0)
        ax.plot(a["annee"], a["observe_pct"] / 100, "o-", color="#0b0b0b", lw=2, label="observé")
        ax.plot(a["annee"], a["predit_pct"] / 100, "s--", color=BLEU, lw=2, label="prédit (modèle estimé 2010–2019)")
        for _, r in a.iterrows():
            ax.scatter(r["annee"], r["predit_pct"] / 100, s=70, color=FEUX[r["feu"]], zorder=5, edgecolor="white", lw=1)
        ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=1 if cible == "pd12" else 0))
        ax.set(xlabel="", ylabel="probabilité moyenne")
        ax.set_title(f"{titre[0].upper() + titre[1:]} : observé et prédit par année", loc="left")
        haut = ax.get_ylim()[1]
        tr = ax.get_xaxis_transform()        # x en données, y en fraction de l'axe
        ax.text((cfg_e["annees_cohortes"][0] + t0 - 1) / 2, 0.03 if cible == "pp12" else 0.40, "période d'estimation", transform=tr, ha="center",
                fontsize=9, color=MUTED)
        ax.text((t0 + t1) / 2, 0.03 if cible == "pp12" else 0.40, "test : prêts et années\njamais vus à l'estimation", transform=tr, ha="center",
                fontsize=9, color=MUTED)
        from matplotlib.lines import Line2D
        h, l = ax.get_legend_handles_labels()
        h += [Line2D([], [], marker="o", ls="", color=c, markersize=7) for c in FEUX.values()]
        l += [f"test de Jeffreys : {k}" for k in FEUX]
        ax.legend(h, l, fontsize=8.5, loc="upper left", ncol=2)
        ax.set_ylim(0, haut * 1.12)

        ax = axes[i, 1]
        ca, cb = cfg_e["annees_reports_covid"]
        t = coh[(coh["modele"] == retenu) & coh["annee"].between(t0, t1) & ~coh["annee"].between(ca, cb)].copy()
        t["decile"] = pd.qcut(t[cible].rank(method="first"), 10, labels=range(1, 11))
        dc = t.groupby("decile", observed=True)[[cible, obs]].mean()
        m = float(dc.max().max()) * 1.08
        ax.plot([0, m], [0, m], color=MUTED, ls="--", lw=1)
        ax.plot(dc[cible], dc[obs], "o-", color=BLEU, lw=2, ms=6)
        ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=1 if cible == "pd12" else 0))
        ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=1 if cible == "pd12" else 0))
        ax.set(xlabel="prédit (moyenne du décile)", ylabel="observé")
        ax.set_title(f"Calibration par décile, test {cb + 1}–{t1}", loc="left")
    fig.tight_layout(h_pad=2.5)
    s = resume["validation"]
    lecture(fig, f"le modèle est estimé sur 2010–2019 avec {_pct(1 - cfg_e['part_test'])} des prêts tirés, puis appliqué "
                 f"aux autres prêts, année par année. Sur la période de test {t0}–{t1}, la PP12 prédite vaut "
                 f"{_pct(s['pp12']['test']['predit'], 1)} contre {_pct(s['pp12']['test']['observe'], 1)} observée "
                 f"(AUC {_fr(s['pp12']['test']['auc'], 2)}), et la PD12 {_pct(s['pd12']['test']['predit'], 2)} contre "
                 f"{_pct(s['pd12']['test']['observe'], 2)} (AUC {_fr(s['pd12']['test']['auc'], 2)}). Le modèle classe bien les "
                 f"prêts, mais sous-estime le niveau du remboursement anticipé après 2021 (écart de "
                 f"{_fr(s['pp12']['test hors reports COVID']['ecart_pts'], 1)} pt hors 2020–2021) : une durée de vie trop longue, "
                 f"donc une ECL plutôt prudente. "
                 f"Années en rouge au test de Jeffreys : RA {', '.join(map(str, s['pp12']['annees_rouges'])) or 'aucune'} ; "
                 f"défaut {', '.join(map(str, s['pd12']['annees_rouges'])) or 'aucune'}. En 2020–2021, deux chocs hors du domaine "
                 f"d'estimation : la vague de refinancement à taux historiquement bas, et les reports d'échéances du CARES Act, "
                 f"comptés comme défauts (90 jours de retard) dans la base. Hors 2020–2021, la PD12 prédite vaut "
                 f"{_pct(s['pd12']['test hors reports COVID']['predit'], 2)} contre {_pct(s['pd12']['test hors reports COVID']['observe'], 2)} observée.",
            largeur=190)
    savefig(fig, "modeles_validation")
    plt.close(fig)

    # ── 2. Verrouillage : effet modélisé de l'incitation, et ajustement sur les prêts verrouillés de 2023–2025 ──
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 5.4))
    ax = axes[0]
    grille = np.linspace(-4, 2.5, 131)
    ref = pd.DataFrame({"age": 60, "incitation": grille, "orig_rate": 5.0, "orig_term": 360, "orig_upb": 200_000,
                        "fico": 750.0, "ltv_courante": 70.0, "dti_missing": 0, "purpose": "P", "occupancy": "P",
                        "channel": "R", "burnout": 0, "mois_annee": 6})
    from ecl_prepay.models import design_ra_pour
    from ecl_prepay.models.pp12 import hasard
    courbes = {}
    for nom, c, coul in [("verrouillage, estimé 2010–2019 (validé)", coefs_v, BLEU), ("plancher à −1, estimé 2010–2019 (origine)", coefs_p, ORANGE),
                         ("verrouillage, ré-estimé 2010–2026 (livré)", coefs_l, "#0b0b0b")]:
        h = hasard(c, design_ra_pour(c, ref))
        h0 = float(np.interp(0.0, grille, h))
        courbes[nom] = h / h0
        ax.plot(grille, h / h0, color=coul, lw=2.4, label=nom)
    q01, q99 = resume["incitation_estimation_q01_q99"]
    ax.axvspan(grille[0], q01, color="#f3f2ee", lw=0, zorder=0)
    ax.axhline(1, color=MUTED, lw=0.8)
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"×{_fr(v, 2 if v < 1 else 1)}"))
    ax.set(xlabel="incitation = taux du prêt − taux du marché de même durée (points)",
           ylabel="hasard mensuel de RA, relatif à une incitation nulle")
    ax.legend(loc="upper left", fontsize=9)
    v3 = float(np.interp(-3.0, grille, courbes["verrouillage, estimé 2010–2019 (validé)"]))
    p3 = float(np.interp(-3.0, grille, courbes["plancher à −1, estimé 2010–2019 (origine)"]))
    l3 = float(np.interp(-3.0, grille, courbes["verrouillage, ré-estimé 2010–2026 (livré)"]))
    note(ax, f"à −3 pt : ×{_fr(v3, 2)} (validé), ×{_fr(p3, 2)} (plancher),\n×{_fr(l3, 2)} (livré, appris sur 2022–2026)", (-3.0, l3),
         xytext=(40, -45), va="top")
    note(ax, f"zone non observée\nen 2010–2019\n(1er centile : {_fr(q01, 1)} pt)", ((grille[0] + q01) / 2, 1.0),
         xytext=(0, 40), ha="center", fleche=False)
    ax.set_title("Effet modélisé de l'incitation sur le hasard de RA (prêt type)", loc="left")

    ax = axes[1]
    d = inc_tab.melt(id_vars=["classe", "prets"], value_vars=["observe", "verrouillage", "plancher"],
                     var_name="série", value_name="pp12")
    d["série"] = d["série"].map({"observe": "observé", "verrouillage": "prédit : verrouillage (validé)",
                                 "plancher": "prédit : plancher à −1"})
    sns.barplot(data=d, x="classe", y="pp12", hue="série", palette=["#0b0b0b", BLEU, ORANGE], ax=ax, width=0.75)
    sns.move_legend(ax, "upper left", title=None, fontsize=9)
    ax.yaxis.set_major_formatter(pct)
    ax.set(xlabel="incitation au 1er janvier (points)", ylabel="PP12 moyenne")
    ax.set_xticks(range(len(inc_tab)), [f"{r['classe']}\n" + f"{int(r['prets']):,}".replace(",", " ") + " prêts-années"
                                         for _, r in inc_tab.iterrows()], fontsize=9)
    ax.set_title("Test 2023–2025 (modèles estimés 2010–2019) : PP12 par classe d'incitation", loc="left")
    fig.tight_layout()
    rv = resume["verrouillage"]
    lecture(fig, f"en 2010–2019, l'incitation ne descend presque jamais sous {_fr(q01, 1)} point : le modèle d'origine gelait "
                 f"son effet sous −1 point (plancher). Le verrouillage prolonge la pente : un emprunteur dont le taux est très en "
                 f"dessous du marché ne refinance pas et déménage moins, car il perdrait son taux. Sur les prêts verrouillés de "
                 f"2023–2025 (incitation < −2 pt), la PP12 observée vaut {_pct(rv['observe_sous_moins2'], 1)} : le verrouillage "
                 f"appris sur 2010–2019 la sous-estime ({_pct(rv['verrouillage_sous_moins2'], 1)}), le plancher la surestime "
                 f"({_pct(rv['plancher_sous_moins2'], 1)}). Les données de 2010–2019 ne peuvent pas dire où le verrouillage "
                 f"sature ; le modèle livré, ré-estimé jusqu'en 2026, apprend la pente sur les prêts verrouillés observés : "
                 f"{_fr(resume['verrou_livre']['pente'], 2)} par point de verrou en log-odds"
                 + (f", sans changement de pente significatif au-delà de {_fr(resume['verrou_livre']['noeud'], 0)} points "
                    f"(p = {_fr(resume['verrou_livre']['p_noeud'], 2)})." if resume['verrou_livre'].get('noeud') is not None
                    and resume['verrou_livre']['p_noeud'] >= 0.05 else
                    (f", avec un changement de pente au-delà de {_fr(resume['verrou_livre']['noeud'], 0)} points."
                     if resume['verrou_livre'].get('noeud') is not None else ".")), largeur=190)
    savefig(fig, "modeles_verrouillage")
    plt.close(fig)


def annexe_2020_2021(prets, mkt, coh, retenu, ce, livre, c_df_ind, t_df_l, t_df_sr, c_ra_s20, t_ra_l, t_ra_s20, resume):
    """`t_df_l` : défaut avec indicatrice des reports ; `t_df_sr` : mois de report exclus ; `livre` : modèles retenus."""
    """Trois questions sur 2020–2021 (voir JOURNAL.md) ; tables annexe_2020_2021_*.csv et résumé."""
    from sklearn.metrics import roc_auc_score
    a0, a1 = ce["annees_reports_covid"]
    q99 = resume["incitation_estimation_q01_q99"][1]
    bornes = [-np.inf, 0, 0.5, 1.0, 1.5, q99, np.inf]
    noms = ["< 0", "0 à 0,5", "0,5 à 1", "1 à 1,5", f"1,5 à {_fr(q99, 1)}", f"> {_fr(q99, 1)} (hors domaine)"]
    c = coh[coh["modele"] == retenu].copy()
    c["classe"] = pd.cut(c["incitation_janvier"], bins=bornes, labels=noms)
    c["periode"] = np.where(c["annee"].between(a0, a1), f"{a0}–{a1}", np.where(c["annee"] < a0, "2011–2019", "autre"))
    ra = (c[c["periode"] != "autre"].groupby(["periode", "classe"], observed=True)
          .agg(prets=("obs_ra", "size"), observe=("obs_ra", "mean"), predit=("pp12", "mean")).reset_index())
    ra["ratio"] = ra["observe"] / ra["predit"]
    ra.to_csv(SORTIES / "annexe_2020_2021_ra_par_incitation.csv", index=False)

    # Q2 : défauts par mois (échantillon complet) et AUC de la PD par année
    d = prets[prets["event"].eq(2)]
    mois = pd.PeriodIndex((d["event_month"].astype(int)).astype(str), freq="M")
    par_mois = pd.Series(1, index=mois).groupby(level=0).sum().loc["2018-01":"2023-12"]
    par_mois = par_mois.reindex(pd.period_range("2018-01", "2023-12", freq="M"), fill_value=0)
    par_mois.rename("defauts").to_frame().assign(mois=lambda x: x.index.astype(str)).to_csv(
        SORTIES / "annexe_2020_2021_defauts_par_mois.csv", index=False)
    auc = c.groupby("annee").apply(lambda g: roc_auc_score(g["obs_def"], g["pd12"]) if 0 < g["obs_def"].sum() < len(g) else np.nan,
                                   include_groups=False).rename("auc_pd12")
    auc.to_frame().to_csv(SORTIES / "annexe_2020_2021_auc_pd.csv")
    prof = prets.set_index("loan_id")[["fico", "ltv", "dti", "spread_orig"]]
    dd = c[c["obs_def"].eq(1)].join(prof, on="loan_id", rsuffix="_p")
    dd["groupe"] = np.where(dd["annee"] == a0, f"défauts {a0}", np.where(dd["annee"] < a0, "défauts 2011–2019", "autre"))
    profil = dd[dd["groupe"] != "autre"].groupby("groupe")[["fico_p", "ltv", "dti", "spread_orig"]].mean()
    profil.loc["tous les prêts 2011–2019"] = c[c["annee"] < a0].join(prof, on="loan_id", rsuffix="_p")[["fico_p", "ltv", "dti", "spread_orig"]].mean()
    profil.columns = ["fico", "ltv", "dti", "spread_octroi"]
    profil.to_csv(SORTIES / "annexe_2020_2021_profil_defauts.csv")
    fen = (par_mois.index >= pd.Period(charger_config("donnees")["covid"]["debut"], "M")) & \
          (par_mois.index <= pd.Period(charger_config("donnees")["covid"]["fin"], "M"))
    normal = par_mois.loc["2018-01":"2019-12"].mean()

    # Q3 : sensibilité du modèle livré (coefficients et prédictions)
    cles = [k for k in ["spread_octroi", "pmms_octroi", "chomage", "fico_fico<620", "fico_fico620-679", "ltvc_ltvc>100",
                        "ltvc_ltvc90-100", "dti_dti43-50", "dti_dti>50", "covid_forbearance"] if k in t_df_l.index]
    sens_pd = pd.DataFrame({"avec_indicatrice": t_df_l.loc[cles, "coef"], "et_avec": t_df_l.loc[cles, "et_pret_mois"],
                            "reports_exclus": t_df_sr["coef"].reindex(cles), "et_exclus": t_df_sr["et_pret_mois"].reindex(cles)})
    sens_pd.to_csv(SORTIES / "annexe_2020_2021_sensibilite_pd.csv", index_label="variable")
    # changement significatif : écart supérieur à 2 erreurs-types combinées, ou changement de signe significatif
    z = (sens_pd["reports_exclus"] - sens_pd["avec_indicatrice"]).abs() / np.sqrt(sens_pd["et_avec"] ** 2 + sens_pd["et_exclus"] ** 2)
    changees = [v for v in z.drop("covid_forbearance", errors="ignore").index if z[v] > 2]
    cles_ra = [k for k in t_ra_l.index if k.startswith(("inc", "verrou"))]
    sens_ra = pd.DataFrame({"avec_2020_2021": t_ra_l.loc[cles_ra, "coef"], "sans_2020_2021": t_ra_s20["coef"].reindex(cles_ra)})
    sens_ra.to_csv(SORTIES / "annexe_2020_2021_sensibilite_ra.csv", index_label="variable")
    c_ra_l, c_df_l = livre
    modeles = {"livré": (c_ra_l, c_df_l), "défaut : indicatrice des reports": (c_ra_l, c_df_ind),
               "RA : 2020–2021 exclus": (c_ra_s20, c_df_l)}
    test = prets[prets["test"]]
    der = ce["annees_test"][1]
    base = E.cohortes_multi(test, mkt, [der], modeles).groupby("modele")[["pp12", "pd12"]].mean()
    bas = mkt.copy()
    debut_choc = pd.Period(f"{der}-01", "M") - charger_config("donnees")["decalages"]["incitation"]
    bas.loc[bas.index >= debut_choc, ["mort30", "mort15"]] -= 2.0
    choc = E.cohortes_multi(test, bas, [der], modeles).groupby("modele")[["pp12", "pd12"]].mean()
    pred = base.join(choc, rsuffix="_choc_moins_2pt")
    pred.to_csv(SORTIES / "annexe_2020_2021_predictions.csv", index_label="modele")

    r = {"ra": {per: g.set_index("classe")[["observe", "predit", "ratio", "prets"]].astype(float).to_dict("index")
                for per, g in ra.groupby("periode")},
         "defauts_par_mois_report_moyenne": float(par_mois[fen].mean()), "defauts_par_mois_2018_2019": float(normal),
         "auc_pd12": {int(k): float(v) for k, v in auc.dropna().items()},
         "profil_defauts": profil.astype(float).to_dict("index"),
         "sensibilite_pd_ecart_max": float((sens_pd["reports_exclus"] - sens_pd["avec_indicatrice"]).drop("covid_forbearance", errors="ignore").abs().max()),
         "sensibilite_pd_variables_changees": changees,
         "chomage": {"avec_indicatrice": float(sens_pd.at["chomage", "avec_indicatrice"]) if "chomage" in sens_pd.index else None,
                     "reports_exclus": float(sens_pd.at["chomage", "reports_exclus"]) if "chomage" in sens_pd.index else None,
                     "p_reports_exclus": float(t_df_sr.at["chomage", "p_valeur"]) if "chomage" in t_df_sr.index else None},
         "auc_pd12_moyenne_2011_2019": float(auc.loc[:a0 - 1].mean()),
         "predictions": pred.astype(float).to_dict("index"), "annee_predictions": der}
    resume["annexe_2020_2021"] = r
    return {"ra": ra, "par_mois": par_mois, "auc": auc, "profil": profil, "sens_pd": sens_pd, "pred": pred, "fenetre": fen}


def figure_annexe(a, ce, resume):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as mtick
    import seaborn as sns
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    set_style()
    BLEU, ORANGE = "#2a78d6", "#eb6834"
    r = resume["annexe_2020_2021"]
    a0, a1 = ce["annees_reports_covid"]
    fig, axes = plt.subplots(2, 2, figsize=(14.5, 9.4))

    ax = axes[0, 0]
    ra = a["ra"].copy()
    sns.barplot(data=ra, x="classe", y="ratio", hue="periode", hue_order=["2011–2019", f"{a0}–{a1}"],
                palette=[MUTED, ORANGE], ax=ax, width=0.7)
    ax.axhline(1, color="#0b0b0b", lw=1)
    for cont in ax.containers:
        ax.bar_label(cont, labels=[_fr(v, 2) for v in cont.datavalues], padding=2, fontsize=8, color=INK_2)
    sns.move_legend(ax, "upper left", title=None, fontsize=9, ncol=2)
    ax.set_ylim(0, 1.6)
    ax.set(xlabel="incitation au 1er janvier (points)", ylabel="RA observé / RA prédit (PP12)")
    ax.tick_params(axis="x", labelsize=8.5)
    ax.set_title("1. Remboursement anticipé : écart au modèle selon l'incitation", loc="left")

    ax = axes[0, 1]
    pm = a["par_mois"]
    t = pm.index.to_timestamp()
    ax.bar(t, pm.to_numpy(), width=25, color=np.where(a["fenetre"], ORANGE, MUTED))
    ax.set(xlabel="", ylabel="défauts (90 jours de retard) dans l'échantillon")
    note(ax, f"reports d'échéances (CARES Act) :\n{_fr(r['defauts_par_mois_report_moyenne'], 0)} défauts par mois en moyenne,\n"
             f"contre {_fr(r['defauts_par_mois_2018_2019'], 0)} en 2018–2019", (t[int(np.argmax(pm.to_numpy()))], float(pm.max())),
         xytext=(30, -10), va="top")
    ax.set_title("2a. Défauts par mois : le pic des reports d'échéances", loc="left")

    ax = axes[1, 0]
    auc = a["auc"].dropna()
    ax.plot(auc.index, auc.to_numpy(), "o-", color=BLEU, lw=2)
    ax.axvspan(a0 - 0.5, a1 + 0.5, color="#fbe0d3", lw=0, zorder=0)
    ax.set(xlabel="", ylabel="AUC de la PD12 (modèle estimé 2010–2019)", ylim=(0.5, 1))
    ax.axhline(0.5, color=MUTED, lw=0.8)
    pr = a["profil"]
    note(ax, f"profil moyen des défauts {a0} : FICO {_fr(pr.loc[f'défauts {a0}', 'fico'], 0)}, LTV {_fr(pr.loc[f'défauts {a0}', 'ltv'], 0)}\n"
             f"défauts 2011–2019 : FICO {_fr(pr.loc['défauts 2011–2019', 'fico'], 0)}, LTV {_fr(pr.loc['défauts 2011–2019', 'ltv'], 0)}\n"
             f"tous les prêts : FICO {_fr(pr.loc['tous les prêts 2011–2019', 'fico'], 0)}, LTV {_fr(pr.loc['tous les prêts 2011–2019', 'ltv'], 0)}",
         (a0, float(auc.loc[a0])), xytext=(-20, -30), ha="right", va="top")
    ax.set_title("2b. Le modèle classe-t-il encore les défauts de 2020 ?", loc="left")

    ax = axes[1, 1]
    sp = a["sens_pd"].drop(index="covid_forbearance", errors="ignore")
    y = np.arange(len(sp))
    excl = resume.get("defaut_livre") == "mois de report exclus"
    ax.errorbar(sp["avec_indicatrice"], y - 0.12, xerr=1.96 * sp["et_avec"], fmt="o", color=ORANGE,
                label="avec l'indicatrice des reports" + ("" if excl else " (retenu)"))
    ax.errorbar(sp["reports_exclus"], y + 0.12, xerr=1.96 * sp["et_exclus"], fmt="s", color=BLEU,
                label="mois de report exclus" + (" (retenu)" if excl else ""))
    ax.axvline(0, color=MUTED, lw=0.8)
    ax.set_yticks(y, sp.index, fontsize=8.5)
    ax.invert_yaxis()
    ax.set(xlabel="coefficient (log-odds) et intervalle à 95 %")
    ax.legend(fontsize=8.5, loc="upper right")
    if "chomage" in sp.index:
        i_ch = list(sp.index).index("chomage")
        note(ax, f"chômage : {_fr(sp.at['chomage', 'avec_indicatrice'], 2)} avec l'indicatrice,\n"
                 f"{_fr(sp.at['chomage', 'reports_exclus'], 2)} sans les mois de report", (float(sp.at["chomage", "reports_exclus"]), i_ch + 0.12),
             xytext=(110, 6), ha="left", va="center")
    ax.set_title("3. Modèle de défaut livré : sensibilité au traitement des reports", loc="left")
    fig.tight_layout(h_pad=2.5)

    ra_d = r["ra"]
    per_c = f"{a0}–{a1}"
    hors = [k for k in ra_d[per_c] if "hors domaine" in k]
    dans = [k for k in ra_d[per_c] if k not in hors and ra_d[per_c][k]["prets"] > 200 and k != "< 0"]
    rat_dans = np.mean([ra_d[per_c][k]["ratio"] for k in dans]) if dans else np.nan
    rat_hors = ra_d[per_c][hors[0]]["ratio"] if hors else np.nan
    rat_norm = np.mean([v["ratio"] for k, v in ra_d["2011–2019"].items() if k in dans]) if dans else np.nan
    p = r["predictions"]
    der = r["annee_predictions"]
    pl, ps = p["livré"], p["RA : 2020–2021 exclus"]
    gain_l = pl["pp12_choc_moins_2pt"] - pl["pp12"]
    gain_s = ps["pp12_choc_moins_2pt"] - ps["pp12"]
    lecture(fig, f"(1) En {a0}–{a1}, le RA observé dépasse le prédit dans toutes les classes d'incitation, y compris dans le domaine "
                 f"d'estimation (ratio moyen {_fr(rat_dans, 2)} contre {_fr(rat_norm, 2)} en 2011–2019 ; "
                 f"{_fr(rat_hors, 2)} au-delà de {_fr(resume['incitation_estimation_q01_q99'][1], 1)} pt) : les emprunteurs ont "
                 f"réagi plus fort que d'habitude, ce n'est pas seulement une extrapolation. (2) Les défauts de {a0} sont un pic "
                 f"administratif ({_fr(r['defauts_par_mois_report_moyenne'], 0)} par mois contre {_fr(r['defauts_par_mois_2018_2019'], 0)}), "
                 f"touchant des emprunteurs de meilleur profil que les défauts habituels ; le classement se dégrade sans disparaître "
                 f"(AUC {_fr(r['auc_pd12'][a0], 2)} en {a0} contre {_fr(r['auc_pd12_moyenne_2011_2019'], 2)} en moyenne sur 2011–2019). "
                 + (f"(3) Exclure les mois de report change significativement {len(r['sensibilite_pd_variables_changees'])} coefficient(s) "
                    f"du défaut, dont le chômage ({_fr(r['chomage']['avec_indicatrice'], 2)} → {_fr(r['chomage']['reports_exclus'], 2)}) : "
                    f"avec une indicatrice, l'effet du chômage est appris sur 2020. Le modèle livré est donc estimé sans les mois "
                    f"de report, et la sensibilité au chômage sera un ajustement d'expert documenté (Phase 6). "
                    if r["sensibilite_pd_variables_changees"] else
                    f"(3) Exclure les mois de report ne change aucun coefficient du défaut de façon significative : l'indicatrice suffit. ")
                 + f"Côté RA, retirer 2020–2021 change peu "
                 f"le niveau, mais sous un choc de −2 pt en {der} la PP12 monte de {_fr(100 * gain_l, 1)} pt avec 2020–2021 contre "
                 f"{_fr(100 * gain_s, 1)} pt sans : ces années renseignent la réaction aux fortes baisses de taux.", largeur=195)
    savefig(fig, "modeles_annexe_2020_2021")
    plt.close(fig)


def main() -> int:
    t0 = time.time()
    warnings.filterwarnings("ignore")
    ce = E.parametres()
    taux = ce["taux_non_evenements"]
    mkt = load_market(indice_prix=ce["indice_prix"])
    n_prets = int(os.environ.get("ECL_MODELES_PRETS", ce["prets"]))
    prets = E.preparer_prets(mkt, n_prets, ce["part_test"], ce["graine"])
    SORTIES.mkdir(parents=True, exist_ok=True)
    resume = {"prets": int(len(prets)), "prets_test": int(prets["test"].sum()), "indice_prix": ce["indice_prix"]}
    print(f"{len(prets):,} prêts ({int(prets['test'].sum()):,} réservés au test)".replace(",", " "))

    # 1. Modèles validés : estimation 2010–2019 sur les prêts d'estimation
    fin_v = ce["fin_estimation_validee"]
    pan = E.panel_echantillonne(prets[~prets["test"]], mkt, fin_v, taux, ce["graine"], ce["taille_lot"])
    q = pan.loc[pan["garde_ra"] & (pan["ra"] == 0), "incitation"].quantile([0.01, 0.99])
    resume["incitation_estimation_q01_q99"] = [float(q.iloc[0]), float(q.iloc[1])]
    print(f"Estimation 2010–{fin_v} :")
    nv_v = noeuds_verrou_donnees(pan.loc[pan["garde_ra"] & (pan["ra"] == 0), "incitation"])
    resume["noeuds_verrou_valide"] = list(nv_v)
    c_ra_v, t_ra_v = _ajuster(pan, lambda g: design_ra(g, verrouillage=True, noeuds_verrou=nv_v), "ra", "garde_ra",
                              taux["ra"], "RA, verrouillage")
    c_ra_p, t_ra_p = _ajuster(pan, lambda g: design_ra(g, verrouillage=False), "ra", "garde_ra", taux["ra"], "RA, plancher −1")
    c_df_v, t_df_v = _ajuster(pan, lambda g: design_def(g), "defaut", "garde_def", taux["defaut"], "défaut V8")
    c_df_s, t_df_s = _ajuster(pan, lambda g: design_def(g, pmms_octroi=False), "defaut", "garde_def", taux["defaut"],
                              "défaut, spread seul")
    del pan
    for nom, tab in [("ra_valide", t_ra_v), ("ra_plancher", t_ra_p), ("defaut_valide", t_df_v), ("defaut_spread_seul", t_df_s)]:
        tab.to_csv(SORTIES / f"{nom}_coefficients.csv", index_label="variable")

    # 2. Validation : cohortes de prêts de test vivants au 1er janvier, 2011–2025
    a0, a1 = ce["annees_cohortes"]
    modeles = {"verrouillage": (c_ra_v, c_df_v), "plancher": (c_ra_p, c_df_v), "spread seul": (c_ra_v, c_df_s)}
    coh = E.cohortes_multi(prets[prets["test"]], mkt, range(a0, a1 + 1), modeles)
    t_a, t_b = ce["annees_test"]
    covid_a, covid_b = ce["annees_reports_covid"]

    def periode(a):
        return "test" if t_a <= a <= t_b else "estimation"
    syn = []
    for nom in modeles:
        c = coh[coh["modele"] == nom]
        for per, g in list(c.groupby(c["annee"].map(periode))) + \
                [("test hors reports COVID", c[c["annee"].between(t_a, t_b) & ~c["annee"].between(covid_a, covid_b)])]:
            for cible, obs in [("pp12", "obs_ra"), ("pd12", "obs_def")]:
                syn.append({"modele": nom, "periode": per, "cible": cible, **_synthese(g, cible, obs).to_dict()})
    syn = pd.DataFrame(syn)
    syn.to_csv(SORTIES / "validation_synthese.csv", index=False)

    # Choix V8 : le PMMS à l'octroi est gardé s'il améliore la log-loss de la PD12 sur le test (hors reports COVID)
    ll = syn[(syn["cible"] == "pd12") & (syn["periode"] == "test hors reports COVID")].set_index("modele")["log_loss"]
    garder_pmms = bool(ll["verrouillage"] <= ll["spread seul"])
    retenu = "verrouillage" if garder_pmms else "spread seul"
    resume["v8"] = {"log_loss_test_hors_covid_avec_pmms_octroi": float(ll["verrouillage"]),
                    "log_loss_test_hors_covid_spread_seul": float(ll["spread seul"]), "pmms_octroi_garde": garder_pmms,
                    "coef_pmms_octroi": float(c_df_v["pmms_octroi"]), "p_valeur_pmms_octroi": float(t_df_v.at["pmms_octroi", "p_valeur"]),
                    "coef_spread_v8": float(c_df_v["spread_octroi"]), "coef_spread_seul": float(c_df_s["spread_octroi"]),
                    "coef_chomage_spread_seul": float(c_df_s["chomage"]), "p_valeur_chomage_spread_seul": float(t_df_s.at["chomage", "p_valeur"])}
    lignes = []
    for cible, obs in [("pp12", "obs_ra"), ("pd12", "obs_def")]:
        for a, g in coh[coh["modele"] == retenu].groupby("annee"):
            lignes.append({"cible": cible, "annee": a, **E.jeffreys(len(g), int(g[obs].sum()), float(g[cible].mean()))})
    an = pd.DataFrame(lignes)
    an.to_csv(SORTIES / "validation_annuelle.csv", index=False)
    sv = syn[syn["modele"] == retenu].drop(columns="modele").set_index(["cible", "periode"])
    resume["validation"] = {c: {p: sv.loc[(c, p)].astype(float).to_dict() for p in ["estimation", "test", "test hors reports COVID"]}
                            | {"annees_rouges": [int(a) for a in an[(an["cible"] == c) & (an["feu"] == "rouge")]["annee"]]}
                            for c in ["pp12", "pd12"]}

    # Verrouillage : test 2023–2025, par classe d'incitation (verrouillage contre plancher)
    v = coh[coh["annee"].between(2023, t_b) & coh["modele"].isin(["verrouillage", "plancher"])].copy()
    v["classe"] = pd.cut(v["incitation_janvier"], bins=CLASSES_INC[0], labels=CLASSES_INC[1])
    piv = v.pivot_table(index=["annee", "loan_id", "classe"], columns="modele", values="pp12", observed=True).reset_index()
    obs = v[v["modele"] == "verrouillage"].set_index(["annee", "loan_id"])["obs_ra"]
    piv = piv.join(obs, on=["annee", "loan_id"])
    inc_tab = piv.groupby("classe", observed=True).agg(prets=("obs_ra", "size"), observe=("obs_ra", "mean"),
                                                       verrouillage=("verrouillage", "mean"),
                                                       plancher=("plancher", "mean")).reset_index()
    inc_tab.to_csv(SORTIES / "ra_par_incitation_test.csv", index=False)
    from sklearn.metrics import log_loss
    sous = piv[piv["classe"] == CLASSES_INC[1][0]]
    rt = syn[(syn["cible"] == "pp12") & (syn["periode"] == "test")].set_index("modele")
    resume["verrouillage"] = {
        "observe_sous_moins2": float(sous["obs_ra"].mean()), "verrouillage_sous_moins2": float(sous["verrouillage"].mean()),
        "plancher_sous_moins2": float(sous["plancher"].mean()),
        "log_loss_2023_2025_verrouillage": float(log_loss(piv["obs_ra"], np.clip(piv["verrouillage"], 1e-6, 1 - 1e-6))),
        "log_loss_2023_2025_plancher": float(log_loss(piv["obs_ra"], np.clip(piv["plancher"], 1e-6, 1 - 1e-6))),
        "log_loss_test_verrouillage": float(rt.at["verrouillage", "log_loss"]), "log_loss_test_plancher": float(rt.at["plancher", "log_loss"]),
        "auc_test_verrouillage": float(rt.at["verrouillage", "auc"]), "auc_test_plancher": float(rt.at["plancher", "auc"])}

    # 3. Modèle livré : ré-estimé sur toutes les années jusqu'à l'arrêté, tous les prêts tirés, spécification retenue
    fin_l = END_OBS // 100
    pan = E.panel_echantillonne(prets, mkt, fin_l, taux, ce["graine"] + 1, ce["taille_lot"])
    q = pan.loc[pan["garde_ra"] & (pan["ra"] == 0), "incitation"].quantile([0.01, 0.99])
    resume["incitation_livre_q01_q99"] = [float(q.iloc[0]), float(q.iloc[1])]
    print(f"Modèle livré, 2010–{fin_l} :")
    nv_l = noeuds_verrou_donnees(pan.loc[pan["garde_ra"] & (pan["ra"] == 0), "incitation"])
    resume["noeuds_verrou_livre"] = list(nv_l)
    c_ra_l, t_ra_l = _ajuster(pan, lambda g: design_ra(g, verrouillage=True, noeuds_verrou=nv_l), "ra", "garde_ra",
                              taux["ra"], "RA, verrouillage")
    c_df_l, t_df_l = _ajuster(pan, lambda g: design_def(g, pmms_octroi=garder_pmms), "defaut", "garde_def", taux["defaut"],
                              "défaut" + ("" if garder_pmms else ", spread seul"))

    # Annexe 2020–2021, question 3 : sensibilité du modèle livré
    from ecl_prepay.models import covid_flag
    an_cov = ce["annees_reports_covid"]
    pan["_report"] = covid_flag(pan).astype(bool)
    pan["_annee"] = (pan["cal"] - 1) // 12
    c_df_sr, t_df_sr = _ajuster(pan[~pan["_report"]], lambda g: design_def(g, pmms_octroi=garder_pmms), "defaut", "garde_def",
                                taux["defaut"], "défaut, mois de report exclus")
    c_ra_s20, t_ra_s20 = _ajuster(pan[~pan["_annee"].between(*an_cov)], lambda g: design_ra(g, verrouillage=True, noeuds_verrou=nv_l),
                                  "ra", "garde_ra", taux["ra"], "RA, 2020–2021 exclus")
    del pan
    exclure = bool(charger_config("modeles")["defaut"].get("exclure_mois_reports", False))
    resume["defaut_livre"] = "mois de report exclus" if exclure else "indicatrice des reports"
    c_df_ind, t_df_ind = c_df_l, t_df_l                          # version avec indicatrice
    if exclure:
        c_df_l, t_df_l = c_df_sr, t_df_sr
    t_ra_l.to_csv(SORTIES / "ra_livre_coefficients.csv", index_label="variable")
    noeud = next((c for c in t_ra_l.index if c.startswith("verrou_>")), None)
    resume["verrou_livre"] = {"pente": float(t_ra_l.at["verrou", "coef"]),
                              "noeud": float(noeud.split(">")[1]) if noeud else None,
                              "coef_noeud": float(t_ra_l.at[noeud, "coef"]) if noeud else None,
                              "p_noeud": float(t_ra_l.at[noeud, "p_valeur"]) if noeud else None}
    t_df_l.to_csv(SORTIES / "defaut_livre_coefficients.csv", index_label="variable")
    t_df_ind.to_csv(SORTIES / "defaut_indicatrice_coefficients.csv", index_label="variable")
    resume["erreurs_types_ratio_mediane"] = {"ra": float(t_ra_v["ratio"].median()), "defaut": float(t_df_v["ratio"].median())}

    annexe = annexe_2020_2021(prets, mkt, coh, retenu, ce, (c_ra_l, c_df_l), c_df_ind, t_df_ind, t_df_sr, c_ra_s20, t_ra_l,
                              t_ra_s20, resume)
    figures(an, coh, ce, c_ra_v, c_ra_p, c_ra_l, inc_tab, resume, retenu)
    figure_annexe(annexe, ce, resume)
    resume["duree_s"] = round(time.time() - t0, 1)
    (SORTIES / "resume_modeles.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Modèles estimés et validés en {time.time() - t0:.0f} s → {SORTIES.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
