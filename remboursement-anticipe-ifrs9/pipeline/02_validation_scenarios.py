# Modifications 29/11/2026 : figures au rendu commenté (verdict de signe dans le titre de chaque réponse, prix du
#   backtest en base 100 à l'origine, phrases « Lecture » construites à partir des chiffres calculés) ; aucun calcul
#   modifié.
"""Étape 2 du pipeline : validation du générateur de scénarios.

    python pipeline/02_validation_scenarios.py

Sorties : outputs/scenarios/validation/
    stationnarite.csv        ADF et KPSS, niveaux et différences (descriptif)
    reponses_signes.csv      réponses aux chocs (médiane, bande 16–84 %) et signe attendu
    momentum_prix.csv        autocorrélations de la croissance des prix, historique et simulée
    stabilite_graines.csv    poids et scénarios selon la graine aléatoire
    backtest_fige.csv        origine 2019-12 (estimation jusqu'à 2019), réalisé 2020–2025, 3 modèles
    backtest_glissant.csv    origines annuelles 2009-12 → 2022-12, horizons 12 / 24 / 36 mois
    synthese_backtest.csv    couverture 50 / 90 %, CRPS et erreur de la médiane, par modèle
    sensibilite_prior.csv    λ, μ, δ × 0,5 / × 2 et moyenne de l'écart 30/15 à 0,75
    resume_validation.json
          outputs/figures/scenarios_reponses_chocs.png, scenarios_backtest_2020_2025.png
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ecl_prepay.config import ROOT, charger_config  # noqa: E402
from ecl_prepay.market import load_macro  # noqa: E402
from ecl_prepay.scenarios import couche1 as C  # noqa: E402
from ecl_prepay.scenarios import validation as V  # noqa: E402
from ecl_prepay.scenarios.ecart import EcartAR1  # noqa: E402

SORTIES = ROOT / "outputs" / "scenarios" / "validation"
COULEURS_MODELES = {"principal": "#2a78d6", "var_diff": "#eb6834", "bvar4": "#1baf7a"}
NOMS = {"pmms30": "taux 30 ans", "log_hpi": "prix (100 × log)", "chomage": "chômage", "pmms15": "taux 15 ans"}


def _estimer(macro, cfg, hyper=None):
    return V.estimer_selon_config(macro, cfg, hyper=hyper)


def _indicateurs(res, lh0: float) -> dict:
    """Poids et valeurs clés des scénarios (prix en variation depuis la date d'arrêté, en %)."""
    q = res.scenarios[res.scenarios["methode"] == "quadrature"]
    h = lambda nom, v, k: float(q[(q["scenario"] == nom) & (q["h"] == k)][v].iloc[0])
    prix = lambda nom: 100 * (np.exp((h(nom, "log_hpi", 36) - lh0) / 100) - 1)
    return {"poids_favorable": float(res.poids[0]), "poids_central": float(res.poids[1]),
            "poids_adverse": float(res.poids[2]),
            "adverse_chomage_h36": h("adverse", "chomage", 36), "central_chomage_h36": h("central", "chomage", 36),
            "adverse_pmms30_h12": h("adverse", "pmms30", 12), "central_pmms30_h12": h("central", "pmms30", 12),
            "adverse_prix_3ans_pct": prix("adverse"), "central_prix_3ans_pct": prix("central"),
            "central_pmms15_h36": h("central", "pmms15", 36)}


def figures(q, variables, ordre, h_rep, fige, full, origine, cfg, signes, ev_f, syn):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    set_style()
    fr = lambda x, d: f"{x:.{d}f}".replace(".", ",").replace("-", "−")
    pct = lambda x: f"{x:.0%}".replace("%", " %")
    noms = dict(NOMS, log_hpi="prix (≈ %)")
    h_verdict = max(signes["h"])
    verdicts = signes[signes["h"] == h_verdict].set_index(["reponse", "choc"])

    # Réponses aux chocs (médiane et bande 16–84 %)
    n = len(variables)
    fig, axes = plt.subplots(n, n, figsize=(13, 9.5), sharex=True)
    hh = np.arange(h_rep + 1)
    for i, rep in enumerate(variables):
        for j, choc in enumerate(ordre):
            ax = axes[i, j]
            ax.fill_between(hh, q[0, :, i, j], q[2, :, i, j], color="#cde2fb", lw=0)
            ax.plot(hh, q[1, :, i, j], color="#2a78d6", lw=2)
            ax.axhline(0, color=MUTED, lw=0.8)
            s = V.SIGNES_ATTENDUS.get((rep, choc))
            attendu = "" if s is None else (" · attendu > 0" if s > 0 else " · attendu < 0")
            verdict = f"\n{verdicts.at[(rep, choc), 'verdict']} à {h_verdict} mois" if (rep, choc) in verdicts.index else "\n "
            ax.set_title(f"{noms[rep]} ← choc {noms[choc]}{attendu}{verdict}", fontsize=8.5,
                         color="#0b0b0b" if "conforme" in verdict or not verdict.strip() else INK_2)
    for ax in axes[-1]:
        ax.set_xlabel("mois après le choc")
    fig.suptitle("Réponses à un choc d'un écart-type (médiane postérieure et bande 16–84 %)", x=0.01, ha="left",
                 fontsize=12, fontweight="bold")
    fig.tight_layout()
    v = signes[signes["h"] == h_verdict]
    nb = v["verdict"].value_counts()
    med = lambda c, r: float(v[(v["choc"] == c) & (v["reponse"] == r)]["mediane"].iloc[0])
    autres = ", ".join(f"{n} « {k} »" for k, n in nb.items() if k != "conforme")
    lecture(fig, f"chaque panneau montre comment une variable (ligne) réagit à un choc d'un écart-type sur une autre "
                 f"(colonne). Sur les {len(v)} réponses dont le signe est attendu par la théorie, {nb.get('conforme', 0)} sont "
                 f"conformes et significatives à {h_verdict} mois ; les autres : {autres}. Une hausse du taux fait baisser "
                 f"les prix ({fr(med('pmms30', 'log_hpi'), 2)} % à {h_verdict} mois) et monter le chômage "
                 f"({'+' if med('pmms30', 'chomage') > 0 else ''}{fr(med('pmms30', 'chomage'), 2)} pt) ; une hausse des prix fait "
                 f"baisser le chômage. En revanche, un choc de chômage isolé ne fait pas bouger le taux de façon significative "
                 f"dans cette identification, alors que dans l'histoire le taux baisse nettement quand le chômage monte ; "
                 f"ce lien se retrouve bien dans les trajectoires simulées (voir l'étude des taux).",
            largeur=175)
    savefig(fig, "scenarios_reponses_chocs")
    plt.close(fig)

    # Backtest figé : éventail du modèle principal estimé jusqu'à 2019-12, réalisé 2020–2025
    sims = fige["sims"]
    H = sims["pmms30"].shape[1]
    t = pd.period_range(origine + 1, periods=H, freq="M").to_timestamp()
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
    hist = full.loc[pd.Period("2014-01", "M"):]
    lh_o = float(full.loc[origine, "log_hpi"])
    base100 = lambda x: 100 * np.exp((np.asarray(x) - lh_o) / 100)          # prix en base 100 à l'origine
    for ax, v in zip(axes, ["pmms30", "chomage", "log_hpi"]):
        x = sims[v] if v != "log_hpi" else base100(sims[v])
        q5, q25, q50, q75, q95 = np.quantile(x, [0.05, 0.25, 0.5, 0.75, 0.95], axis=0)
        ax.fill_between(t, q5, q95, color="#cde2fb", lw=0, label="5–95 %")
        ax.fill_between(t, q25, q75, color="#86b6ef", lw=0, label="25–75 %")
        ax.plot(t, q50, color="#2a78d6", lw=2, label="médiane")
        ax.plot(hist.index.to_timestamp(), hist[v] if v != "log_hpi" else base100(hist[v]), color=INK_2, lw=1.6,
                label="réalisé")
        ax.axvline(origine.to_timestamp(), color=MUTED, lw=1, ls="--")
        titre = {"pmms30": "Taux immobilier fixe 30 ans (%)", "chomage": "Taux de chômage (%)",
                 "log_hpi": f"Prix immobiliers FHFA (base 100 en {origine})"}[v]
        ax.set_title(titre, fontsize=10)
    axes[0].legend(fontsize=8, loc="upper left")
    fig.suptitle(f"Backtest : modèle estimé jusqu'en {origine}, comparé au réalisé de 2020 à 2025",
                 x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.tight_layout()
    b = ev_f[ev_f["modele"] == "principal"]
    cov = b.groupby("variable")["dans_90"].mean()
    sortie = b[(b["variable"] == "pmms30") & (~b["dans_90"]) & (b["h"] >= 12)]["h"].min()
    mois_sortie = (origine + int(sortie)).strftime("%m/%Y") if pd.notna(sortie) else None
    sp = syn[syn["modele"] == "principal"].groupby("periode")["couverture_90"].mean()
    glissant = sp[[k for k in sp.index if k.startswith("origines")][0]]
    bg = cfg["validation"]["backtest_glissant"]
    origines_txt = pd.period_range(bg["premiere"], bg["derniere"], freq="M")[::bg["pas_mois"]]
    lecture(fig, f"estimé avec les données jusqu'en {origine}, le générateur couvre le réalisé de 2020 à 2025 dans sa bande à "
                 f"90 % pendant {pct(cov['pmms30'])} des mois pour le taux, {pct(cov['chomage'])} pour le chômage et "
                 f"{pct(cov['log_hpi'])} pour les prix. Il ne pouvait pas anticiper le pic de chômage de 2020 (choc Covid, "
                 f"exclu de l'estimation) ni l'ampleur de la hausse des taux"
                 + (f", qui sort de la bande à partir de {mois_sortie}" if mois_sortie else "")
                 + f". Sur {len(origines_txt)} origines annuelles de {origines_txt[0].year} à {origines_txt[-1].year}, la couverture moyenne de la bande à 90 % est de "
                 f"{pct(glissant)} : le générateur est bien calibré en temps normal, et la période 2020–2025 rappelle "
                 f"pourquoi les chocs de taux extrêmes sont traités à part (couche 2).", largeur=200)
    savefig(fig, "scenarios_backtest_2020_2025")
    plt.close(fig)


def main() -> int:
    t0 = time.time()
    cfg = charger_config("scenarios")
    vc = cfg["validation"]
    macro, full = load_macro(), load_macro(fin=None)
    lh0 = float(macro["log_hpi"].iloc[-1])
    SORTIES.mkdir(parents=True, exist_ok=True)
    resume = {}

    # 1. Stationnarité (descriptif)
    st = V.stationnarite(macro)
    st.to_csv(SORTIES / "stationnarite.csv", index=False)

    # 2. Réponses aux chocs
    m = _estimer(macro, cfg)
    ordre = vc["ordre_cholesky"]
    q = V.reponses_posterieures(m, ordre, vc["horizon_reponses"], vc["tirages_reponses"],
                                np.random.default_rng(vc["graine"]))
    signes = V.verdict_signes(q, V.noms_niveaux(m.variables), ordre)
    signes.to_csv(SORTIES / "reponses_signes.csv", index=False)
    resume["reponses"] = signes.groupby("verdict").size().to_dict()

    # 3. Momentum des prix (trajectoires brutes du BVAR, 72 mois)
    brutes = C.en_niveaux(m.simuler(macro[m.variables].to_numpy(float), cfg["simulation"]["fin_retour"], 2000,
                                    np.random.default_rng(vc["graine"] + 1)), m.variables, macro)
    mom = V.momentum_prix(macro, brutes, C.VARS.index("log_hpi"))
    mom.to_csv(SORTIES / "momentum_prix.csv", index=False)

    # 4. Stabilité selon la graine
    e = EcartAR1.estimer(macro["ecart"], cfg["ecart_15_30"]["moyenne"], cfg["ecart_15_30"]["plancher"])
    stab = []
    for g in vc["graines_stabilite"]:
        r = C.construire(m, e, macro, cfg, np.random.default_rng(g))
        stab.append(dict(graine=g, **{k: v for k, v in _indicateurs(r, lh0).items()}))
    stab = pd.DataFrame(stab)
    stab.to_csv(SORTIES / "stabilite_graines.csv", index=False)
    resume["stabilite_ecart_type"] = stab.drop(columns="graine").std().round(4).to_dict()

    # 5. Backtest figé (2010–2019 → 2020–2025) et 6. backtest glissant, trois modèles
    bf = vc["backtest_fige"]
    o = pd.Period(bf["origine"], "M")
    ev_f, info_f = V.backtest(full, cfg, [bf["origine"]], range(1, bf["horizon"] + 1), vc["tirages_backtest"],
                              vc["graine"])
    ev_f.to_csv(SORTIES / "backtest_fige.csv", index=False)
    est = full.loc[full.index[0]:o]
    sims_f = V.prevoir_principal(est, cfg, bf["horizon"], vc["tirages_backtest"], np.random.default_rng(vc["graine"]))
    bg = vc["backtest_glissant"]
    origines = [str(p) for p in pd.period_range(bg["premiere"], bg["derniere"], freq="M")[::bg["pas_mois"]]]
    ev_g, info_g = V.backtest(full, cfg, origines, bg["horizons"], vc["tirages_backtest"], vc["graine"])
    ev_g.to_csv(SORTIES / "backtest_glissant.csv", index=False)
    syn = V.synthese_backtest(ev_g, bg["horizons"])
    syn_f = V.synthese_backtest(ev_f, bg["horizons"]).assign(periode="2020–2025 (origine 2019-12)")
    syn = pd.concat([syn.assign(periode=f"origines {origines[0]} → {origines[-1]}"), syn_f], ignore_index=True)
    syn.to_csv(SORTIES / "synthese_backtest.csv", index=False)
    resume["origines_glissantes"] = len(origines)
    resume["retards_var_diff"] = {o_: info_g[("var_diff", o_)]["modele"].p for o_ in origines}
    resume["ecart_negatif_bvar4"] = float(np.mean([info_g[("bvar4", o_)]["ecart_negatif"] for o_ in origines]))
    resume["ecart_negatif_principal"] = float(np.mean([info_g[("principal", o_)]["ecart_negatif"] for o_ in origines]))

    # 7. Sensibilités : prior et moyenne de l'écart
    base = dict(m.hyper)
    sens = [dict(variante="référence", log_ml=m.log_ml, **_indicateurs(C.construire(m, e, macro, cfg, np.random.default_rng(cfg["simulation"]["graine"])), lh0))]
    for k in ["lambda", "mu", "delta"]:
        for f in vc["facteurs_prior"]:
            h = dict(base, **{k: base[k] * f})
            mm = _estimer(macro, cfg, h)
            r = C.construire(mm, e, macro, cfg, np.random.default_rng(cfg["simulation"]["graine"]))
            sens.append(dict(variante=f"{k} × {f:g}", log_ml=mm.log_ml,
                             **_indicateurs(r, lh0)))
    e75 = EcartAR1.estimer(macro["ecart"], cfg["ecart_15_30"]["moyenne_sensibilite"], cfg["ecart_15_30"]["plancher"])
    r = C.construire(m, e75, macro, cfg, np.random.default_rng(cfg["simulation"]["graine"]))
    sens.append(dict(variante=f"écart 30/15 : μ = {cfg['ecart_15_30']['moyenne_sensibilite']}", log_ml=m.log_ml,
                     **_indicateurs(r, lh0)))
    sens = pd.DataFrame(sens)
    sens.to_csv(SORTIES / "sensibilite_prior.csv", index=False)

    figures(q, V.noms_niveaux(m.variables), ordre, vc["horizon_reponses"], {"sims": sims_f}, full, o, cfg, signes, ev_f, syn)
    resume["duree_s"] = round(time.time() - t0, 1)
    (SORTIES / "resume_validation.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False, default=str),
                                                     encoding="utf-8")
    print(f"Validation des scénarios en {time.time() - t0:.1f} s → {SORTIES.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
