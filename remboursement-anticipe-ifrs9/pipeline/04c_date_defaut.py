# Créé le 04/12/2026 : étude du moment du défaut (âge du prêt) et du solde au défaut (EAD du moteur ECL).
# Modification 04/12/2026 (fusion) : la figure superpose l'effet de l'âge dans le modèle de défaut livré (splines,
#   autres variables fixées), mis à l'échelle du taux observé hors reports ; colonne profil_modele ajoutée à
#   defaut_par_age.csv.
"""Étape 4c du pipeline : quand le défaut se matérialise, et avec quel solde.

    python pipeline/04c_date_defaut.py

1. Moment du défaut dans la vie du prêt : taux de défaut mensuel selon l'âge du prêt (table de survie, risques
   concurrents), sur toute la base puis hors mois de report d'échéances (fenêtre COVID de config/donnees.yaml :
   ces mois sont retirés de l'exposition et des défauts, comme à l'estimation du modèle livré). Justifie la forme
   de l'âge dans la PD (nœuds de config/modeles.yaml, defaut.noeuds_age).
2. Solde au défaut : le défaut est daté au mois où le retard franchit 90 jours. Pour chaque défaut, on cherche le
   nombre m de mensualités tel que le solde déclaré ce mois-là soit égal, à 0,1 % près, au solde contractuel après
   (âge − m) mensualités. Justifie l'EAD du moteur (config/ifrs9.yaml, section ead : solde au dernier paiement).

Entrées  : base de prêts, config/donnees.yaml (covid), config/modeles.yaml (defaut.noeuds_age, age_max)
Sorties  : outputs/modeles/defaut_par_age.csv          taux mensuels de défaut et de RA par âge, incidence cumulée
           outputs/modeles/defaut_echeances_impayees.csv répartition du nombre de mensualités impayées au défaut
           outputs/modeles/resume_date_defaut.json
           outputs/figures/defaut_date.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ecl_prepay.config import ROOT, charger_config  # noqa: E402
from ecl_prepay.data import load_loans  # noqa: E402
from ecl_prepay.data.loans import yyyymm_to_index  # noqa: E402
from ecl_prepay.data.panel import balance_fraction  # noqa: E402
from ecl_prepay.models.survie import life_table  # noqa: E402

SORTIES = ROOT / "outputs" / "modeles"
AGE_MAX = 150            # mois étudiés : âge maximal du modèle de défaut (au-delà, peu de prêts à risque)
TOLERANCE = 0.001        # écart relatif toléré entre solde déclaré et solde contractuel
M_MAX = 8                # nombre maximal de mensualités impayées cherché


def _fr(x: float, d: int = 1) -> str:
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",").replace("-", "−")


def table_par_age(df: pd.DataFrame, debut: str, fin: str) -> pd.DataFrame:
    """Taux mensuels par âge, avec et sans les mois de report d'échéances (exposition et défauts retirés)."""
    lt = life_table(df["duration"], df["event"], max_t=AGE_MAX)
    dur = df["duration"].astype(int).to_numpy()
    first = yyyymm_to_index(df["first_pay"]).to_numpy()
    rows = np.repeat(np.arange(len(df)), dur)
    age = np.arange(len(rows), dtype=np.int32) - np.repeat(np.cumsum(dur) - dur, dur).astype(np.int32) + 1
    cal = first[rows] + age - 1
    lo, hi = yyyymm_to_index(pd.Series([int(debut.replace("-", ""))])).iloc[0], yyyymm_to_index(pd.Series([int(fin.replace("-", ""))])).iloc[0]
    hors = ~((cal >= lo) & (cal <= hi)) & (age <= AGE_MAX)
    n_hors = np.bincount(age[hors], minlength=AGE_MAX + 1)[1:]
    dernier = np.cumsum(dur) - 1
    ev = df["event"].to_numpy()
    d_def = (ev == 2) & hors[dernier]
    d_hors = np.bincount(age[dernier][d_def], minlength=AGE_MAX + 1)[1:]
    t = lt[["n_risk", "d_def", "h_def", "h_ra", "cif_def"]].copy()
    t["n_risk_hors_reports"] = n_hors
    t["d_def_hors_reports"] = d_hors
    t["h_def_hors_reports"] = np.where(n_hors > 0, d_hors / np.maximum(n_hors, 1), np.nan)
    return t.reset_index()


