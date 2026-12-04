# Créé le 29/11/2026 (Phase 8) : point de comparaison naïf et sensibilités des hypothèses d'expert.
# Modification 04/12/2026 : deux variantes d'EAD ajoutées aux sensibilités (ancienne convention : solde en début du
#   mois du défaut ; solde au dernier paiement sans les intérêts courus), pour isoler l'effet de la date du défaut.
"""Étape 5b du pipeline : ce que le modèle de RA apporte, et ce que pèsent les hypothèses d'expert.

    python pipeline/05b_robustesse.py
    ECL_PRETS_ECL=20000 python pipeline/05b_robustesse.py     # essai rapide sur un échantillon de prêts actifs

1. Point de comparaison « RA constant » : même moteur, mêmes scénarios, mêmes stages, mais un hasard mensuel de RA
   identique pour tous les prêts et tous les mois, égal au taux historique du portefeuille (remboursements anticipés
   / mois d'exposition, toutes générations), soit l'équivalent d'un CPR constant. Projeté aussi sous ±200 pb.
2. Sensibilités : LGD (frais et décote, valeurs basses et hautes de config/ifrs9.yaml, lgd.sensibilite, prises
   ensemble), ajustement au chômage (multiplicateurs de config/ifrs9.yaml, ajustement_chomage.sensibilite) et
   convention d'EAD (config/ifrs9.yaml, section ead).

Les stages sont ceux de S5 (staging unique) ; l'ECL retenue applique ces stages, l'ECL pondérée les poids de S5.

Entrées  : base de prêts, outputs/scenarios/scenarios.csv, outputs/modeles/, outputs/ecl/ (S5), outputs/sensibilites/ (S6)
Sorties  : outputs/robustesse/comparaison_naif.csv, sensibilites_hypotheses.csv, resume_robustesse.json
           outputs/figures/robustesse_naif.png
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

SORTIES = ROOT / "outputs" / "robustesse"
ORDRE = ["favorable", "central", "adverse"]


def _fr(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}".replace(".", ",").replace("-", "−")


def _coefs(nom: str) -> pd.Series:
    return pd.read_csv(ROOT / "outputs" / "modeles" / f"{nom}_coefficients.csv", index_col=0)["coef"]


def hasard_ra_historique(prets: pd.DataFrame) -> float:
    """Taux mensuel moyen de RA du portefeuille : remboursements anticipés / mois d'exposition (toutes générations)."""
    return float(prets["prepaid"].sum() / prets["duration"].sum())


def resumer(res: pd.DataFrame, stages: pd.Series, poids: dict, noms: list[str]) -> pd.DataFrame:
    """ECL par trajectoire (à vie, retenue avec les stages de S5), PP12 et durée de vie pondérées par l'encours."""
    r = res.join(stages, on="loan_id")
    r["ecl_retenue"] = np.where(r["stage"] == 2, r["ecl_vie"], r["ecl12"])
    w = r["upb_final"]
    g = r.assign(pp12_w=r["pp12"] * w, vie_w=r["vie_attendue"] * w).groupby("traj")
    t = g.agg(ecl_vie=("ecl_vie", "sum"), ecl_retenue=("ecl_retenue", "sum"), ecl_vie_sans_ra=("ecl_vie_sans_ra", "sum"),
              pp12=("pp12_w", "sum"), vie=("vie_w", "sum"), encours=("upb_final", "sum"))
    t["pp12"] /= t["encours"]
    t["vie_ans"] = t["vie"] / t["encours"] / 12
    t["trajectoire"] = [noms[i] for i in t.index]
    out = t.drop(columns="vie").reset_index(drop=True)
    pond = out[out["trajectoire"].isin(ORDRE)].set_index("trajectoire")
    if len(pond) == 3:
        ligne = {c: float(sum(poids[s] * pond.loc[s, c] for s in ORDRE)) for c in ["ecl_vie", "ecl_retenue", "ecl_vie_sans_ra", "pp12", "vie_ans"]}
        ligne.update({"trajectoire": "pondéré", "encours": float(pond["encours"].iloc[0])})
        out = pd.concat([out, pd.DataFrame([ligne])], ignore_index=True)
    return out


