"""Étape 6 du pipeline : couche 2 (sensibilités de taux) et décomposition de l'ECL (V9).

    python pipeline/06_sensibilites.py
    ECL_PRETS_ECL=20000 python pipeline/06_sensibilites.py     # essai rapide sur un échantillon de prêts actifs

Couche 2 (non pondérée) : seul le PMMS bouge (choc parallèle et permanent sur le 30 et le 15 ans, dès le 1er mois
projeté), la macro du scénario central reste figée. Chocs IRRBB du dollar (config/scenarios.yaml, sensibilites).

Décomposition V9 de l'écart de chaque scénario (adverse, favorable) au central :
    effet taux   = ECL(taux du scénario, macro centrale) − ECL(central)
    effet macro  = ECL(taux central, macro du scénario) − ECL(central)
    interaction  = écart total − effet taux − effet macro                 (corps)
    Shapley      = effet propre + interaction / 2                          (complément)
Grille 3 × 3 (annexe) : taux central −200 / 0 / +200 pb × macro favorable / centrale / adverse.

Stages figés : ceux de la couche 1 (staging évalué une seule fois avec la PD pondérée, outputs/ecl/ecl_par_pret).
L'ECL « retenue » d'une combinaison applique ces stages ; les écarts mesurent donc l'effet des scénarios, pas un
changement de stage.

Entrées  : base de prêts, outputs/scenarios/scenarios.csv, outputs/modeles/, outputs/ecl/ecl_par_pret.csv.gz
Sorties  : outputs/sensibilites/
             couche2.csv                ECL, PP12, PD 12 mois, durée de vie par choc de taux (macro centrale)
             couche2_par_incitation.csv effet d'un choc par classe d'incitation à l'arrêté
             decomposition.csv          V9 : écart au central = taux + macro + interaction, et Shapley
             grille.csv                 annexe : 3 × 3 taux × macro
             irrbb_annexe.csv           annexe : multiplicateur du CPR, modèle contre approche standard de Bâle
             resume_sensibilites.json
           outputs/figures/sensi_couche2.png, sensi_decomposition.png, sensi_grille.png, sensi_irrbb.png
"""
# Créé le 29/11/2026 (Phase 7).
# Modifications 29/11/2026 (annexe IRRBB) :
#   - couche2_par_incitation.csv : PP12 et durée de vie pondérées par l'encours (moyennes simples avant) ;
#   - ajout de irrbb_annexe.csv et de la figure sensi_irrbb.png : multiplicateur implicite du CPR (PP12 choquée / PP12
#     centrale) comparé aux multiplicateurs standard de Bâle (config/scenarios.yaml, irrbb_multiplicateurs_cpr).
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

SORTIES = ROOT / "outputs" / "sensibilites"
ORDRE = ["favorable", "central", "adverse"]
# mêmes classes que pipeline/05_ecl.py
CLASSES_INC = ([-np.inf, -2, -1, 0, 0.5, np.inf], ["verrouillé (< −2)", "−2 à −1", "−1 à 0", "0 à 0,5", "dans la monnaie (> 0,5)"])
VARS = ["ecl12", "ecl_vie", "ecl_retenue", "ecl_vie_sans_ra", "ecl_retenue_modele"]


def _fr(x: float, d: int) -> str:
    return f"{x:.{d}f}".replace(".", ",").replace("-", "−")


def _m(x: float, d: int = 1, signe: bool = False) -> str:
    if abs(x) < 1e5 and d < 2:
        d = 2
    s = f"{x / 1e6:+,.{d}f}" if signe else f"{x / 1e6:,.{d}f}"
    return s.replace(",", " ").replace(".", ",").replace("-", "−") + " M$"


def _coefs(nom: str) -> pd.Series:
    return pd.read_csv(ROOT / "outputs" / "modeles" / f"{nom}_coefficients.csv", index_col=0)["coef"]