def echeances_impayees(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Nombre de mensualités impayées au défaut (90 jours) : solde déclaré contre échéancier contractuel."""
    d = df[(df["event"] == 2) & (df["dlq_final"] == "03") & df["upb_final"].gt(0)]
    r, T, a = d["orig_rate"].to_numpy() / 1200, d["orig_term"].to_numpy(), d["duration"].to_numpy()
    m = np.arange(M_MAX + 1)
    solde = np.stack([d["orig_upb"].to_numpy() * balance_fraction(r, T, np.clip(a - j, 0, None)) for j in m], 1)
    ecart = np.abs(d["upb_final"].to_numpy()[:, None] / solde - 1)
    trouve = ecart.min(1) < TOLERANCE
    m_hat = m[ecart.argmin(1)][trouve]
    rep = (pd.Series(m_hat).value_counts().reindex(m, fill_value=0).rename_axis("echeances_impayees")
           .rename("prets").reset_index())
    rep["part"] = rep["prets"] / rep["prets"].sum()
    stats = {"defauts_90j": int(len(d)), "defauts_total": int((df["event"] == 2).sum()),
             "part_statut_90j": float(len(d) / (df["event"] == 2).sum()),
             "part_reconstitues": float(trouve.mean()), "mode": int(rep.loc[rep["prets"].idxmax(), "echeances_impayees"]),
             "moyenne": float(m_hat.mean()), "part_2_a_4": float(rep.loc[rep["echeances_impayees"].between(2, 4), "part"].sum())}
    return rep, stats


def profil_modele(coefs: pd.Series, ages: np.ndarray, age_max: float) -> np.ndarray:
    """Contribution de l'âge au log-odds du défaut dans le modèle livré (splines linéaires), autres variables fixées."""
    a = np.minimum(np.asarray(ages, dtype=float), age_max)
    f = coefs.get("age", 0.0) * a
    for nom, b in coefs.items():
        if nom.startswith("age_>"):
            f = f + b * np.maximum(0.0, a - float(nom[5:]))
    return f


def figure(t: pd.DataFrame, rep: pd.DataFrame, r: dict, noeuds: list[int]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as mticker
    from ecl_prepay.reporting import EVENT_COLORS, MUTED, lecture, note, savefig, set_style
    set_style()
    ORANGE, GRIS = EVENT_COLORS["défaut"], "#898781"
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8), gridspec_kw={"width_ratios": [1.6, 1]})

    ax = axes[0]
    lisse = lambda s: s.rolling(6, center=True, min_periods=3).mean()
    ax.plot(t["anciennete"], 100 * lisse(t["h_def"]), color=GRIS, lw=1.4, ls="--", label="toute la base")
    ax.plot(t["anciennete"], 100 * lisse(t["h_def_hors_reports"]), color=ORANGE, lw=2.2,
            label="hors mois de report d'échéances (COVID)")
    if "profil_modele" in t:
        ax.plot(t["anciennete"], 100 * t["profil_modele"], color="#0b0b0b", lw=1.3, ls=(0, (5, 3)),
                label="effet de l'âge dans le modèle (autres variables fixées)")
    for k in noeuds:
        ax.axvline(k, color="#52514e", lw=0.9, ls=(0, (2, 3)), zorder=0)
    ax.text(noeuds[-1] + 1.5, 0.004, "nœuds de l'âge dans la PD (6, 12, 24, 48, 84 mois)", fontsize=8.5, color="#52514e",
            va="bottom")
    pic = r["age_pic_hors_reports"]
    note(ax, f"pic vers {pic} mois\n({_fr(100 * r['h_pic_hors_reports'], 3)} % par mois)",
         (pic, 100 * r["h_pic_hors_reports"]), xytext=(25, 12))
    ax.set_xlim(0, t["anciennete"].max())
    ax.set_xticks(range(0, int(t["anciennete"].max()) + 1, 12))
    ax.set_xlabel("âge du prêt (mois depuis le 1er paiement)")
    ax.set_ylabel("taux de défaut mensuel (%)")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: _fr(v, 2)))
    ax.set_title("Quand le défaut arrive dans la vie du prêt (moyenne mobile 6 mois)", loc="left")
    ax.legend(fontsize=9, loc="upper right", frameon=True, facecolor="white", framealpha=0.95, edgecolor="#c3c2b7")

    ax = axes[1]
    rr = rep[rep["echeances_impayees"] <= 7]
    couleurs = [ORANGE if m == r["mode"] else "#f4b393" for m in rr["echeances_impayees"]]
    bars = ax.bar(rr["echeances_impayees"].astype(str), 100 * rr["part"], color=couleurs, edgecolor="white")
    for b, v in zip(bars, rr["part"]):
        if v > 0.005:
            ax.text(b.get_x() + b.get_width() / 2, 100 * v, _fr(100 * v, 0) + " %", ha="center", va="bottom", fontsize=9)
    ax.set_xlabel("mensualités impayées au franchissement des 90 jours")
    ax.set_ylabel("part des défauts reconstitués (%)")
    ax.set_title("Solde au défaut : figé au dernier paiement", loc="left")
    ax.set_ylim(0, 100 * rr["part"].max() * 1.18)
    fig.tight_layout()
    lecture(fig, f"le défaut est rare la première année, culmine vers {pic} mois puis décroît ; au franchissement des "
                 f"90 jours, le solde déclaré est celui de l'échéancier {r['mode']} mensualités plus tôt pour "
                 f"{_fr(100 * rep.loc[rep['echeances_impayees'] == r['mode'], 'part'].item(), 0)} % des défauts "
                 f"reconstitués : l'EAD du moteur est le solde au dernier paiement.", largeur=175)
    savefig(fig, "defaut_date")
    plt.close(fig)