def figure(comp: pd.DataFrame, resume: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ecl_prepay.reporting import lecture, savefig, set_style
    set_style()
    GRIS, BLEU, ORANGE = "#898781", "#2a78d6", "#eb6834"
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), gridspec_kw={"width_ratios": [1, 1.3]})
    ax = axes[0]
    c = comp[comp["trajectoire"] == "central"].set_index("approche")
    val = [c.loc["modèle", "ecl_vie_sans_ra"], c.loc["RA constant", "ecl_vie"], c.loc["modèle", "ecl_vie"]]
    lab = ["sans RA", "RA constant\n(CPR historique)", "modèle de RA"]
    bars = ax.bar(lab, np.array(val) / 1e6, color=[GRIS, ORANGE, BLEU], width=0.6, edgecolor="white")
    for b, v in zip(bars, val):
        ax.text(b.get_x() + b.get_width() / 2, v / 1e6, _fr(v / 1e6) + " M$", ha="center", va="bottom", fontsize=10)
    ax.set_ylabel("ECL à vie, scénario central (M$)")
    ax.set_title("Trois façons de traiter le RA", loc="left")
    ax.set_ylim(0, max(val) / 1e6 * 1.15)
    ax = axes[1]
    for appr, coul in [("RA constant", ORANGE), ("modèle", BLEU)]:
        d = comp[(comp["approche"] == appr) & comp["trajectoire"].str.startswith("central")].sort_values("choc_pb")
        ax.plot(d["choc_pb"], d["ecl_vie"] / 1e6, marker="o", lw=2, color=coul,
                label="RA constant (CPR historique)" if appr == "RA constant" else "modèle de RA")
        for _, r in d.iterrows():
            ax.text(r["choc_pb"], r["ecl_vie"] / 1e6, " " + _fr(r["ecl_vie"] / 1e6), fontsize=9, va="bottom")
    ax.set_xticks([-200, 0, 200], ["−200 pb", "central", "+200 pb"])
    ax.set_xlim(-240, 265)
    ax.set_ylabel("ECL à vie (M$)")
    ax.set_title("Sensibilité aux taux (macro centrale)", loc="left")
    ax.legend(fontsize=9, loc="upper left")
    fig.tight_layout()
    lecture(fig, f"un CPR constant de {_fr(100 * resume['cpr_historique'])} % donne une ECL à vie de "
                 f"{_fr(resume['ecl_vie_naif_central'] / 1e6)} M$ contre {_fr(resume['ecl_vie_modele_central'] / 1e6)} M$ "
                 f"avec le modèle, et il ne réagit pas aux taux : il ignore la position du portefeuille face au marché.",
            largeur=170)
    savefig(fig, "robustesse_naif")
    plt.close(fig)


