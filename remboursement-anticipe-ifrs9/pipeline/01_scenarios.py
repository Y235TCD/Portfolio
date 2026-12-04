# Modifications 29/11/2026 : figures au rendu commenté (seaborn via set_style, poids en « 18 % », commentaire sur
#   le réalisé après l'arrêté, phrases « Lecture » construites à partir des chiffres calculés) ; aucun calcul modifié.
"""Étape 1 du pipeline : générateur de scénarios macro IFRS 9 (couche 1).

    python pipeline/01_scenarios.py

Entrées  : data/external/fred/ (PMMS 30 et 15 ans, FHFA HPIPONM226S, UNRATE), config/scenarios.yaml
Sorties  : outputs/scenarios/
             scenarios.csv              3 scénarios (quadrature) + 3 régions de comparaison, 360 mois
             eventail.csv               quantiles mensuels des 10 000 trajectoires (72 mois)
             controle_hors_periode.csv  rang des valeurs réalisées après la date d'arrêté
             bvar_vraisemblance.csv     grille des hyperparamètres et vraisemblance marginale
             resume.json                hyperparamètres, écart AR(1), nœuds, poids, contrôles
             trajectoires_mc.npz        1 000 trajectoires stratifiées (ECL Monte-Carlo, V12)
           outputs/figures/scenarios_eventail.png, scenarios_severite.png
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
from ecl_prepay.scenarios.validation import estimer_selon_config  # noqa: E402
from ecl_prepay.scenarios.ecart import EcartAR1  # noqa: E402

SORTIES = ROOT / "outputs" / "scenarios"
COULEURS_SCENARIOS = {"favorable": "#1baf7a", "central": "#2a78d6", "adverse": "#eb6834"}   # validées (dataviz)


def figures(macro_hist, res, ev, scen, cfg, realise, cp, resume):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    fr = lambda x, d: f"{x:.{d}f}".replace(".", ",").replace("-", "−")
    pct = lambda x: f"{x:.0%}".replace("%", " %")

    set_style()
    arrete = macro_hist.index[-1]
    q = scen[scen["methode"] == "quadrature"]
    h_aff = cfg["simulation"]["fin_retour"]
    hpi0 = float(macro_hist["hpi"].iloc[-1])
    panneaux = [("pmms30", "Taux immobilier fixe 30 ans (PMMS, %)", lambda x: x),
                ("chomage", "Taux de chômage (%)", lambda x: x),
                ("log_hpi", f"Prix immobiliers FHFA (base 100 en {arrete})", lambda x: 100 * np.exp(x / 100) / hpi0)]
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.4))
    debut_hist = pd.Period("2015-01", "M")
    for ax, (v, titre, f) in zip(axes, panneaux):
        h = macro_hist.loc[debut_hist:]
        ax.plot(h.index.to_timestamp(), f(h[v].to_numpy()), color=INK_2, lw=1.6, label="historique")
        e = ev[(ev["variable"] == v) & (ev["h"] <= h_aff)]
        t = e["mois"].dt.to_timestamp() if hasattr(e["mois"], "dt") else pd.PeriodIndex(e["mois"]).to_timestamp()
        ax.fill_between(t, f(e["p05"].to_numpy()), f(e["p95"].to_numpy()), color="#cde2fb", lw=0, label="5–95 %")
        ax.fill_between(t, f(e["p25"].to_numpy()), f(e["p75"].to_numpy()), color="#86b6ef", lw=0, label="25–75 %")
        # étiquettes directes au mois (6 à 36) où les trois scénarios sont le plus écartés
        larg = q.pivot(index="h", columns="scenario", values=v).loc[6:cfg["simulation"]["horizon_explicite"]]
        h_lab = int((larg.max(axis=1) - larg.min(axis=1)).idxmax())
        ordre = larg.loc[h_lab].sort_values().index.tolist()            # du plus bas au plus haut
        for nom, g in q.groupby("scenario", sort=False):
            g = g[g["h"] <= h_aff]
            tt = pd.PeriodIndex(g["mois"]).to_timestamp()
            y = f(g[v].to_numpy())
            ax.plot(tt, y, color=COULEURS_SCENARIOS[nom], lw=2, label=f"{nom} (poids {pct(g['poids'].iloc[0])})")
            i = h_lab - 1
            rang = ordre.index(nom)
            dy, va = {0: (-7, "top"), 1: (0, "center"), 2: (7, "bottom")}[rang]
            dx, ha = (10, "left") if rang == 1 else (0, "center")
            ax.annotate(nom, (tt[i], y[i]), xytext=(dx, dy), textcoords="offset points", fontsize=8,
                        color=INK_2, ha=ha, va=va)
        r = realise.loc[arrete + 1:, v].dropna()
        if len(r):
            ax.plot(r.index.to_timestamp(), f(r.to_numpy()), "o", ms=4, color="#0b0b0b", label="réalisé après l'arrêté")
            c = cp[cp["variable"] == v]
            if len(c):
                der = c.iloc[-1]
                note(ax, f"réalisé {pd.Period(der['mois'], 'M').strftime('%m/%Y')} :\n{int(round(100 * der['percentile']))}e centile\nde l'éventail",
                     (r.index[-1].to_timestamp(), float(f(np.array([r.iloc[-1]]))[0])),
                     xytext=(-120, -25) if v == "pmms30" else (-12, 28), ha="right", va="top" if v == "pmms30" else "bottom")
        ax.axvline(arrete.to_timestamp(), color=MUTED, lw=1, ls="--")
        ax.set_title(titre, fontsize=10)
    poignees, etiquettes = axes[0].get_legend_handles_labels()
    axes[2].legend(poignees, etiquettes, fontsize=7.5, loc="upper left")   # zone vide du panneau des prix
    fig.suptitle(f"Scénarios IFRS 9 : éventail de {cfg['simulation']['tirages']:,} trajectoires du BVAR et "
                 f"trois scénarios par quadrature (arrêté {arrete})".replace(",", " "), x=0.01, ha="left",
                 fontsize=12, fontweight="bold")
    fig.tight_layout()
    lh0 = float(macro_hist["log_hpi"].iloc[-1])
    val = lambda nom, v, k: float(q[(q["scenario"] == nom) & (q["h"] == k)][v].iloc[0])
    prix = lambda nom: 100 * (np.exp((val(nom, "log_hpi", 36) - lh0) / 100) - 1)
    H = cfg["simulation"]["horizon_explicite"]
    centiles = {v: int(round(100 * cp[cp["variable"] == v].iloc[-1]["percentile"])) for v in ["pmms30", "chomage", "log_hpi"]
                if (cp["variable"] == v).any()}
    mois_cp = pd.Period(cp["mois"].iloc[-1], "M").strftime("%m/%Y") if len(cp) else ""
    texte_cp = (f" Depuis l'arrêté, les valeurs observées jusqu'en {mois_cp} se situent au {centiles.get('pmms30', '–')}e centile "
                f"de l'éventail pour le taux, au {centiles.get('chomage', '–')}e pour le chômage et au "
                f"{centiles.get('log_hpi', '–')}e pour les prix." if centiles else "")
    tirages = f"{cfg['simulation']['tirages']:,}".replace(",", "\u00a0")
    lecture(fig, f"le générateur simule {tirages} trajectoires jointes du taux, du chômage et des prix. "
                 f"Les trois scénarios IFRS 9 sont choisis sur la sévérité du chômage et des prix à {H // 12} ans : "
                 f"adverse (poids {pct(res.poids[2])}) avec un chômage à {fr(val('adverse', 'chomage', H), 1)} % et des prix à "
                 f"{'+' if prix('adverse') > 0 else ''}{fr(prix('adverse'), 0)} % ; central ({pct(res.poids[1])}) à "
                 f"{fr(val('central', 'chomage', H), 1)} % et {'+' if prix('central') > 0 else ''}{fr(prix('central'), 0)} % ; "
                 f"favorable ({pct(res.poids[0])}) à {fr(val('favorable', 'chomage', H), 1)} % et "
                 f"{'+' if prix('favorable') > 0 else ''}{fr(prix('favorable'), 0)} %. Au-delà de {H} mois, chaque trajectoire "
                 f"rejoint progressivement sa moyenne de long terme." + texte_cp, largeur=200)
    savefig(fig, "scenarios_eventail")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9.5, 4.2))
    ax.hist(res.severite, bins=80, color="#c3c2b7", lw=0)
    for nom, x, w in zip(["favorable", "central", "adverse"], res.noeuds, res.poids):
        ax.axvline(x, color=COULEURS_SCENARIOS[nom], lw=2)
        ax.annotate(f"{nom}\npoids {pct(w)}", (x, ax.get_ylim()[1] * 0.92), xytext=(4, 0), textcoords="offset points",
                    fontsize=8, color=INK_2, va="top")
    for x in np.quantile(res.severite, cfg["scenarios"]["comparaison_regions"]):
        ax.axvline(x, color=MUTED, lw=1, ls=":")
    ax.set_xlabel("indice de sévérité (z du chômage − z des prix, 36 mois ; écart-type 1)")
    ax.set_ylabel("trajectoires")
    ax.set_title("Où se placent les trois scénarios (traits pleins : quadrature ; pointillés : régions 20 / 60 / 20)",
                 fontsize=10)
    fig.tight_layout()
    rq = resume["quadrature"]
    cen = [fr(100 * x, 1) for x in rq["percentiles_noeuds"]]
    lecture(fig, f"chaque trajectoire reçoit un indice de sévérité : hausse du chômage moins hausse des prix sur "
                 f"{cfg['simulation']['horizon_explicite']} mois, normalisées. Une quadrature de Gauss à 3 points sur cette "
                 f"distribution place les scénarios aux centiles {cen[0]}, {cen[1]} et {cen[2]}, avec des poids "
                 f"({pct(res.poids[0])}, {pct(res.poids[1])}, {pct(res.poids[2])}) qui reproduisent sa moyenne, sa variance et "
                 f"son asymétrie ; chaque scénario est la moyenne des {cfg['scenarios']['voisins']} trajectoires les plus "
                 f"proches de son nœud. Les régions 20 / 60 / 20 (pointillés) servent de comparaison.", largeur=120)
    savefig(fig, "scenarios_severite")
    plt.close(fig)


def main() -> int:
    t0 = time.time()
    cfg = charger_config("scenarios")
    sim = cfg["simulation"]
    macro = load_macro()
    realise = load_macro(fin=None)
    bvar = estimer_selon_config(macro, cfg)
    e_cfg = cfg["ecart_15_30"]
    ecart = EcartAR1.estimer(macro["ecart"], e_cfg["moyenne"], e_cfg["plancher"])
    rng = np.random.default_rng(sim["graine"])
    res = C.construire(bvar, ecart, macro, cfg, rng)
    rayons = bvar.rayon_spectral(bvar.tirer(1000, np.random.default_rng(sim["graine"] + 1))[0])

    mois = pd.period_range(macro.index[-1] + 1, periods=sim["horizon_total"], freq="M")
    ev = C.eventail(res, mois, sim["fin_retour"], ecart_modele=ecart)
    cp = C.controle_hors_periode(res, realise, macro.index[-1], ecart)
    mc = cfg["monte_carlo"]
    idx = C.tirage_stratifie(res.severite, mc["trajectoires"], mc["strates"], np.random.default_rng(sim["graine"] + 2))

    SORTIES.mkdir(parents=True, exist_ok=True)
    res.scenarios.assign(mois=res.scenarios["mois"].astype(str)).to_csv(SORTIES / "scenarios.csv", index=False)
    ev.assign(mois=ev["mois"].astype(str)).to_csv(SORTIES / "eventail.csv", index=False)
    cp.assign(mois=cp["mois"].astype(str)).to_csv(SORTIES / "controle_hors_periode.csv", index=False)
    bvar.grille.to_csv(SORTIES / "bvar_vraisemblance.csv", index=False)
    np.savez_compressed(SORTIES / "trajectoires_mc.npz", trajectoires=res.trajectoires[idx], ecarts=res.ecarts[idx],
                        pmms15=ecart.pmms15(res.trajectoires[idx][:, :, 0], res.ecarts[idx]),
                        severite=res.severite[idx], indices=idx, variables=np.array(C.VARS),
                        mois=np.array([str(m) for m in mois]))
    resume = {
        "fenetre": [str(macro.index[0]), str(macro.index[-1])], "equations_estimees": bvar.n_obs,
        "bvar": {"variables": bvar.variables, "retards": bvar.p, "hyperparametres": bvar.hyper,
                 "log_vraisemblance_marginale": bvar.log_ml, "sigma_ar1": bvar.sigma.tolist(),
                 "rayon_spectral_moyenne_posterieure": float(bvar.rayon_spectral()[0]),
                 "part_tirages_rayon_superieur_a_1": float((rayons > 1).mean()),
                 "rayon_spectral_tirages_p95": float(np.quantile(rayons, 0.95))},
        "ecart_15_30": {"mu": ecart.mu, "rho": ecart.rho, "sigma": ecart.sigma, "e0": ecart.e0,
                        "demi_vie_mois": float(np.log(0.5) / np.log(ecart.rho))},
        "quadrature": res.resume, "tirages": sim["tirages"], "trajectoires_mc": int(len(idx)),
        "depart": {k: float(macro[k].iloc[-1]) for k in ["pmms30", "pmms15", "chomage", "hpi", "ecart"]},
        "duree_s": round(time.time() - t0, 1),
    }
    (SORTIES / "resume.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False), encoding="utf-8")
    figures(macro, res, ev, res.scenarios, cfg, realise, cp, resume)
    print(f"Scénarios générés en {time.time() - t0:.1f} s → {SORTIES.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