def main() -> int:
    cfg_d = charger_config("donnees")["covid"]
    cfg_m = charger_config("modeles")["defaut"]
    df = load_loans()
    SORTIES.mkdir(parents=True, exist_ok=True)

    t = table_par_age(df, cfg_d["debut"], cfg_d["fin"])
    coefs = pd.read_csv(SORTIES / "defaut_livre_coefficients.csv", index_col=0)["coef"]
    f = profil_modele(coefs, t["anciennete"].to_numpy(), cfg_m["age_max"])
    poids_ = t["n_risk_hors_reports"].to_numpy(dtype=float)
    h_ = t["h_def_hors_reports"].fillna(0).to_numpy()
    t["profil_modele"] = np.exp(f) * np.average(h_, weights=poids_) / np.average(np.exp(f), weights=poids_)
    t.to_csv(SORTIES / "defaut_par_age.csv", index=False)
    rep, st = echeances_impayees(df)
    rep.to_csv(SORTIES / "defaut_echeances_impayees.csv", index=False)

    h = t.set_index("anciennete")
    lisse = h["h_def_hors_reports"].rolling(6, center=True, min_periods=3).mean()
    zone = lisse.loc[:120]
    cif = h["cif_def"]
    r = {"age_pic_hors_reports": int(zone.idxmax()), "h_pic_hors_reports": float(zone.max()),
         "h_moyen_an1_hors_reports": float(h.loc[1:12, "d_def_hors_reports"].sum() / h.loc[1:12, "n_risk_hors_reports"].sum()),
         "h_moyen_an3_5_hors_reports": float(h.loc[25:60, "d_def_hors_reports"].sum() / h.loc[25:60, "n_risk_hors_reports"].sum()),
         "h_moyen_an8_10_hors_reports": float(h.loc[85:120, "d_def_hors_reports"].sum() / h.loc[85:120, "n_risk_hors_reports"].sum()),
         "cif_def_12": float(cif.loc[12]), "cif_def_36": float(cif.loc[36]), "cif_def_60": float(cif.loc[60]),
         "cif_def_120": float(cif.loc[120]), "part_cif_120_avant_12": float(cif.loc[12] / cif.loc[120]),
         "noeuds_age": cfg_m["noeuds_age"], "age_max_modele": cfg_m["age_max"],
         "fenetre_reports": [cfg_d["debut"], cfg_d["fin"]], **st}
    r["rapport_an3_5_an1"] = r["h_moyen_an3_5_hors_reports"] / r["h_moyen_an1_hors_reports"]
    with open(SORTIES / "resume_date_defaut.json", "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)
    figure(t, rep, r, cfg_m["noeuds_age"])
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
