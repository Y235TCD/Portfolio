"""Étape 5 du pipeline : ECL IFRS 9 avec remboursement anticipé (couche 1 : 3 scénarios pondérés).

    python pipeline/05_ecl.py
    ECL_PRETS_ECL=20000 python pipeline/05_ecl.py      # essai rapide sur un échantillon de prêts actifs
    ECL_SANS_MC=1 python pipeline/05_ecl.py             # sans le contrôle Monte-Carlo (le plus long : ≈ 6 min)

Entrées  : base de prêts, outputs/scenarios/ (3 scénarios, 1 000 trajectoires), outputs/modeles/ (modèles livrés),
           config/ifrs9.yaml (LGD V7, ajustement chômage, staging, moteur)
Sorties  : outputs/ecl/
             ecl_par_pret.csv.gz        ECL par prêt : par scénario, pondérée, stage, PD 12 mois (non versionné)
             ecl_synthese.csv           ECL par scénario et au total : 12 mois, à vie, retenue (staging), couverture
             pont_ecl.csv               de l'ECL à vie centrale sans RA à l'ECL retenue pondérée
             staging.csv                prêts et encours par stage, motif
             staging_sensibilite.csv    annexe : stage 2 et ECL selon le seuil relatif ou absolu de dégradation
             ecl_par_segment.csv        ECL et effet du RA par classe d'incitation et par génération
             controle_monte_carlo.csv   ECL pondérée sur 3 scénarios contre moyenne des 1 000 trajectoires (V12)
             resume_ecl.json
           outputs/figures/ecl_pont.png, ecl_stages.png, ecl_effet_ra.png, ecl_monte_carlo.png

Modifications 04/12/2026 : lisibilité du staging. L'ECL retenue = ECL à 12 mois des prêts en stage 1 + ECL à vie des
prêts en stage 2 ; la part de chaque stage est sortie partout (colonnes ecl_retenue_stage1/2 et ecl_vie_stage1/2 de
ecl_synthese.csv, colonnes stage1/stage2 de pont_ecl.csv, clés retenue_stage1/2 de resume_ecl.json). Le pont montre
l'ECL à vie avec RA puis l'ECL retenue en barres empilées par stage ; l'étape « staging » devient « stage 1 : horizon
ramené à 12 mois » (les prêts en stage 2 gardent leur ECL à vie) ; le graphique par scénario empile aussi les stages.
Modifications 29/11/2026 : figure Monte-Carlo (virgule décimale, nombres de prêts et de trajectoires lus dans les
sorties) ; ajout du tableau d'annexe staging_sensibilite.csv (seuils lus dans config/ifrs9.yaml, staging.sensibilite).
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
from ecl_prepay.data import load_loans  # noqa: E402
from ecl_prepay.ifrs9 import moteur as Mo  # noqa: E402
from ecl_prepay.market import load_market  # noqa: E402
from ecl_prepay.market.spread import add_origination_spread  # noqa: E402

SORTIES = ROOT / "outputs" / "ecl"
ORDRE = ["favorable", "central", "adverse"]
CLASSES_INC = ([-np.inf, -2, -1, 0, 0.5, np.inf], ["verrouillé (< −2)", "−2 à −1", "−1 à 0", "0 à 0,5", "dans la monnaie (> 0,5)"])
GENERATIONS = {"2010–2019": (2010, 2019), "2020–2021": (2020, 2021), "2022–2026": (2022, 2026)}


def _fr(x: float, d: int) -> str:
    return f"{x:.{d}f}".replace(".", ",").replace("-", "−")


def _m(x: float, d: int = 1) -> str:
    """Montant en millions de dollars, à la française (2 décimales sous 0,1 M$)."""
    if abs(x) < 1e5 and d < 2:
        d = 2
    return f"{x / 1e6:,.{d}f}".replace(",", " ").replace(".", ",") + " M$"


def _n(x: int) -> str:
    """Entier avec espace fine insécable pour les milliers."""
    return f"{int(x):,}".replace(",", "\u202f")


def _bp(x: float) -> str:
    return f"{10000 * x:.1f}".replace(".", ",") + " pb"


def _coefs(nom: str) -> pd.Series:
    return pd.read_csv(ROOT / "outputs" / "modeles" / f"{nom}_coefficients.csv", index_col=0)["coef"]


def figures(pont, syn, seg, mc, resume):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as mticker
    import seaborn as sns
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    set_style()
    BLEU, ORANGE, VERT, GRIS = "#2a78d6", "#eb6834", "#1baf7a", "#898781"
    COUL = {"favorable": VERT, "central": BLEU, "adverse": ORANGE}
    r = resume

    # ── 1. Pont et ECL par scénario ────────────────────────────────────────────────────────────────────────────
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 5.6), gridspec_kw={"width_ratios": [1.5, 1]})
    ax = axes[0]
    niveaux = pont["niveau"].to_numpy()
    VIOLET = "#6250d6"
    for i, row in pont.iterrows():
        if row["type"] == "total" and pd.notna(row.get("stage1")):
            ax.bar(i, row["stage1"], color=BLEU, width=0.65, label="prêts en stage 1" if i == pont.index[-1] else None)
            ax.bar(i, row["stage2"], bottom=row["stage1"], color=VIOLET, width=0.65,
                   label="prêts en stage 2 (toujours à vie)" if i == pont.index[-1] else None)
            ax.annotate(f"stage 1 : {_m(row['stage1'])}\nstage 2 : {_m(row['stage2'])}", (i, row["niveau"]), xytext=(0, 4),
                        textcoords="offset points", ha="center", va="bottom", fontsize=7.8, color=INK_2)
            ax.annotate(_m(row["niveau"]), (i, row["niveau"]), xytext=(0, 30), textcoords="offset points", ha="center",
                        va="bottom", fontsize=9, fontweight="bold")
        elif row["type"] == "total":
            ax.bar(i, row["niveau"], color=INK_2 if i == 0 else BLEU, width=0.65)
            ax.annotate(_m(row["niveau"]), (i, row["niveau"]), xytext=(0, 4), textcoords="offset points", ha="center", fontsize=9)
        else:
            bas = niveaux[i - 1] if row["variation"] >= 0 else niveaux[i - 1] + row["variation"]
            ax.bar(i, abs(row["variation"]), bottom=bas, color=ORANGE if row["variation"] > 0 else VERT, width=0.65)
            ax.annotate(("+" if row["variation"] > 0 else "−") + _m(abs(row["variation"])), (i, max(niveaux[i - 1], row["niveau"])),
                        xytext=(0, 4), textcoords="offset points", ha="center", fontsize=9)
    ax.set_xticks(range(len(pont)), pont["etape"], fontsize=8.5)
    ax.set_ylabel("ECL (dollars)")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: _m(v, 0)))
    ax.set_title("Pont : de l'ECL à vie sans remboursement anticipé à l'ECL retenue", loc="left")
    ax.legend(fontsize=8.5, loc="upper right")

    ax = axes[1]
    d = syn[syn["scenario"].isin(ORDRE)].set_index("scenario").loc[ORDRE]
    x = np.arange(3)
    ax.bar(x - 0.2, d["ecl_vie"], width=0.38, color=[COUL[s] for s in ORDRE], alpha=0.45, label="à vie, tous les prêts")
    ax.bar(x + 0.2, d["ecl_retenue_stage1"], width=0.38, color=[COUL[s] for s in ORDRE], label="retenue : stage 1 (12 mois)")
    ax.bar(x + 0.2, d["ecl_retenue_stage2"], bottom=d["ecl_retenue_stage1"], width=0.38, color="white",
           edgecolor=[COUL[s] for s in ORDRE], hatch="////", lw=0.8, label="retenue : stage 2 (à vie)")
    for xi, (_, rw) in zip(x, d.iterrows()):
        ax.annotate(f"poids {_fr(100 * rw['poids'], 0)} %", (xi, 0), xytext=(0, -28), textcoords="offset points", ha="center",
                    fontsize=8.5, color=MUTED, annotation_clip=False)
    ax.axhline(r["ecl_retenue"], color="#0b0b0b", lw=1.2, ls="--")
    note(ax, f"ECL retenue pondérée : {_m(r['ecl_retenue'])}", (2.3, r["ecl_retenue"]), xytext=(-5, 8), ha="right", fleche=False)
    ax.set_xticks(x, ORDRE)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: _m(v, 0)))
    ax.legend(fontsize=8.5, loc="upper left")
    ax.set_title("ECL par scénario IFRS 9", loc="left")
    fig.tight_layout()
    lecture(fig, f"sur {r['prets']:,} prêts actifs ({_m(r['encours'], 0)} d'encours), l'ECL retenue vaut {_m(r['ecl_retenue'])}, ".replace(",", " ", 1)
                 + f"soit {_bp(r['couverture'])} de l'encours : {_m(r['retenue_stage1'])} pour les prêts en stage 1 (ECL à 12 mois, "
                 f"{_fr(100 * (1 - r['part_stage2_encours']), 1)} % de l'encours) et {_m(r['retenue_stage2'])} pour les prêts en "
                 f"stage 2 (ECL à vie). Elle comprend {_m(r['ajustement_chomage'])} d'ajustement d'expert au chômage. "
                 f"Sans remboursement anticipé, l'ECL à vie centrale serait de {_m(r['pont']['sans_ra'])} : le RA la réduit de "
                 f"{_fr(100 * r['effet_ra_relatif'], 0)} %, car les prêts remboursés ne sont plus exposés au défaut. L'adverse porte l'ECL à vie à "
                 f"{_m(r['ecl_vie_par_scenario']['adverse'])}, contre {_m(r['ecl_vie_par_scenario']['central'])} au central.", largeur=190)
    savefig(fig, "ecl_pont")
    plt.close(fig)

    # ── 1b. Ce que contient l'ECL retenue : stage 1 (12 mois) et stage 2 (à vie) ───────────────────────────────
    stg = r["stages"]
    VIOLET = "#6250d6"
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 3.6), gridspec_kw={"width_ratios": [1.5, 1]})
    ax = axes[0]
    lignes = [("part de l'encours", [stg["1"]["encours"], stg["2"]["encours"]]),
              ("part de l'ECL retenue", [stg["1"]["ecl"], stg["2"]["ecl"]])]
    for j, (lab, v) in enumerate(lignes):
        tot_ = sum(v)
        g = 0.0
        for k, (val, coul) in enumerate(zip(v, [BLEU, VIOLET])):
            ax.barh(j, val / tot_, left=g, color=coul, height=0.55,
                    label=(["stage 1 : ECL à 12 mois", "stage 2 : ECL à vie"][k] if j == 0 else None))
            txt = f"{_fr(100 * val / tot_, 1)} %"
            if val / tot_ > 0.12:
                ax.text(g + val / tot_ / 2, j, txt, ha="center", va="center", color="white", fontsize=9.5, fontweight="bold")
            else:
                ax.annotate(txt, (g + val / tot_, j), xytext=(4, 0), textcoords="offset points", ha="left", va="center",
                            fontsize=9.5, color=VIOLET, fontweight="bold")
            g += val / tot_
    ax.set_yticks([0, 1], [l_ for l_, _ in lignes])
    ax.invert_yaxis()
    ax.set_xlim(0, 1.08)
    ax.xaxis.set_major_formatter(mticker.PercentFormatter(xmax=1, decimals=0))
    ax.legend(fontsize=8.5, loc="lower right", ncol=2, bbox_to_anchor=(1.0, 1.0))
    ax.set_title("Les deux stages sont dans l'ECL retenue", loc="left")
    ax = axes[1]
    cv = [1e4 * stg["1"]["ecl"] / stg["1"]["encours"], 1e4 * stg["2"]["ecl"] / stg["2"]["encours"]]
    bars = ax.bar(["stage 1\n(12 mois)", "stage 2\n(à vie)"], cv, color=[BLEU, VIOLET], width=0.55)
    for b, v, k in zip(bars, cv, ["1", "2"]):
        ax.annotate(f"{_fr(v, 1)} pb\n{_n(stg[k]['prets'])} prêts", (b.get_x() + b.get_width() / 2, v),
                    xytext=(0, 4), textcoords="offset points", ha="center", fontsize=9)
    ax.set_ylim(0, max(cv) * 1.35)
    ax.set_ylabel("ECL retenue / encours (pb)")
    ax.set_title("Couverture par stage", loc="left")
    fig.tight_layout()
    lecture(fig, f"l'ECL retenue de {_m(r['ecl_retenue'])} additionne les deux stages : {_m(r['retenue_stage1'])} d'ECL à "
                 f"12 mois pour les {_n(stg['1']['prets'])} prêts en stage 1 "
                 f"({_fr(100 * stg['1']['encours'] / (stg['1']['encours'] + stg['2']['encours']), 1)} % de l'encours) et "
                 f"{_m(r['retenue_stage2'])} d'ECL à vie pour les {_n(stg['2']['prets'])} prêts en stage 2. "
                 f"Le stage 2 pèse peu dans l'encours mais beaucoup plus dans l'ECL : sa couverture est {_fr(cv[1] / cv[0], 0)} "
                 f"fois celle du stage 1, parce que sa perte est comptée sur toute la vie du prêt et que ces prêts sont déjà en retard.",
            largeur=190)
    savefig(fig, "ecl_stages")
    plt.close(fig)

    # ── 2. Effet du RA selon l'incitation ─────────────────────────────────────────────────────────────────────
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 5.4))
    s_ = seg[seg["axe"] == "incitation"].copy()
    ax = axes[0]
    x = np.arange(len(s_))
    ax.bar(x - 0.2, 1e4 * s_["couv_sans_ra"], width=0.38, color=GRIS, label="sans remboursement anticipé")
    ax.bar(x + 0.2, 1e4 * s_["couv_avec_ra"], width=0.38, color=BLEU, label="avec remboursement anticipé (retenu)")
    for xi, (_, rw) in zip(x, s_.iterrows()):
        ax.annotate(f"−{_fr(100 * rw['reduction_ra'], 0)} %", (xi + 0.2, 1e4 * rw["couv_avec_ra"]), xytext=(0, 4),
                    textcoords="offset points", ha="center", fontsize=9, color=BLEU)
    ax.set_xticks(x, [f"{c}\n{_fr(100 * p, 0)} % de l'encours" for c, p in zip(s_["segment"], s_["part_encours"])], fontsize=8.5)
    ax.set(ylabel="ECL à vie centrale / encours (pb)")
    ax.legend(fontsize=9, loc="upper left")
    ax.set_ylim(0, ax.get_ylim()[1] * 1.15)
    ax.set_title("Le remboursement anticipé réduit l'ECL, surtout dans la monnaie", loc="left")
    ax = axes[1]
    ax.bar(x, s_["vie_attendue"] / 12, color=BLEU, width=0.6)
    for xi, v in zip(x, s_["vie_attendue"] / 12):
        ax.annotate(_fr(v, 1) + " ans", (xi, v), xytext=(0, 4), textcoords="offset points", ha="center", fontsize=9)
    ax.set_xticks(x, s_["segment"], fontsize=8.5)
    ax.set(ylabel="durée de vie attendue (années, scénario central)")
    ax.set_title("Durée de vie attendue selon l'incitation à l'arrêté", loc="left")
    fig.tight_layout()
    v_, m_ = s_.iloc[0], s_.iloc[-1]
    lecture(fig, f"un prêt dans la monnaie a une durée de vie attendue de {_fr(m_['vie_attendue'] / 12, 1)} ans contre "
                 f"{_fr(v_['vie_attendue'] / 12, 1)} ans pour un prêt verrouillé : le RA réduit son ECL à vie de "
                 f"{_fr(100 * m_['reduction_ra'], 0)} %, contre {_fr(100 * v_['reduction_ra'], 0)} % pour un prêt verrouillé. "
                 f"Ignorer le RA surestime l'ECL, et ce biais dépend de la position du portefeuille face aux taux : une baisse "
                 f"des taux, qui mettrait plus de prêts dans la monnaie, devrait faire baisser l'ECL à vie (mesuré en couche 2).",
            largeur=190)
    savefig(fig, "ecl_effet_ra")
    plt.close(fig)

    # ── 3. Contrôle Monte-Carlo ────────────────────────────────────────────────────────────────────────────────
    fig, ax = plt.subplots(figsize=(11.5, 5.2))
    tot = mc["trajectoires"]
    sns.histplot(tot / 1e6, bins=50, color="#cde2fb", edgecolor="white", ax=ax)
    n_traj = f"{len(tot):,}".replace(",", "\u202f")
    n_prets = f"{mc['prets']:,}".replace(",", "\u202f")
    for nom, v, coul, ls in [(f"moyenne des {n_traj} trajectoires", mc["moyenne"], "#0b0b0b", "-"),
                             ("pondération des 3 scénarios", mc["ponderee"], BLEU, "--")]:
        ax.axvline(v / 1e6, color=coul, lw=2, ls=ls, label=f"{nom} : {_m(v, 2)}")
    for s in ORDRE:
        ax.axvline(mc["scenarios"][s] / 1e6, color=COUL[s], lw=1.2, ls=":", label=f"scénario {s} : {_m(mc['scenarios'][s], 2)}")
    ax.legend(fontsize=8.5, loc="upper right")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: _fr(x, 1)))
    ax.set(xlabel=f"ECL à vie de l'échantillon ({n_prets} prêts), millions de dollars", ylabel="trajectoires")
    ax.set_title("Contrôle : la pondération des 3 scénarios reproduit-elle l'ECL moyenne sur toutes les trajectoires ?", loc="left")
    fig.tight_layout()
    lecture(fig, f"sur un échantillon de {n_prets} prêts actifs, l'ECL pondérée des 3 scénarios vaut {_m(mc['ponderee'], 2)} "
                 f"contre {_m(mc['moyenne'], 2)} en moyenne sur les {n_traj} trajectoires du générateur (écart "
                 f"{_fr(100 * (mc['ponderee'] / mc['moyenne'] - 1), 1)} %). La distribution est asymétrique à droite : quelques "
                 f"trajectoires très dégradées pèsent lourd, ce que les 3 scénarios doivent capter par leurs poids.", largeur=150)
    savefig(fig, "ecl_monte_carlo")
    plt.close(fig)


def main() -> int:
    t_debut = time.time()
    warnings.filterwarnings("ignore")
    cfg = charger_config("ifrs9")
    cm, cst = cfg["moteur"], cfg["staging"]
    arrete = pd.Period(str(END_OBS), "M")
    hist = load_market(indice_prix=charger_config("modeles")["estimation"]["indice_prix"])
    prets = add_origination_spread(load_loans(), hist)
    c_ra, c_df = _coefs("ra_livre"), _coefs("defaut_livre")
    SORTIES.mkdir(parents=True, exist_ok=True)

    sc = pd.read_csv(ROOT / "outputs" / "scenarios" / "scenarios.csv").query("methode == 'quadrature'")
    poids = sc.groupby("scenario")["poids"].first().reindex(ORDRE).to_numpy()
    fut = {v: np.vstack([sc[sc["scenario"] == n].sort_values("h")[v].to_numpy() for n in ORDRE])
           for v in ["pmms30", "pmms15", "hpi", "chomage"]}
    marche = Mo.marche_scenarios(hist, arrete, fut)
    etat = Mo.etat_arrete(prets, marche, arrete)
    n_ech = int(os.environ.get("ECL_PRETS_ECL", 0))
    if n_ech:
        etat = etat.sample(n_ech, random_state=0).reset_index(drop=True)
        print(f"Essai sur {n_ech} prêts actifs")
    print(f"{len(etat):,} prêts actifs à l'arrêté {arrete}".replace(",", " "))

    # 1. Projection des 3 scénarios
    res = Mo.projeter(etat, marche, c_ra, c_df, arrete, horizon_max=cm["horizon_max"], taille_lot=cm["taille_lot"])
    res["scenario"] = np.array(ORDRE)[res["traj"].to_numpy()]
    w = dict(zip(ORDRE, poids))
    res["poids"] = res["scenario"].map(w)
    cols = ["ecl12", "ecl_vie", "ecl12_modele", "ecl_vie_modele", "ecl_vie_brute", "ecl_vie_sans_ra", "pd12_sans_ra",
            "pp12", "pd_vie", "vie_attendue"]
    pond = res[cols].multiply(res["poids"], axis=0).groupby(res["loan_id"]).sum()
    par = etat.set_index("loan_id")
    pond = pond.join(par[["upb_final", "retard", "vintage", "orig_rate", "orig_term", "w30", "fico", "ltv"]])

    # 2. Staging unique avec la PD 12 mois pondérée (sans RA), contre la PD 12 mois à l'octroi
    ref = pd.Series(Mo.pd12_octroi(etat, marche, c_df), index=etat["loan_id"])
    pond["pd12_octroi"] = ref
    pond["stage"] = Mo.staging(pond["pd12_sans_ra"].to_numpy(), pond["pd12_octroi"].to_numpy(), pond["retard"].to_numpy(),
                               cst["seuil_relatif"], cst["retard_stage2"])
    pond["motif"] = np.where(pond["retard"] >= cst["retard_stage2"], "retard ≥ 30 jours",
                             np.where(pond["stage"] == 2, "dégradation de la PD", "—"))
    st = pond["stage"].to_numpy()
    res = res.join(pond["stage"], on="loan_id")
    res["ecl_retenue"] = np.where(res["stage"] == 2, res["ecl_vie"], res["ecl12"])
    res["ecl_retenue_modele"] = np.where(res["stage"] == 2, res["ecl_vie_modele"], res["ecl12_modele"])
    pond["ecl_retenue"] = np.where(st == 2, pond["ecl_vie"], pond["ecl12"])
    pond["ecl_retenue_modele"] = np.where(st == 2, pond["ecl_vie_modele"], pond["ecl12_modele"])

    # incitation à l'arrêté (PMMS de même durée, décalé)
    t0 = Mo._idx(arrete)
    ref_t = marche.valeur("pmms15", np.full(len(pond), t0 + 1 - 2)) + pond["w30"].to_numpy() * (
        marche.valeur("pmms30", np.full(len(pond), t0 + 1 - 2)) - marche.valeur("pmms15", np.full(len(pond), t0 + 1 - 2)))
    pond["incitation"] = pond["orig_rate"].to_numpy() - ref_t
    out = pond.copy()
    for s in ORDRE:
        out[f"ecl_retenue_{s}"] = res[res["scenario"] == s].set_index("loan_id")["ecl_retenue"]
    out.reset_index().to_csv(SORTIES / "ecl_par_pret.csv.gz", index=False, compression="gzip")

    # 3. Synthèse par scénario
    enc = float(pond["upb_final"].sum())
    syn = res.groupby("scenario")[["ecl12", "ecl_vie", "ecl_retenue", "ecl_retenue_modele", "ecl_vie_sans_ra",
                                   "ecl_vie_brute"]].sum()
    syn["poids"] = pd.Series(w)
    syn.loc["pondéré"] = pond[["ecl12", "ecl_vie", "ecl_retenue", "ecl_retenue_modele", "ecl_vie_sans_ra", "ecl_vie_brute"]].sum()
    syn.loc["pondéré", "poids"] = 1.0
    syn["couverture_retenue"] = syn["ecl_retenue"] / enc
    # part de chaque stage dans l'ECL retenue et dans l'ECL à vie (stage 1 : 12 mois ; stage 2 : à vie)
    for k in (1, 2):
        m_ = res["stage"] == k
        syn[f"ecl_retenue_stage{k}"] = res[m_].groupby("scenario")["ecl_retenue"].sum()
        syn[f"ecl_vie_stage{k}"] = res[m_].groupby("scenario")["ecl_vie"].sum()
        syn.loc["pondéré", f"ecl_retenue_stage{k}"] = float(pond.loc[st == k, "ecl_retenue"].sum())
        syn.loc["pondéré", f"ecl_vie_stage{k}"] = float(pond.loc[st == k, "ecl_vie"].sum())
    syn = syn.fillna({c_: 0.0 for c_ in syn.columns if "_stage" in c_})
    syn = syn.reset_index().rename(columns={"index": "scenario"})
    syn.to_csv(SORTIES / "ecl_synthese.csv", index=False)

    # 4. Pont
    c = res[res["scenario"] == "central"]
    s1c, s2c = c["stage"] == 1, c["stage"] == 2
    etapes = [("ECL à vie centrale\nsans RA", float(c["ecl_vie_sans_ra"].sum()), "total", np.nan, np.nan),
              ("effet du RA\n(risques concurrents)", float(c["ecl_vie"].sum()), "variation", np.nan, np.nan),
              ("ECL à vie centrale\navec RA", float(c["ecl_vie"].sum()), "total",
               float(c.loc[s1c, "ecl_vie"].sum()), float(c.loc[s2c, "ecl_vie"].sum())),
              ("stage 1 : horizon\nramené à 12 mois", float(c["ecl_retenue"].sum()), "variation", np.nan, np.nan),
              ("pondération\ndes 3 scénarios", float(pond["ecl_retenue"].sum()), "variation", np.nan, np.nan),
              ("ECL retenue", float(pond["ecl_retenue"].sum()), "total",
               float(pond.loc[st == 1, "ecl_retenue"].sum()), float(pond.loc[st == 2, "ecl_retenue"].sum()))]
    pont = pd.DataFrame(etapes, columns=["etape", "niveau", "type", "stage1", "stage2"])
    pont["variation"] = pont["niveau"].diff().fillna(pont["niveau"])
    pont.loc[pont["type"] == "total", "variation"] = 0.0
    pont.loc[0, "variation"] = pont.loc[0, "niveau"]
    pont.to_csv(SORTIES / "pont_ecl.csv", index=False)

    # 5. Staging
    stg = pond.groupby(["stage", "motif"]).agg(prets=("upb_final", "size"), encours=("upb_final", "sum"),
                                               ecl=("ecl_retenue", "sum")).reset_index()
    stg["couverture"] = stg["ecl"] / stg["encours"]
    stg.to_csv(SORTIES / "staging.csv", index=False)
    sens = Mo.sensibilite_staging(pond, cst["sensibilite"]["relatifs"], cst["sensibilite"]["absolus_pt"],
                                  cst["retard_stage2"], cst["seuil_relatif"])
    sens.to_csv(SORTIES / "staging_sensibilite.csv", index=False)

    # 6. Segments : incitation et génération (scénario central, ECL à vie)
    cc = c.set_index("loan_id").join(pond[["incitation", "vintage", "upb_final"]])
    cc["classe"] = pd.cut(cc["incitation"], bins=CLASSES_INC[0], labels=CLASSES_INC[1])
    cc["generation"] = pd.cut(cc["vintage"], [v[0] - 1 for v in GENERATIONS.values()] + [9999], labels=list(GENERATIONS))
    lignes = []
    for axe, col in [("incitation", "classe"), ("generation", "generation")]:
        for seg_, g in cc.groupby(col, observed=True):
            e_ = g["upb_final"].sum()
            lignes.append({"axe": axe, "segment": str(seg_), "prets": len(g), "part_encours": e_ / enc,
                           "couv_avec_ra": g["ecl_vie"].sum() / e_, "couv_sans_ra": g["ecl_vie_sans_ra"].sum() / e_,
                           "reduction_ra": 1 - g["ecl_vie"].sum() / g["ecl_vie_sans_ra"].sum(),
                           "vie_attendue": float(np.average(g["vie_attendue"], weights=g["upb_final"])),
                           "pp12": float(np.average(g["pp12"], weights=g["upb_final"]))})
    seg = pd.DataFrame(lignes)
    seg.to_csv(SORTIES / "ecl_par_segment.csv", index=False)

    # 7. Contrôle Monte-Carlo (V12) sur un échantillon de prêts
    mcfg = cm["monte_carlo"]
    sans_mc = bool(int(os.environ.get("ECL_SANS_MC", 0)))
    z = np.load(ROOT / "outputs" / "scenarios" / "trajectoires_mc.npz")
    noms = list(z["variables"])
    T = z["trajectoires"]
    fut_mc = {"pmms30": T[:, :, noms.index("pmms30")], "pmms15": z["pmms15"], "chomage": T[:, :, noms.index("chomage")],
              "hpi": np.exp(T[:, :, noms.index("log_hpi")] / 100)}
    m_mc = Mo.marche_scenarios(hist, arrete, fut_mc)
    ech = etat.sample(min(mcfg["prets"], len(etat)), random_state=mcfg["graine"]).reset_index(drop=True)
    r_mc = Mo.projeter(ech, m_mc, c_ra, c_df, arrete, horizon_max=cm["horizon_max"], taille_lot=len(ech),
                       trajectoires=range(20) if sans_mc else None)
    par_traj = r_mc.groupby("traj")["ecl_vie"].sum()
    r_3 = res[res["loan_id"].isin(ech["loan_id"])]
    sc3 = r_3.groupby("scenario")["ecl_vie"].sum()
    mc = {"prets": len(ech), "moyenne": float(par_traj.mean()), "ponderee": float(sum(w[s] * sc3[s] for s in ORDRE)),
          "scenarios": {s: float(sc3[s]) for s in ORDRE}, "trajectoires": par_traj.to_numpy(),
          "p05": float(par_traj.quantile(0.05)), "p50": float(par_traj.median()), "p95": float(par_traj.quantile(0.95))}
    pd.DataFrame({"traj": par_traj.index, "ecl_vie": par_traj.to_numpy()}).to_csv(SORTIES / "controle_monte_carlo.csv", index=False)

    resume = {
        "arrete": str(arrete), "prets": int(len(pond)), "encours": enc,
        "ecl_retenue": float(pond["ecl_retenue"].sum()), "ecl_retenue_modele": float(pond["ecl_retenue_modele"].sum()),
        "ajustement_chomage": float(pond["ecl_retenue"].sum() - pond["ecl_retenue_modele"].sum()),
        "couverture": float(pond["ecl_retenue"].sum() / enc),
        "ecl_vie_par_scenario": {s: float(res[res["scenario"] == s]["ecl_vie"].sum()) for s in ORDRE},
        "ecl_retenue_par_scenario": {s: float(res[res["scenario"] == s]["ecl_retenue"].sum()) for s in ORDRE},
        "poids": w,
        "pont": {"sans_ra": float(c["ecl_vie_sans_ra"].sum()), "avec_ra": float(c["ecl_vie"].sum()),
                 "staging": float(c["ecl_retenue"].sum()), "pondere": float(pond["ecl_retenue"].sum()),
                 "vie_stage1": float(c.loc[s1c, "ecl_vie"].sum()), "vie_stage2": float(c.loc[s2c, "ecl_vie"].sum()),
                 "retenue_stage1_central": float(c.loc[s1c, "ecl_retenue"].sum())},
        "retenue_stage1": float(pond.loc[st == 1, "ecl_retenue"].sum()),
        "stages": {str(k): {"prets": int((st == k).sum()), "encours": float(pond.loc[st == k, "upb_final"].sum()),
                            "ecl": float(pond.loc[st == k, "ecl_retenue"].sum()),
                            "ecl_vie": float(pond.loc[st == k, "ecl_vie"].sum())} for k in (1, 2)},
        "retenue_stage2": float(pond.loc[st == 2, "ecl_retenue"].sum()),
        "effet_ra_relatif": float(1 - c["ecl_vie"].sum() / c["ecl_vie_sans_ra"].sum()),
        "effet_assurance_relatif": float(1 - c["ecl_vie"].sum() / c["ecl_vie_brute"].sum()),
        "part_stage2_prets": float((st == 2).mean()), "part_stage2_encours": float(pond.loc[st == 2, "upb_final"].sum() / enc),
        "stage2_par_motif": stg.groupby("motif")["prets"].sum().to_dict(),
        "ratio_pd_max": float((pond["pd12_sans_ra"] / pond["pd12_octroi"]).max()),
        "pd12_ponderee_moyenne": float(np.average(pond["pd12_sans_ra"], weights=pond["upb_final"])),
        "pp12_ponderee_moyenne": float(np.average(pond["pp12"], weights=pond["upb_final"])),
        "vie_attendue_centrale_ans": float(np.average(c["vie_attendue"], weights=pond.loc[c["loan_id"], "upb_final"]) / 12),
        "monte_carlo": {k: v for k, v in mc.items() if k != "trajectoires"},
    }
    figures(pont, syn, seg, mc, resume)
    resume["duree_s"] = round(time.time() - t_debut, 1)
    (SORTIES / "resume_ecl.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False, default=float), encoding="utf-8")
    print(f"ECL calculée en {time.time() - t_debut:.0f} s → {SORTIES.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