def main() -> int:
    t_debut = time.time()
    warnings.filterwarnings("ignore")
    cfg = charger_config("ifrs9")
    cm = cfg["moteur"]
    arrete = pd.Period(str(END_OBS), "M")
    hist = load_market(indice_prix=charger_config("modeles")["estimation"]["indice_prix"])
    base = load_loans()
    prets = add_origination_spread(base, hist)
    c_ra, c_df = _coefs("ra_livre"), _coefs("defaut_livre")
    SORTIES.mkdir(parents=True, exist_ok=True)

    sc = pd.read_csv(ROOT / "outputs" / "scenarios" / "scenarios.csv").query("methode == 'quadrature'")
    poids = sc.groupby("scenario")["poids"].first().to_dict()
    chemin = {n: sc[sc["scenario"] == n].sort_values("h") for n in ORDRE}

    def marche_pour(combis):
        fut = {v: np.vstack([chemin[t][v].to_numpy() + (ch / 100 if v.startswith("pmms") else 0) for t, ch in combis])
               for v in ["pmms30", "pmms15", "hpi", "chomage"]}
        return Mo.marche_scenarios(hist, arrete, fut)

    m3 = marche_pour([(s, 0) for s in ORDRE])
    etat = Mo.etat_arrete(prets, m3, arrete)
    c1 = pd.read_csv(ROOT / "outputs" / "ecl" / "ecl_par_pret.csv.gz", usecols=["loan_id", "stage"])
    etat = etat.merge(c1, on="loan_id", how="inner")
    n_ech = int(os.environ.get("ECL_PRETS_ECL", 0))
    if n_ech:
        etat = etat.sample(min(n_ech, len(etat)), random_state=0).reset_index(drop=True)
        print(f"Essai sur {len(etat)} prêts actifs")
    stages = etat.set_index("loan_id")["stage"]
    enc = etat[["loan_id", "upb_final"]]
    kw = dict(horizon_max=cm["horizon_max"], taille_lot=cm["taille_lot"])

    def projeter(marche, noms, **opt):
        r = Mo.projeter(etat, marche, c_ra, c_df, arrete, **kw, **opt).merge(enc, on="loan_id")
        return resumer(r, stages, poids, noms)

    # 1. RA constant (CPR historique), 3 scénarios + chocs de ±200 pb en macro centrale
    h0 = hasard_ra_historique(base)
    noms5 = ORDRE + ["central −200 pb", "central +200 pb"]
    naif = projeter(marche_pour([(s, 0) for s in ORDRE] + [("central", -200), ("central", 200)]), noms5, h_ra_constant=h0)
    naif.insert(0, "approche", "RA constant")
    # le modèle : sorties de S5 (pondéré, scénarios) et de S6 (chocs), mêmes stages
    syn = pd.read_csv(ROOT / "outputs" / "ecl" / "ecl_synthese.csv")
    c2 = pd.read_csv(ROOT / "outputs" / "sensibilites" / "couche2.csv").set_index("choc_pb")
    comp_rows = []
    for _, r in naif.iterrows():
        ch = -200 if "−200" in r["trajectoire"] else (200 if "+200" in r["trajectoire"] else 0)
        comp_rows.append({"approche": "RA constant", "trajectoire": r["trajectoire"], "choc_pb": ch if r["trajectoire"].startswith("central") else 0,
                          "ecl_vie": r["ecl_vie"], "ecl_retenue": r["ecl_retenue"], "ecl_vie_sans_ra": r["ecl_vie_sans_ra"],
                          "pp12": r["pp12"], "vie_ans": r["vie_ans"]})
    comp = pd.DataFrame(comp_rows)
    if not n_ech:   # valeurs du modèle sur la base complète
        mod = []
        for s in ORDRE + ["pondéré"]:
            x = syn[syn["scenario"] == s].iloc[0]
            mod.append({"approche": "modèle", "trajectoire": s, "choc_pb": 0, "ecl_vie": x["ecl_vie"], "ecl_retenue": x["ecl_retenue"],
                        "ecl_vie_sans_ra": x["ecl_vie_sans_ra"], "pp12": np.nan, "vie_ans": np.nan})
        for ch in (-200, 200):
            mod.append({"approche": "modèle", "trajectoire": f"central {ch:+d} pb".replace("-", "−"), "choc_pb": ch,
                        "ecl_vie": c2.loc[ch, "ecl_vie"], "ecl_retenue": c2.loc[ch, "ecl_retenue"],
                        "ecl_vie_sans_ra": c2.loc[ch, "ecl_vie_sans_ra"], "pp12": c2.loc[ch, "pp12"], "vie_ans": c2.loc[ch, "vie_attendue"] / 12})
        comp = pd.concat([comp, pd.DataFrame(mod)], ignore_index=True)
        cen = comp[(comp["approche"] == "modèle") & (comp["trajectoire"] == "central")].index
        comp.loc[cen, "pp12"] = c2.loc[0, "pp12"]
        comp.loc[cen, "vie_ans"] = c2.loc[0, "vie_attendue"] / 12
    comp["choc_pb"] = [(-200 if "−200" in t else 200 if "+200" in t else 0) if t.startswith("central") else 0 for t in comp["trajectoire"]]
    comp.to_csv(SORTIES / "comparaison_naif.csv", index=False)

    # 2. Sensibilités des hypothèses d'expert (3 scénarios, pondérées)
    sens = cfg["lgd"]["sensibilite"]
    variantes = [("LGD basse (frais et décote bas)", dict(lgd_params={"frais": sens["frais"][0], "decote": sens["decote"][0]})),
                 ("LGD haute (frais et décote hauts)", dict(lgd_params={"frais": sens["frais"][1], "decote": sens["decote"][1]}))]
    variantes += [(f"ajustement chômage × {_fr(m, 2)} par point", dict(multiplicateur=m)) for m in cfg["ajustement_chomage"]["sensibilite"]]
    variantes += [("EAD en début du mois du défaut (ancienne convention)",
                   dict(ead_params={"echeances_impayees": 1, "interets_courus": False})),
                  ("EAD au dernier paiement, sans intérêts courus", dict(ead_params={"interets_courus": False}))]
    lignes = []
    for nom, opt in variantes:
        r = projeter(m3, ORDRE, **opt)
        p = r[r["trajectoire"] == "pondéré"].iloc[0]
        lignes.append({"variante": nom, "ecl_retenue": p["ecl_retenue"], "ecl_vie": p["ecl_vie"]})
    sh = pd.DataFrame(lignes)
    if not n_ech:
        ref = syn[syn["scenario"] == "pondéré"].iloc[0]
        sh = pd.concat([pd.DataFrame([{"variante": "hypothèses retenues", "ecl_retenue": ref["ecl_retenue"], "ecl_vie": ref["ecl_vie"]}]), sh],
                       ignore_index=True)
        sh["ecart_retenue"] = sh["ecl_retenue"] / sh.loc[0, "ecl_retenue"] - 1
        sh["ecart_vie"] = sh["ecl_vie"] / sh.loc[0, "ecl_vie"] - 1
    sh.to_csv(SORTIES / "sensibilites_hypotheses.csv", index=False)

    resume = {"arrete": str(arrete), "prets": int(len(etat)), "hasard_ra_historique": h0,
              "cpr_historique": 1 - (1 - h0) ** 12}
    if not n_ech:
        g = comp.set_index(["approche", "trajectoire"])
        resume.update({"ecl_vie_naif_central": float(g.loc[("RA constant", "central"), "ecl_vie"]),
                       "ecl_vie_modele_central": float(g.loc[("modèle", "central"), "ecl_vie"]),
                       "ecl_retenue_naif_pondere": float(g.loc[("RA constant", "pondéré"), "ecl_retenue"]),
                       "ecl_retenue_modele_pondere": float(g.loc[("modèle", "pondéré"), "ecl_retenue"])})
        figure(comp, resume)
    resume["duree_s"] = round(time.time() - t_debut, 1)
    (SORTIES / "resume_robustesse.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Robustesse calculée en {time.time() - t_debut:.0f} s → {SORTIES.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