def combinaisons(chocs: list[int], variante: int | None) -> list[dict]:
    """Liste des projections : (nom, scénario des taux, choc en pb, scénario de la macro)."""
    c = []
    for t in ORDRE:                                         # couche 1 et effets croisés taux × macro (V9)
        for m in ORDRE:
            c.append({"taux": t, "choc_pb": 0, "macro": m})
    for ch in sorted(set(chocs) | ({-variante, variante} if variante else set())):
        if ch == 0:
            continue
        for m in (ORDRE if ch in chocs else ["central"]):   # grille 3 × 3 pour les chocs de référence
            c.append({"taux": "central", "choc_pb": ch, "macro": m})
    for x in c:
        choc = "" if x["choc_pb"] == 0 else f" {x['choc_pb']:+d} pb"
        x["nom"] = f"taux {x['taux']}{choc} × macro {x['macro']}"
    return c


def agreger(r: pd.DataFrame) -> pd.Series:
    w = r["upb_final"].to_numpy()
    out = r[VARS].sum()
    for v in ["pp12", "pd12_sans_ra", "pd_vie", "vie_attendue"]:
        out[v] = float(np.average(r[v], weights=w))
    out["encours"] = float(w.sum())
    return out


def decomposition(tab: pd.DataFrame, var: str) -> pd.DataFrame:
    """V9 : écart de chaque scénario au central, en effet taux, effet macro, interaction, et parts de Shapley."""
    e = lambda t, m: float(tab.loc[(t, 0, m), var])               # noqa: E731
    c = e("central", "central")
    lignes = []
    for s in ["adverse", "favorable"]:
        total, taux, macro = e(s, s) - c, e(s, "central") - c, e("central", s) - c
        inter = total - taux - macro
        lignes.append({"scenario": s, "mesure": var, "ecl_central": c, "ecl_scenario": e(s, s), "ecart_total": total,
                       "effet_taux": taux, "effet_macro": macro, "interaction": inter,
                       "shapley_taux": taux + inter / 2, "shapley_macro": macro + inter / 2})
    return pd.DataFrame(lignes)


def irrbb_annexe(c2: pd.DataFrame, c2_inc: pd.DataFrame, mult_bale: dict) -> pd.DataFrame:
    """Multiplicateur implicite du CPR (PP12 choquée / PP12 sans choc), portefeuille et classes d'incitation,
    comparé au multiplicateur standard de Bâle (baisse / hausse parallèle)."""
    lignes = []
    tot = c2.set_index("choc_pb")
    blocs = [("portefeuille", tot["pp12"], tot["vie_attendue"], float(tot.loc[0, "encours"]))]
    for cl, d in c2_inc.groupby("classe", observed=True, sort=False):
        d = d.set_index("choc_pb")
        blocs.append((str(cl), d["pp12"], d["vie"], float(d.loc[0, "encours"])))
    enc_tot = float(tot.loc[0, "encours"])
    for nom, pp, vie, enc in blocs:
        for ch in [c for c in pp.index if c != 0]:
            bale = mult_bale["baisse"] if ch < 0 else mult_bale["hausse"]
            lignes.append({"segment": nom, "part_encours": enc / enc_tot, "choc_pb": int(ch), "pp12_base": pp[0],
                           "pp12_choc": pp[ch], "multiplicateur_modele": pp[ch] / pp[0], "multiplicateur_bale": bale,
                           "pp12_bale": min(1.0, bale * pp[0]), "vie_base_mois": vie[0], "vie_choc_mois": vie[ch]})
    return pd.DataFrame(lignes)


def figures(c2, c2_inc, dec, grille, resume, irrbb=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import seaborn as sns
    from ecl_prepay.reporting import lecture, savefig, set_style
    set_style()
    BLEU, ORANGE, VERT, GRIS, INK_ = "#2a78d6", "#eb6834", "#1baf7a", "#898781", "#0b0b0b"
    COUL_CHOC = {-200: VERT, 0: BLEU, 200: ORANGE}

    # ── 1. Couche 2 ──────────────────────────────────────────────────────────────────────────────────────────
    ref = c2[c2["choc_pb"].isin([-200, 0, 200])].set_index("choc_pb")
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.4), gridspec_kw={"width_ratios": [1, 1.5]})
    ax = axes[0]
    x = np.arange(3)
    for i, (col, lab, a) in enumerate([("ecl_vie_sans_ra", "sans RA", 0.45), ("ecl_vie", "avec RA", 1.0)]):
        v = ref[col].reindex([-200, 0, 200]).to_numpy() / 1e6
        bars = ax.bar(x + (i - 0.5) * 0.38, v, 0.36, color=[COUL_CHOC[k] for k in [-200, 0, 200]], alpha=a,
                      edgecolor="white", label=lab)
        for b, val in zip(bars, v):
            ax.text(b.get_x() + b.get_width() / 2, val, _fr(val, 1), ha="center", va="bottom", fontsize=8.5)
    ax.set_xticks(x, ["−200 pb", "central", "+200 pb"])
    ax.set_ylabel("ECL à vie (M$)")
    ax.set_title("ECL à vie selon le choc de taux (macro centrale)", loc="left")
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=GRIS, alpha=0.45, label="sans RA (barre claire)"),
                       Patch(color=GRIS, label="avec RA (barre foncée)")], fontsize=8.5, loc="upper center",
              bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False)
    ax.set_ylim(0, ref[["ecl_vie_sans_ra", "ecl_vie"]].to_numpy().max() / 1e6 * 1.18)

    ax = axes[1]
    d = c2_inc[c2_inc["choc_pb"].isin([-200, 200])].copy()
    d["choc"] = d["choc_pb"].map({-200: "−200 pb", 200: "+200 pb"})
    sns.barplot(d, x="classe", y="variation_ecl_vie", hue="choc", palette=[VERT, ORANGE], ax=ax, edgecolor="white")
    for cont in ax.containers:
        ax.bar_label(cont, labels=[_fr(100 * v.get_height(), 0) + " %" for v in cont], fontsize=8, padding=2)
    ax.axhline(0, color=GRIS, lw=1)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: _fr(100 * v, 0) + " %"))
    ax.set(xlabel="incitation à l'arrêté (points)", ylabel="variation de l'ECL à vie", title="")
    ax.set_title("Effet du choc par position face aux taux", loc="left")
    ax.legend(title=None, fontsize=8.5)
    fig.tight_layout()
    b, h = ref.loc[-200], ref.loc[200]
    c0 = ref.loc[0]
    lecture(fig, f"une baisse de 200 pb fait passer l'ECL à vie de {_m(c0['ecl_vie'])} à {_m(b['ecl_vie'])} "
                 f"({_fr(100 * (b['ecl_vie'] / c0['ecl_vie'] - 1), 0)} %) et la durée de vie attendue de "
                 f"{_fr(c0['vie_attendue'] / 12, 1)} à {_fr(b['vie_attendue'] / 12, 1)} ans ; une hausse de 200 pb la porte à "
                 f"{_m(h['ecl_vie'])} ({_fr(100 * (h['ecl_vie'] / c0['ecl_vie'] - 1), 0)} %). Sans RA, l'ECL ne bouge pas "
                 f"(écart maximal {_m(resume['controle_sans_ra_max_ecart'], 2)}) : le choc passe entièrement par le "
                 f"remboursement anticipé, la PD 12 mois étant identique ({_fr(100 * c0['pd12_sans_ra'], 2)} %).", largeur=200)
    savefig(fig, "sensi_couche2")
    plt.close(fig)

    # ── 2. Décomposition V9 ──────────────────────────────────────────────────────────────────────────────────
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.2), sharey=False)
    for ax, (_, r) in zip(axes, dec[dec["mesure"] == "ecl_vie"].iterrows()):
        et = [("effet taux", r["effet_taux"]), ("effet macro", r["effet_macro"]), ("interaction", r["interaction"])]
        bas, cum = [], 0.0
        for _, v in et:
            bas.append(cum if v >= 0 else cum + v); cum += v
        lab = [e[0] for e in et] + ["écart total"]
        haut = [abs(v) for _, v in et] + [abs(r["ecart_total"])]
        bas.append(min(0, r["ecart_total"]))
        coul = [ORANGE if v > 0 else VERT for _, v in et] + [GRIS]
        ax.bar(lab, np.array(haut) / 1e6, bottom=np.array(bas) / 1e6, color=coul, edgecolor="white", width=0.6)
        vals = [v for _, v in et] + [r["ecart_total"]]
        for i, v in enumerate(vals):
            y, va = ((bas[i] + haut[i]) / 1e6, "bottom") if v >= 0 else (bas[i] / 1e6, "top")
            ax.text(i, y, _m(v, 1, True), ha="center", va=va, fontsize=9)
        ax.axhline(0, color=GRIS, lw=1)
        bornes = np.array([min(bas), max(b + h for b, h in zip(bas, haut)), 0.0]) / 1e6
        marge = 0.15 * (bornes.max() - bornes.min())
        ax.set_ylim(bornes.min() - marge, bornes.max() + marge)
        ax.set_ylabel("écart d'ECL à vie au central (M$)")
        ax.set_title(f"Scénario {r['scenario']} : {_m(r['ecl_scenario'])} contre {_m(r['ecl_central'])}", loc="left")
    fig.tight_layout()
    a = dec[(dec["mesure"] == "ecl_vie") & (dec["scenario"] == "adverse")].iloc[0]
    lecture(fig, f"l'adverse ajoute {_m(a['ecart_total'])} d'ECL à vie : {_m(a['effet_macro'], 1, True)} par la macro "
                 f"(chômage, prix), {_m(a['effet_taux'], 1, True)} par les taux et {_m(a['interaction'], 1, True)} d'interaction. "
                 f"Les taux des 3 scénarios BVAR sont proches (PMMS 30 ans moyen {resume['pmms30_moyen']}) : la couche 1 "
                 f"est surtout un choc de crédit ; le canal des taux se mesure en couche 2. En Shapley : macro "
                 f"{_m(a['shapley_macro'], 1, True)}, taux {_m(a['shapley_taux'], 1, True)}.", largeur=200)
    savefig(fig, "sensi_decomposition")
    plt.close(fig)

    # ── 3. Grille 3 × 3 ──────────────────────────────────────────────────────────────────────────────────────
    g = grille.pivot(index="taux", columns="macro", values="ecl_vie").reindex(index=["+200 pb", "central", "−200 pb"],
                                                                               columns=ORDRE) / 1e6
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    sns.heatmap(g, annot=g.map(lambda v: _fr(v, 1)), fmt="", cmap="Blues", cbar_kws={"label": "ECL à vie (M$)"},
                linewidths=2, linecolor="white", ax=ax)
    ax.set(xlabel="macro (chômage, prix FHFA)", ylabel="taux (PMMS du central + choc)")
    ax.tick_params(axis="y", rotation=0)
    ecart = {t: g.loc[t, "adverse"] - g.loc[t, "favorable"] for t in g.index}
    ax.set_title("Annexe : ECL à vie, taux × macro", loc="left")
    fig.tight_layout()
    lecture(fig, f"de gauche à droite, la macro se dégrade ; de bas en haut, les taux montent. La case la plus chère "
                 f"(+200 pb, macro adverse) vaut {_fr(g.loc['+200 pb', 'adverse'], 1)} M$, la moins chère (−200 pb, macro "
                 f"favorable) {_fr(g.loc['−200 pb', 'favorable'], 1)} M$. L'écart adverse − favorable vaut {_fr(ecart['−200 pb'], 1)} M$ "
                 f"à −200 pb, {_fr(ecart['central'], 1)} M$ au central et {_fr(ecart['+200 pb'], 1)} M$ à +200 pb : une "
                 f"hausse de taux allonge la vie des prêts, donc leur exposition au choc de crédit.", largeur=110)
    savefig(fig, "sensi_grille")
    plt.close(fig)

    # ── 4. Annexe IRRBB ──────────────────────────────────────────────────────────────────────────────────────
    if irrbb is None:
        return
    d = irrbb[irrbb["choc_pb"].isin([-200, 200])].copy()
    ordre_seg = ["portefeuille"] + CLASSES_INC[1]
    d["segment"] = pd.Categorical(d["segment"], ordre_seg, ordered=True)
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.4))
    for ax, ch, coul, titre in [(axes[0], -200, VERT, "Baisse de 200 pb"), (axes[1], 200, ORANGE, "Hausse de 200 pb")]:
        e = d[d["choc_pb"] == ch].sort_values("segment")
        x = np.arange(len(e))
        cols = [GRIS if s_ == "portefeuille" else coul for s_ in e["segment"]]
        ax.bar(x, e["multiplicateur_modele"], 0.6, color=cols, edgecolor="white")
        for i, v in enumerate(e["multiplicateur_modele"]):
            ax.text(i, v, "× " + _fr(v, 2), ha="center", va="bottom", fontsize=9)
        b = e["multiplicateur_bale"].iloc[0]
        ax.axhline(b, color=INK_, lw=1.5, ls="--", label=f"approche standard de Bâle : × {_fr(b, 1)}")
        ax.legend(loc="upper right", fontsize=9)
        if ch > 0:
            ax.axhline(1, color=GRIS, lw=0.8)
        ax.set_xticks(x, [f"{str(s_).replace(' (', chr(10) + '(')}\n{_fr(100 * p, 0)} % encours" if s_ != "portefeuille"
                          else "portefeuille" for s_, p in zip(e["segment"], e["part_encours"])], fontsize=8.5)
        ax.set_ylabel("PP12 choquée / PP12 sans choc")
        ax.set_title(f"{titre} : multiplicateur du remboursement anticipé", loc="left")
        ax.set_ylim(0, max(e["multiplicateur_modele"].max(), b) * 1.15)
    fig.tight_layout()
    pb, ph = (d[(d["segment"] == "portefeuille") & (d["choc_pb"] == c)].iloc[0] for c in (-200, 200))
    lec_b = d[(d["choc_pb"] == -200) & (d["segment"] != "portefeuille")]["multiplicateur_modele"]
    lecture(fig, f"l'approche standard IRRBB multiplie le remboursement anticipé par {_fr(pb['multiplicateur_bale'], 1)} en "
                 f"baisse et {_fr(ph['multiplicateur_bale'], 1)} en hausse des taux. Notre modèle, celui de l'ECL, donne × "
                 f"{_fr(pb['multiplicateur_modele'], 1)} et × {_fr(ph['multiplicateur_modele'], 2)} sur le portefeuille, de × "
                 f"{_fr(lec_b.min(), 1)} à × {_fr(lec_b.max(), 1)} selon la position face aux taux en baisse : un coefficient "
                 f"unique ne convient pas à ce portefeuille. Borne haute en baisse : "
                 f"{_fr(100 * {str(k): v for k, v in resume['part_encours_hors_domaine'].items()}['-200'], 0)} % de l'encours dépasse l'incitation observée "
                 f"à l'estimation. Durée de vie attendue : {_fr(pb['vie_base_mois'] / 12, 1)} ans, "
                 f"{_fr(pb['vie_choc_mois'] / 12, 1)} à −200 pb, {_fr(ph['vie_choc_mois'] / 12, 1)} à +200 pb.", largeur=200)
    savefig(fig, "sensi_irrbb")
    plt.close(fig)


def main() -> int:
    t_debut = time.time()
    warnings.filterwarnings("ignore")
    cfg = charger_config("ifrs9")
    cm = cfg["moteur"]
    csens = charger_config("scenarios")["sensibilites"]
    arrete = pd.Period(str(END_OBS), "M")
    hist = load_market(indice_prix=charger_config("modeles")["estimation"]["indice_prix"])
    prets = add_origination_spread(load_loans(), hist)
    c_ra, c_df = _coefs("ra_livre"), _coefs("defaut_livre")
    SORTIES.mkdir(parents=True, exist_ok=True)

    sc = pd.read_csv(ROOT / "outputs" / "scenarios" / "scenarios.csv").query("methode == 'quadrature'")
    chemin = {n: sc[sc["scenario"] == n].sort_values("h") for n in ORDRE}
    combis = combinaisons(csens["chocs_pb"], csens.get("variante_choc_long_pb"))
    fut = {"pmms30": np.vstack([chemin[x["taux"]]["pmms30"].to_numpy() + x["choc_pb"] / 100 for x in combis]),
           "pmms15": np.vstack([chemin[x["taux"]]["pmms15"].to_numpy() + x["choc_pb"] / 100 for x in combis]),
           "hpi": np.vstack([chemin[x["macro"]]["hpi"].to_numpy() for x in combis]),
           "chomage": np.vstack([chemin[x["macro"]]["chomage"].to_numpy() for x in combis])}
    marche = Mo.marche_scenarios(hist, arrete, fut)
    etat = Mo.etat_arrete(prets, marche, arrete)

    # stages et incitation de la couche 1 (staging unique, PD pondérée)
    c1 = pd.read_csv(ROOT / "outputs" / "ecl" / "ecl_par_pret.csv.gz", usecols=["loan_id", "stage", "incitation"])
    etat = etat.merge(c1, on="loan_id", how="inner")
    n_ech = int(os.environ.get("ECL_PRETS_ECL", 0))
    if n_ech:
        etat = etat.sample(min(n_ech, len(etat)), random_state=0).reset_index(drop=True)
        print(f"Essai sur {len(etat)} prêts actifs")
    print(f"{len(etat):,}".replace(",", " ") + f" prêts actifs, {len(combis)} projections")

    res = Mo.projeter(etat, marche, c_ra, c_df, arrete, horizon_max=cm["horizon_max"], taille_lot=cm["taille_lot"])
    res = res.merge(etat[["loan_id", "stage", "incitation", "upb_final"]], on="loan_id")
    s2 = res["stage"].to_numpy() == 2
    res["ecl_retenue"] = np.where(s2, res["ecl_vie"], res["ecl12"])
    res["ecl_retenue_modele"] = np.where(s2, res["ecl_vie_modele"], res["ecl12_modele"])
    meta = pd.DataFrame(combis).rename_axis("traj").reset_index()
    tab = res.groupby("traj").apply(agreger).join(meta.set_index("traj"))
    tab = tab.set_index(["taux", "choc_pb", "macro"])

    # 1. Couche 2 : macro centrale, taux du central ± chocs
    c2 = tab.xs(("central", "central"), level=["taux", "macro"]).reset_index().sort_values("choc_pb")
    base = c2.set_index("choc_pb").loc[0]
    for v in ["ecl_vie", "ecl_retenue", "vie_attendue", "pp12"]:
        c2[f"variation_{v}"] = c2[v] / base[v] - 1
    c2.to_csv(SORTIES / "couche2.csv", index=False)

    idx = {(x["taux"], x["choc_pb"], x["macro"]): i for i, x in enumerate(combis)}
    r2 = res[res["traj"].isin([idx[("central", ch, "central")] for ch in c2["choc_pb"]])].copy()
    r2["choc_pb"] = r2["traj"].map({i: k[1] for k, i in idx.items()})
    r2["classe"] = pd.cut(r2["incitation"], bins=CLASSES_INC[0], labels=CLASSES_INC[1])
    r2["pp12_x_enc"] = r2["pp12"] * r2["upb_final"]
    r2["vie_x_enc"] = r2["vie_attendue"] * r2["upb_final"]
    g = r2.groupby(["classe", "choc_pb"], observed=True).agg(ecl_vie=("ecl_vie", "sum"), encours=("upb_final", "sum"),
                                                            pp12=("pp12_x_enc", "sum"), vie=("vie_x_enc", "sum")).reset_index()
    g["pp12"] /= g["encours"]                                   # moyennes pondérées par l'encours
    g["vie"] /= g["encours"]
    g0 = g[g["choc_pb"] == 0].set_index("classe")
    g["variation_ecl_vie"] = g["ecl_vie"] / g["classe"].map(g0["ecl_vie"]).astype(float) - 1
    g["variation_vie"] = g["vie"] / g["classe"].map(g0["vie"]).astype(float) - 1
    c2_inc = g
    c2_inc.to_csv(SORTIES / "couche2_par_incitation.csv", index=False)

    # 2. Décomposition V9
    dec = pd.concat([decomposition(tab, v) for v in ["ecl_vie", "ecl_retenue"]], ignore_index=True)
    dec.to_csv(SORTIES / "decomposition.csv", index=False)

    # 3. Grille 3 × 3 (annexe)
    lab = {-200: "−200 pb", 0: "central", 200: "+200 pb"}
    gr = tab.reset_index()
    gr = gr[(gr["taux"] == "central") & gr["choc_pb"].isin([-200, 0, 200])].copy()
    gr["taux"] = gr["choc_pb"].map(lab)
    gr[["taux", "choc_pb", "macro", "ecl_vie", "ecl_retenue", "vie_attendue", "pp12"]].to_csv(SORTIES / "grille.csv", index=False)

    # Contrôles : sans RA, l'ECL ne dépend pas des taux ; la PD 12 mois non plus (pas de PMMS courant dans la PD, V8)
    sans_ra = c2["ecl_vie_sans_ra"].to_numpy()
    pd12 = c2["pd12_sans_ra"].to_numpy()
    resume = {
        "arrete": str(arrete), "prets": int(len(etat)), "projections": len(combis),
        "controle_sans_ra_max_ecart": float(sans_ra.max() - sans_ra.min()),
        "controle_pd12_max_ecart": float(pd12.max() - pd12.min()),
        # part de l'encours poussée hors du domaine d'incitation observé à l'estimation (2010–2019 : ≤ 1,8 pt)
        "part_encours_hors_domaine": {int(ch): float(etat.loc[etat["incitation"] - ch / 100 > 1.8, "upb_final"].sum()
                                                     / etat["upb_final"].sum()) for ch in c2["choc_pb"]},
        "pmms30_moyen": " / ".join(f"{n} {_fr(chemin[n]['pmms30'].mean(), 2)} %" for n in ORDRE),
        "couche2": c2.set_index("choc_pb")[["ecl_vie", "ecl_retenue", "vie_attendue", "pp12"]].to_dict(orient="index"),
        "decomposition_ecl_vie": dec[dec["mesure"] == "ecl_vie"].set_index("scenario").drop(columns="mesure").to_dict(orient="index"),
    }
    irrbb = irrbb_annexe(c2, c2_inc, csens["irrbb_multiplicateurs_cpr"])
    irrbb.to_csv(SORTIES / "irrbb_annexe.csv", index=False)
    figures(c2, c2_inc, dec, gr, resume, irrbb)
    resume["duree_s"] = round(time.time() - t_debut, 1)
    (SORTIES / "resume_sensibilites.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False, default=float),
                                                       encoding="utf-8")
    print(f"Sensibilités calculées en {time.time() - t_debut:.0f} s → {SORTIES.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
