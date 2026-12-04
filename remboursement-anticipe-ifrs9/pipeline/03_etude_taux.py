# Modifications 29/11/2026 (5) : phrases de lecture des figures taux_regimes, taux_portefeuille et
#   taux_incitation_arrete construites à partir des chiffres calculés (plus aucun chiffre écrit à la main).
# Modifications 29/11/2026 (4) : incitation calculée avec le PMMS de même durée interpolé entre 15 et 30 ans, nœud
#   20 ans calé sur la tarification à l'octroi (market/incitation.py, accord de Youss) ; contrôle recalculé à chaque
#   exécution (controle_pmms20.csv) et figure taux_controle_pmms20.
# Modifications 29/11/2026 (3) : figure de synthèse taux_synthese (historique du PMMS 30 ans, éventail du
#   générateur, 3 scénarios IFRS 9 pondérés, sensibilités de taux ±200 pb autour du central).
# Modifications 29/11/2026 (2) : corrélations taux / chômage / prix selon le régime (V2) et distribution des
#   variations du PMMS à 1 et 3 ans (V4), comparées aux trajectoires du BVAR ; figures taux_correlations et
#   taux_variations ; phrases de lecture construites à partir des chiffres calculés.
# Modifications 29/11/2026 : figures refaites avec seaborn (lineplot, histplot), commentaires encadrés et
#   phrase « Lecture : … » sous chaque figure ; aucun calcul modifié.
"""Étape 3 du pipeline : étude des taux (régimes du PMMS et position du portefeuille à taux fixe).

    python pipeline/03_etude_taux.py

Entrées  : data/external/fred/ (PMMS 30 et 15 ans), base de prêts, config/etude_taux.yaml
Sorties  : outputs/taux/
             cycles_pmms.csv               phases de hausse et de baisse du PMMS 30 ans depuis 1971
             regimes_markov.csv            régimes de Markov (2 et 3 régimes) sur les variations mensuelles
             regimes_probabilites.csv      probabilité de chaque régime, mois par mois (modèle retenu par BIC)
             position_portefeuille.csv     taux du stock, PMMS de référence, parts par niveau d'incitation
             incitation_arrete.csv         distribution de l'incitation des prêts actifs à la date d'arrêté
             part_monnaie_selon_pmms.csv   part de l'encours dans la monnaie selon le niveau du PMMS 30 ans
             correlations_regimes.csv      corrélations des variations (taux, chômage, prix) : ensemble, calme, agité
             correlations_decalees.csv     corrélation de ΔPMMS(t) avec Δchômage(t+k) et Δprix(t+k)
             episodes.csv                  variations des trois séries en 2008, 2020 et 2022–2023
             taux_selon_chomage.csv        ΔPMMS sur 12 mois selon la variation du chômage : histoire et BVAR
             variations_pmms.csv           quantiles des variations du PMMS à 1 et 3 ans : histoire et BVAR
             variations_selon_niveau.csv   variations à 1 an selon le niveau du PMMS au départ
             controle_pmms20.csv           poids implicite du PMMS 30 ans à l'octroi par durée (calage du nœud 20 ans)
             resume_taux.json
           outputs/figures/taux_synthese.png (historique + éventail des scénarios), taux_controle_pmms20.png,
                           taux_regimes.png, taux_portefeuille.png, taux_incitation_arrete.png,
                           taux_correlations.png, taux_variations.png
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ecl_prepay.config import END_OBS, ROOT, charger_config  # noqa: E402
from ecl_prepay.data import load_loans  # noqa: E402
from ecl_prepay.market.macro import _mensuel, load_macro  # noqa: E402
from ecl_prepay.market import regimes as R  # noqa: E402
from ecl_prepay.market.incitation import poids_implicite  # noqa: E402

SORTIES = ROOT / "outputs" / "taux"
GROUPES_GENERATION = {"2010–2019": (2010, 2019), "2020–2021": (2020, 2021), "2022–2026": (2022, 2026)}
COULEURS_GEN = {"2010–2019": "#2a78d6", "2020–2021": "#eb6834", "2022–2026": "#1baf7a"}   # ordre catégoriel du projet


def _agreger(pos: pd.DataFrame, colonnes: list) -> pd.DataFrame:
    """Parts pondérées par l'encours de chaque groupe de durée → portefeuille entier."""
    p = pos[pos["ponderation"] == "montant"].copy()
    tot = p.groupby("mois")["encours"].transform("sum")
    for c in colonnes:
        p[c] = p[c] * p["encours"] / tot
    return p.groupby("mois")[colonnes].sum()


def _fr(x: float, d: int) -> str:
    """Nombre à la française (virgule décimale)."""
    return f"{x:.{d}f}".replace(".", ",").replace("-", "−")


def figures(m30, cyc, probas, pos, actifs, courbe, arrete_ref, cfg, resume):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as mtick
    import seaborn as sns
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    set_style()
    pct = mtick.PercentFormatter(1, decimals=0)
    pf = cfg["portefeuille"]
    s_monnaie, s_verrou = pf["dans_la_monnaie"], pf["verrouille"]
    BLEU, ORANGE, HAUSSE, BAISSE = "#2a78d6", "#eb6834", "#fbe0d3", "#e4eefb"

    # ── 1. Cycles et régimes du PMMS 30 ans ─────────────────────────────────────────────────────────────────────
    fig, axes = plt.subplots(2, 1, figsize=(13, 7.2), sharex=True, gridspec_kw={"height_ratios": [2.3, 1]})
    ax = axes[0]
    for _, r in cyc.iterrows():
        ax.axvspan(r["debut"].to_timestamp(), r["fin"].to_timestamp(), color=HAUSSE if r["sens"] == "hausse" else BAISSE, lw=0)
    d = pd.DataFrame({"mois": m30.index.to_timestamp(), "pmms": m30.to_numpy()})
    sns.lineplot(data=d, x="mois", y="pmms", ax=ax, color=INK_2, lw=1.4)
    pic = m30.idxmax()
    note(ax, f"pic de {_fr(m30.max(), 1)} % ({pic.year})", (pic.to_timestamp(), m30.max()), xytext=(14, -4), va="top")
    creux = m30.loc["2015":].idxmin()
    note(ax, f"plus bas historique : {_fr(m30.loc[creux], 2)} % ({creux.strftime('%m/%Y')})",
         (creux.to_timestamp(), m30.loc[creux]), xytext=(-60, 75), ha="right", va="bottom")
    grande = cyc.loc[cyc[cyc["sens"] == "hausse"].query("debut >= @pd.Period('2000-01', 'M')")["amplitude"].idxmax()]
    note(ax, f"+{_fr(grande['amplitude'], 1)} pt en {grande['duree_mois']} mois\n({grande['debut'].strftime('%m/%Y')} → "
             f"{grande['fin'].strftime('%m/%Y')}) :\nla hausse la plus rapide depuis 1981",
         (grande["fin"].to_timestamp(), grande["niveau_fin"]), xytext=(-30, 40), ha="right")
    for date, texte in [(cfg["markov"]["debut"], "début des données\ndu générateur"), (pf["debut"], "début du\nportefeuille")]:
        x = pd.Period(date, "M").to_timestamp()
        ax.axvline(x, color=MUTED, lw=1, ls="--")
        note(ax, texte, (x, 16.5), xytext=(6, 0), va="center", fleche=False, couleur=INK_2)
    ax.set(xlabel="", ylabel="PMMS 30 ans (%)")
    ax.set_title("Taux immobilier fixe à 30 ans depuis 1971 : phases de hausse (orangé) et de baisse (bleuté) "
                 "d'au moins 1 point", loc="left")
    ax = axes[1]
    hv = probas.iloc[:, -1]
    ax.fill_between(hv.index.to_timestamp(), 0, hv.to_numpy(), color=ORANGE, alpha=0.6, lw=0)
    ax.set(ylim=(0, 1), ylabel="probabilité", xlabel="")
    ax.yaxis.set_major_formatter(pct)
    ax.set_title("Probabilité d'être dans le régime « agité » (fortes variations mensuelles), modèle de Markov à 2 régimes",
                 loc="left")
    fig.tight_layout()
    rc, rm = resume["cycles"], resume["markov"]
    hm, bm = rc["hausse_mediane"], rc["baisse_mediane"]
    periode_max, part_max = max(rm["part_mois_regime_agite"].items(), key=lambda kv: kv[1])
    lecture(fig, f"depuis 1971, le taux a connu {rc['phases_completes']} phases complètes d'au moins 1 point : des hausses "
                 f"plutôt courtes (médiane {'+' if hm['amplitude'] > 0 else ''}{_fr(hm['amplitude'], 1)} pt en {hm['duree_mois']:.0f} mois) "
                 f"et des baisses plus longues (médiane {_fr(bm['amplitude'], 1)} pt en {bm['duree_mois']:.0f} mois). "
                 f"En régime agité, le taux varie d'environ {_fr(rm['ecart_type_pt_mois'][-1], 2)} pt par mois, contre "
                 f"{_fr(rm['ecart_type_pt_mois'][0], 2)} pt en régime calme ; ce régime a occupé {_pct(part_max)} des mois en "
                 f"{periode_max}, la plus forte proportion depuis 1991 : c'est cette instabilité que les scénarios doivent couvrir.")
    savefig(fig, "taux_regimes")
    plt.close(fig)

    # ── 2. Le portefeuille face au marché, 2010–2026 ────────────────────────────────────────────────────────────
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 5.2))
    ax = axes[0]
    g = pos[(pos["ponderation"] == "montant") & (pos["groupe"] == "21 à 30 ans")].set_index("mois")
    t = g.index.to_timestamp()
    au_dessus = g["taux_moyen_stock"] >= g["pmms_reference"]
    ax.fill_between(t, g["pmms_reference"], g["taux_moyen_stock"], where=au_dessus, color=BAISSE, lw=0, interpolate=True)
    ax.fill_between(t, g["pmms_reference"], g["taux_moyen_stock"], where=~au_dessus, color=HAUSSE, lw=0, interpolate=True)
    d = pd.concat([pd.DataFrame({"mois": t, "taux": g["taux_moyen_stock"].to_numpy(), "série": "taux moyen des prêts en portefeuille"}),
                   pd.DataFrame({"mois": t, "taux": g["pmms_reference"].to_numpy(), "série": "taux du marché (PMMS 30 ans)"})], ignore_index=True)
    sns.lineplot(data=d, x="mois", y="taux", hue="série", palette=[BLEU, INK_2], ax=ax)
    sns.move_legend(ax, "upper left", title=None, fontsize=9)
    m1, m2 = pd.Period("2020-06", "M"), pd.Period("2024-06", "M")
    note(ax, "zone bleue : le marché est sous le taux des prêts,\nrefinancer est rentable",
         (m1.to_timestamp(), (g.at[m1, "taux_moyen_stock"] + g.at[m1, "pmms_reference"]) / 2),
         xytext=(-60, -48), ha="right", va="top")
    note(ax, "zone orangée : le marché est au-dessus,\nles emprunteurs gardent leur prêt",
         (m2.to_timestamp(), (g.at[m2, "taux_moyen_stock"] + g.at[m2, "pmms_reference"]) / 2),
         xytext=(-150, 25), ha="right", va="bottom")
    ax.set_ylim(2.2, 8.4)
    ax.set(xlabel="", ylabel="taux (%)")
    ax.set_title("Taux des prêts à 30 ans en portefeuille et taux du marché", loc="left")

    ax = axes[1]
    a = _agreger(pos, ["part_incitation_sup_+0.5", "part_incitation_inf_-2"])
    t = a.index.to_timestamp()
    d = pd.concat([pd.DataFrame({"mois": t, "part": a["part_incitation_sup_+0.5"].to_numpy(),
                                 "série": f"dans la monnaie (taux du prêt > marché + {s_monnaie:.1f} pt)".replace(".", ",")}),
                   pd.DataFrame({"mois": t, "part": a["part_incitation_inf_-2"].to_numpy(),
                                 "série": f"verrouillé (taux du prêt < marché − {abs(s_verrou):g} pt)"})], ignore_index=True)
    sns.lineplot(data=d, x="mois", y="part", hue="série", palette=[BLEU, ORANGE], ax=ax)
    sns.move_legend(ax, "upper left", title=None, fontsize=9)
    mon, ver = a["part_incitation_sup_+0.5"], a["part_incitation_inf_-2"]
    m_max = mon.loc[:pd.Period("2021-12", "M")].idxmax()          # pic de la part dans la monnaie avant la hausse
    v_max = ver.idxmax()                                           # pic de la part verrouillée
    for p_, v, texte, dx, dy in [
        (m_max, mon[m_max], f"{m_max.strftime('%m/%Y')} : {_pct(mon[m_max])} de l'encours\na intérêt à refinancer", -70, 12),
        (v_max, ver[v_max], f"{v_max.strftime('%m/%Y')} : {_pct(ver[v_max])} de l'encours\nest verrouillé", 30, 8)]:
        note(ax, texte, (p_.to_timestamp(), v), xytext=(dx, dy), ha="right" if dx < 0 else "left", va="bottom")
    # valeurs à la date d'arrêté, en bout de courbe
    for col, coul, nom in [("part_incitation_sup_+0.5", BLEU, "dans la monnaie"), ("part_incitation_inf_-2", ORANGE, "verrouillé")]:
        v = a[col].iloc[-1]
        ax.annotate(f"{v:.0%}".replace("%", " %") + f"\n{nom}", (t[-1], v), xytext=(6, 0), textcoords="offset points",
                    fontsize=9, color=coul, fontweight="bold", va="center")
    ax.set_xlim(right=pd.Timestamp("2028-06-01"))
    ax.set(ylim=(0, 1.28), xlabel="", ylabel="part de l'encours")
    ax.set_yticks(np.arange(0, 1.01, 0.2))
    ax.yaxis.set_major_formatter(pct)
    ax.set_title("Part de l'encours qui a intérêt à refinancer, et part verrouillée", loc="left")
    fig.tight_layout()
    peu = (f"{_pct(mon[v_max])} seulement de l'encours a intérêt à refinancer" if mon[v_max] >= 0.01
           else "presque aucun prêt n'a intérêt à refinancer")
    lecture(fig, f"jusqu'en 2021, le marché passe régulièrement sous le taux des prêts et une large part de l'encours a "
                 f"intérêt à refinancer (jusqu'à {_pct(mon[m_max])} en {m_max.strftime('%m/%Y')}). La hausse de 2022–2023 "
                 f"inverse la situation : en {v_max.strftime('%m/%Y')}, {peu} et {_pct(ver[v_max])} de l'encours est verrouillé. Depuis, le renouvellement du portefeuille par des prêts "
                 f"à taux élevés fait remonter la part dans la monnaie ({_pct(mon.iloc[-1])} en {mon.index[-1].strftime('%m/%Y')}).")
    savefig(fig, "taux_portefeuille")
    plt.close(fig)

    # ── 3. À la date d'arrêté : qui a intérêt à refinancer, et que se passerait-il si les taux baissaient ? ───────
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 5.2))
    ax = axes[0]
    bornes = np.arange(-4.5, 3.01, 0.25)
    d = actifs.reset_index(drop=True)
    d = d.assign(poids=d["upb_final"] / d["upb_final"].sum(),
                      generation=pd.cut(d["vintage"], [v[0] - 1 for v in GROUPES_GENERATION.values()] + [9999],
                                        labels=list(GROUPES_GENERATION)).astype(str))
    ax.axvspan(bornes[0], s_verrou, color=HAUSSE, lw=0, zorder=0)
    ax.axvspan(s_monnaie, bornes[-1], color=BAISSE, lw=0, zorder=0)
    sns.histplot(data=d, x="incitation", weights="poids", hue="generation", hue_order=list(GROUPES_GENERATION),
                 palette=COULEURS_GEN, multiple="stack", bins=list(bornes), edgecolor="white", linewidth=0.8, alpha=1, ax=ax)
    sns.move_legend(ax, "upper center", bbox_to_anchor=(0.41, 0.8), title="génération du prêt", fontsize=9, title_fontsize=9)
    haut = ax.get_ylim()[1] * 1.12
    ax.set_ylim(0, haut)
    part_v = d.loc[d["incitation"] < s_verrou, "poids"].sum()
    part_m = d.loc[d["incitation"] > s_monnaie, "poids"].sum()
    note(ax, f"verrouillé : {part_v:.0%}".replace("%", " %") + "\n(taux du prêt < marché − 2 pt)",
         ((bornes[0] + s_verrou) / 2, haut * 0.97), xytext=(0, 0), ha="center", va="top", fleche=False)
    note(ax, f"dans la monnaie : {part_m:.0%}".replace("%", " %") + "\n(taux du prêt > marché + 0,5 pt)",
         ((s_monnaie + bornes[-1]) / 2, haut * 0.97), xytext=(0, 0), ha="center", va="top", fleche=False)
    ax.yaxis.set_major_formatter(pct)
    ax.set(xlabel="incitation = taux du prêt − taux du marché de même durée (points)", ylabel="part de l'encours")
    ax.set_title(f"Incitation à refinancer des prêts actifs en {END_OBS // 100}-{END_OBS % 100:02d}", loc="left")

    ax = axes[1]
    c = courbe.sort_values("pmms30")
    sns.lineplot(data=c, x="pmms30", y="part", color=BLEU, ax=ax)
    ax.invert_xaxis()
    for ecart, texte, dx, dy in [(1, "si le taux monte d'1 pt : {:.0%}", 10, 30), (0, "aujourd'hui (PMMS {:.2f} %) : {:.0%}", 12, -8),
                                 (-1, "s'il baisse d'1 pt : {:.0%}", -12, 22), (-2, "s'il baisse de 2 pt : {:.0%}", 10, -30)]:
        x = arrete_ref + ecart
        y = float(np.interp(x, c["pmms30"], c["part"]))
        ax.plot([x], [y], "o", color=BLEU, ms=7, mec="white", mew=1.5, zorder=6)
        txt = (f"aujourd'hui (PMMS {_fr(arrete_ref, 2)} %) : {y:.0%}" if ecart == 0 else texte.format(y)).replace("%", " %").replace("  %", " %")
        note(ax, txt, (x, y), xytext=(dx, dy), ha="right" if dx < 0 else "left", va="bottom" if dy > 0 else "top")
    ax.axvline(arrete_ref, color=MUTED, lw=1, ls="--")
    ax.yaxis.set_major_formatter(pct)
    ax.set(ylim=(0, 1.05), xlabel="taux du marché, PMMS 30 ans (%) — baisse vers la droite",
           ylabel="part de l'encours dans la monnaie")
    ax.set_title("Si le taux du marché changeait demain : part de l'encours qui aurait intérêt à refinancer", loc="left")
    fig.tight_layout()
    ra = resume["arrete"]
    dans = d["incitation"] > s_monnaie
    deb_recent = list(GROUPES_GENERATION.values())[-1][0]
    part_recents = d.loc[dans & (d["vintage"] >= deb_recent), "poids"].sum() / d.loc[dans, "poids"].sum()
    origine = ("la quasi-totalité" if part_recents >= 0.995 else _pct(part_recents))
    lecture(fig, f"aujourd'hui, {_pct(ra['dans_la_monnaie'])} de l'encours a intérêt à refinancer, dont "
                 f"{origine} provient de prêts accordés depuis {deb_recent}. Ces prêts sont juste au bord de la "
                 f"monnaie : une baisse d'1 point du taux du marché porterait la part qui a intérêt à refinancer à "
                 f"{_pct(ra['dans_la_monnaie_si_pmms_moins_1pt'])} (×{_fr(ra['dans_la_monnaie_si_pmms_moins_1pt'] / ra['dans_la_monnaie'], 1)}), "
                 f"une baisse de 2 points à {_pct(ra['dans_la_monnaie_si_pmms_moins_2pt'])}, alors qu'une hausse d'1 point "
                 f"la ramènerait à {_pct(ra['dans_la_monnaie_si_pmms_plus_1pt'])}. Le risque de remboursement anticipé est "
                 f"donc asymétrique.")
    savefig(fig, "taux_incitation_arrete")
    plt.close(fig)


def _pct(x: float) -> str:
    return f"{x:.0%}".replace("%", " %")


def figures_correlations(corr, epi, sel, dec, var, distrib, resume, cfg):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import seaborn as sns
    from matplotlib.colors import LinearSegmentedColormap
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    set_style()
    BLEU, ORANGE, VERT = "#2a78d6", "#eb6834", "#1baf7a"
    divergent = LinearSegmentedColormap.from_list("div", [BLEU, "#f1f0ec", ORANGE])   # pôles bleu / orange, milieu gris
    NOMS_PAIRES = {"pmms30–chomage": "taux – chômage", "pmms30–prix": "taux – prix", "chomage–prix": "chômage – prix"}
    rc = resume["correlations"]

    # ── 4. Corrélations selon le régime, épisodes, réaction du taux au chômage ──────────────────────────────────
    fig, axes = plt.subplots(2, 2, figsize=(14.5, 9.6))
    ax = axes[0, 0]
    c = corr[corr["horizon_mois"] == 12].copy()
    c["paire"] = c["paire"].map(NOMS_PAIRES)
    ordre_col = ["ensemble", "régime calme", "régime agité"]
    val = c.pivot(index="paire", columns="decoupage", values="correlation").loc[list(NOMS_PAIRES.values()), ordre_col]
    txt = c.assign(t=lambda d: d.apply(lambda r: f"{_fr(r['correlation'], 2)}\n[{_fr(r['ic90_bas'], 2)} ; {_fr(r['ic90_haut'], 2)}]", axis=1)) \
        .pivot(index="paire", columns="decoupage", values="t").loc[val.index, ordre_col]
    sns.heatmap(val, annot=txt, fmt="", cmap=divergent, vmin=-1, vmax=1, center=0, linewidths=2, linecolor="white",
                cbar_kws={"label": "corrélation", "shrink": 0.8}, annot_kws={"fontsize": 10, "color": "#0b0b0b"}, ax=ax)
    ax.set(xlabel="", ylabel="")
    ax.tick_params(axis="y", rotation=0)
    ax.set_title("Corrélation des variations sur 12 mois (1992–2026)\net intervalle à 90 % (bootstrap par blocs)", loc="left")

    ax = axes[0, 1]
    e = epi.set_index("episode")[["pmms30_pt", "chomage_pt", "prix_pct"]]
    e.columns = ["taux (pt)", "chômage (pt)", "prix (%)"]
    echelle = e / e.abs().max()                      # couleur : sens et intensité relative dans chaque colonne
    annot = e.apply(lambda col: col.map(lambda v: f"{v:+.1f}".replace(".", ",")))
    sns.heatmap(echelle, annot=annot, fmt="", cmap=divergent, vmin=-1, vmax=1, center=0, cbar=False, linewidths=2,
                linecolor="white", annot_kws={"fontsize": 12, "color": "#0b0b0b"}, ax=ax)
    ax.set(xlabel="", ylabel="")
    ax.tick_params(axis="y", rotation=0)
    ax.xaxis.tick_top()
    ax.set_yticklabels([f"{n}\n({d} → {f})" for n, d, f in zip(epi["episode"], epi["debut"], epi["fin"])], fontsize=9)
    ax.set_title("Trois épisodes : variation de chaque série sur la période\n(orange = hausse, bleu = baisse)", loc="left", pad=28)

    ax = axes[1, 0]
    d = sel.copy()
    lib = dict(zip(d["classe"].astype(str).unique(), ["chômage en baisse", "hausse de moins d'1 pt", "hausse d'au moins 1 pt"]))
    d["classe"] = d["classe"].astype(str).map(lib)
    sns.barplot(data=d, x="classe", y="dpmms_moyenne", hue="source", palette=[INK_2, BLEU], ax=ax, width=0.7)
    ax.axhline(0, color=MUTED, lw=1)
    for cont in ax.containers:
        ax.bar_label(cont, labels=[f"{v:+.2f}".replace(".", ",") for v in cont.datavalues], padding=3, fontsize=9, color=INK_2)
    sns.move_legend(ax, "lower left", title=None, fontsize=9)
    ax.set(xlabel="variation du chômage sur 12 mois", ylabel="variation moyenne du PMMS 30 ans sur 12 mois (pt)")
    ax.set_title("Quand le chômage monte, le taux baisse : histoire et générateur", loc="left")
    h = rc["taux_si_chomage_plus_1pt"]
    hh, hb = h["histoire 1992–2026"], h["BVAR (1 000 trajectoires)"]
    ax.margins(y=0.2)

    ax = axes[1, 1]
    dd = dec.replace({"serie": {"chomage": "chômage", "prix": "prix"}})
    sns.lineplot(data=dd, x="decalage_mois", y="correlation", hue="serie", palette=[ORANGE, VERT], marker="o", ms=4, ax=ax)
    sns.move_legend(ax, "lower right", title="ΔPMMS(t) et…", fontsize=9, title_fontsize=9)
    ax.axhline(0, color=MUTED, lw=1)
    ax.axvline(0, color=MUTED, lw=1, ls="--")
    k = rc["decalage_correlation_max_mois"]
    vmin = float(dec[(dec["serie"] == "chomage") & (dec["decalage_mois"] == k)]["correlation"].iloc[0])
    note(ax, f"lien le plus fort quand le chômage\na bougé {abs(k)} mois avant le taux", (k, vmin), xytext=(25, 45), va="bottom")
    ax.set(xlabel="décalage k (mois) : k < 0, le chômage ou les prix bougent avant le taux",
           ylabel="corrélation des variations sur 12 mois")
    ax.set_title("Qui bouge en premier ? Corrélation de ΔPMMS(t) avec Δchômage(t + k)", loc="left")
    fig.tight_layout(h_pad=2.5)
    agite, calme = rc["taux_chomage_12m"]["régime agité"]["correlation"], rc["taux_chomage_12m"]["régime calme"]["correlation"]
    ep = rc["episodes"]
    lecture(fig, f"le taux et le chômage évoluent en sens contraire, et plus nettement en régime agité "
                 f"(corrélation {_fr(agite, 2)} contre {_fr(calme, 2)} en régime calme). Quand le chômage monte d'au moins "
                 f"1 point en un an, le taux baisse dans {_pct(hh['part_baisse_taux'])} des cas, de {_fr(-hh['dpmms_moyenne'], 2)} pt "
                 f"en moyenne ; le générateur reproduit le sens de ce lien, mais moins systématiquement "
                 f"({_pct(hb['part_baisse_taux'])} des cas, {_fr(-hb['dpmms_moyenne'], 2)} pt). "
                 f"Le taux réagit avec retard : le lien est le plus fort quand le chômage a bougé {abs(k)} mois avant. "
                 f"2022–2023 fait exception : le taux a pris {_fr(list(ep.values())[2]['pmms30_pt'], 1)} pt sans hausse du chômage. "
                 f"Une récession fait donc baisser les taux, mais une hausse de taux peut survenir sans récession : "
                 f"c'est pourquoi la couche 2 teste les taux indépendamment de la macro.", largeur=185)
    savefig(fig, "taux_correlations")
    plt.close(fig)

    # ── 5. Distribution des variations du PMMS à 1 et 3 ans ────────────────────────────────────────────────────
    vc = cfg["variations"]
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 5.4), sharey=False)
    sources = [k[1] for k in distrib if k[0] == vc["horizons"][0]]
    couleurs = dict(zip(sources, [INK_2, BLEU, ORANGE]))
    for ax, h in zip(axes, vc["horizons"]):
        lim = 6 if h == 12 else 8
        ax.axvspan(-lim, -2, color="#e4eefb", lw=0, zorder=0)
        ax.axvspan(2, lim, color="#fbe0d3", lw=0, zorder=0)
        for src in sources:
            sns.kdeplot(distrib[(h, src)], ax=ax, color=couleurs[src], lw=2, bw_adjust=0.9, cut=0, label=src,
                        ls="--" if src.startswith("BVAR") else "-")
        for x in [-2, -1, 1, 2]:
            ax.axvline(x, color=MUTED, lw=0.8, ls=":" if abs(x) == 1 else "--")
        v = var[var["horizon_mois"] == h].set_index("source")
        lignes_b = "\n".join(f"{s.replace(' (1 000 trajectoires)', '')} : {_pct(v.at[s, 'freq_-2pt'])}" for s in sources)
        lignes_h = "\n".join(f"{s.replace(' (1 000 trajectoires)', '')} : {_pct(v.at[s, 'freq_+2pt'])}" for s in sources)
        haut = ax.get_ylim()[1]
        note(ax, "baisse ≥ 2 pt\n" + lignes_b, (-lim + 0.2, haut * 0.97), xytext=(0, 0), va="top", fleche=False)
        note(ax, "hausse ≥ 2 pt\n" + lignes_h, (lim - 0.2, haut * 0.97), xytext=(0, 0), ha="right", va="top", fleche=False)
        ax.set_xlim(-lim, lim)
        ax.set(xlabel=f"variation du PMMS 30 ans sur {h // 12} an{'s' if h > 12 else ''} (points)", ylabel="densité")
        ax.legend(loc="center left", fontsize=8.5, bbox_to_anchor=(0.0, 0.45))
        n_ind = v.at[sources[1], "periodes_independantes"] if "periodes_independantes" in v else None
        ax.set_title(f"Variation sur {h // 12} an{'s' if h > 12 else ''}" +
                     (f" (1991–2026 : environ {int(round(n_ind))} périodes indépendantes)" if n_ind else ""), loc="left")
    fig.tight_layout()
    v12 = var[var["horizon_mois"] == 12].set_index("source")
    v36 = var[var["horizon_mois"] == 36].set_index("source")
    s71, s91, sb = sources
    depart_pmms = resume["depart_simulation_pmms30"]
    lecture(fig, f"un mouvement de 2 points en un an est rare : depuis 1971, le taux a baissé d'au moins 2 pt sur 12 mois "
                 f"dans {_pct(v12.at[s71, 'freq_-2pt'])} des cas et monté d'au moins 2 pt dans {_pct(v12.at[s71, 'freq_+2pt'])} ; "
                 f"depuis 1991, {_pct(v12.at[s91, 'freq_-2pt'])} de baisses et {_pct(v12.at[s91, 'freq_+2pt'])} de hausses de cette ampleur. "
                 f"Les quantiles à 5 % et 95 % depuis 1971 valent {_fr(v12.at[s71, 'q05'], 1)} et {_fr(v12.at[s71, 'q95'], 1)} pt : "
                 f"le choc réglementaire de ±200 pb est un événement rare mais déjà observé, sévère mais plausible. "
                 f"À 3 ans, un écart de 2 points devient courant ({_pct(v36.at[s71, 'freq_-2pt'])} de baisses et "
                 f"{_pct(v36.at[s71, 'freq_+2pt'])} de hausses depuis 1971). Le générateur (pointillés) est plus resserré "
                 f"que l'histoire à 1 an et penche vers la baisse à 3 ans (médiane {_fr(v36.at[sb, 'q50'], 2)} pt), "
                 f"partant d'un taux élevé ({_fr(depart_pmms, 2)} %).", largeur=185)
    savefig(fig, "taux_variations")
    plt.close(fig)


def figure_synthese(m30, cfg):
    """Historique du PMMS 30 ans prolongé par l'éventail du générateur, les 3 scénarios IFRS 9 et la couche 2."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import seaborn as sns
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    set_style()
    BLEU, ORANGE, VERT = "#2a78d6", "#eb6834", "#1baf7a"
    sc_cfg = charger_config("scenarios")
    h_explicite, h_retour = sc_cfg["simulation"]["horizon_explicite"], sc_cfg["simulation"]["fin_retour"]
    chocs = [c / 100 for c in sc_cfg["sensibilites"]["chocs_pb"] if c != 0]
    ev = pd.read_csv(ROOT / "outputs" / "scenarios" / "eventail.csv").query("variable == 'pmms30' and h <= @h_retour")
    sc = pd.read_csv(ROOT / "outputs" / "scenarios" / "scenarios.csv").query("methode == 'quadrature' and h <= @h_retour")
    t_ev = pd.PeriodIndex(ev["mois"], freq="M").to_timestamp()
    debut_hist = pd.Period(cfg["synthese"]["debut"], "M")
    hist = m30.loc[debut_hist:]
    t0, v0 = hist.index[-1].to_timestamp(), float(hist.iloc[-1])

    fig, ax = plt.subplots(figsize=(14.5, 6.2))
    ax.axvspan(t0, pd.Period(hist.index[-1] + h_explicite, "M").to_timestamp(), color="#f3f2ee", lw=0, zorder=0)
    ax.fill_between(t_ev, ev["p05"], ev["p95"], color=BLEU, alpha=0.12, lw=0, label="générateur : 90 % des trajectoires")
    ax.fill_between(t_ev, ev["p25"], ev["p75"], color=BLEU, alpha=0.22, lw=0, label="générateur : 50 % des trajectoires")
    d = pd.DataFrame({"mois": hist.index.to_timestamp(), "pmms": hist.to_numpy()})
    sns.lineplot(data=d, x="mois", y="pmms", color="#0b0b0b", lw=1.6, ax=ax, label="PMMS 30 ans observé")
    couleurs = {"favorable": VERT, "central": BLEU, "adverse": ORANGE}
    fins = {}
    for nom, g in sc.groupby("scenario", sort=False):
        t = [t0] + list(pd.PeriodIndex(g["mois"], freq="M").to_timestamp())
        y = [v0] + list(g["pmms30"])
        ax.plot(t, y, color=couleurs[nom], lw=2.2, zorder=4)
        fins[nom] = (t[-1], y[-1], float(g["poids"].iloc[0]), g.set_index("h")["pmms30"])
    central = fins["central"][3]
    for c in chocs:
        t = [t0] + list(pd.PeriodIndex(sc.query("scenario == 'central'")["mois"], freq="M").to_timestamp())
        ax.plot(t, [v0 + c] + list(central + c), color=MUTED, lw=1.3, ls=(0, (4, 3)), zorder=3)
    for c in chocs:
        ax.annotate(f"central {'+' if c > 0 else '−'} {abs(c) * 100:.0f} pb", (fins["central"][0], fins["central"][1] + c),
                    xytext=(8, 0), textcoords="offset points", color=INK_2, fontsize=9, va="center")
    ax.axvline(t0, color=MUTED, lw=1)
    note(ax, f"arrêté {hist.index[-1].strftime('%m/%Y')} :\nPMMS {_fr(v0, 2)} %", (t0, v0), xytext=(-40, -95), ha="right", va="top")
    t36 = pd.Period(hist.index[-1] + h_explicite, "M").to_timestamp()
    ax.annotate(f"horizon explicite\n({h_explicite} mois)", ((t0 + (t36 - t0) / 2), ax.get_ylim()[1]), xytext=(0, -6),
                textcoords="offset points", ha="center", va="top", fontsize=9, color=INK_2)
    ax.annotate(f"retour progressif\nvers l'ancrage (mois {h_explicite + 1} à {h_retour})",
                ((t36 + (t_ev.max() - t36) / 2), ax.get_ylim()[1]), xytext=(0, -6), textcoords="offset points",
                ha="center", va="top", fontsize=9, color=INK_2)
    ax.set_xlim(debut_hist.to_timestamp(), t_ev.max() + pd.Timedelta(days=560))
    h, l = ax.get_legend_handles_labels()
    from matplotlib.lines import Line2D
    h += [Line2D([], [], color=c, lw=2.2) for c in couleurs.values()] + [Line2D([], [], color=MUTED, lw=1.3, ls=(0, (4, 3)))]
    l += [f"scénario {n} (couche 1, poids {_pct(fins[n][2])})" for n in couleurs] + ["sensibilités de taux ±200 pb (couche 2, non pondérées)"]
    ordre_leg = [2, 0, 1, 3, 4, 5, 6]
    ax.legend([h[i] for i in ordre_leg], [l[i] for i in ordre_leg], loc="upper left", fontsize=8.5, ncol=2)
    ax.set(xlabel="", ylabel="PMMS 30 ans (%)")
    ax.set_title("Du passé aux scénarios : le taux immobilier à 30 ans observé et projeté sur 6 ans", loc="left")
    fig.tight_layout()
    e12 = ev.set_index("h").loc[12]
    e36 = ev.set_index("h").loc[h_explicite]
    a = fins["adverse"][3]
    f_ = fins["favorable"][3]
    lecture(fig, f"à 1 an, le générateur place le taux entre {_fr(e12['p05'], 1)} % et {_fr(e12['p95'], 1)} % dans 90 % des "
                 f"trajectoires (médiane {_fr(e12['p50'], 2)} %), et entre {_fr(e36['p05'], 1)} % et {_fr(e36['p95'], 1)} % à "
                 f"{h_explicite // 12} ans. Les trois scénarios IFRS 9 sont choisis sur la sévérité du chômage et des prix, pas sur "
                 f"le taux : le taux de chacun est celui que le générateur associe à cette situation macro (adverse : "
                 f"{_fr(a.loc[12], 2)} % à 1 an, {_fr(a.loc[h_explicite], 2)} % à {h_explicite // 12} ans ; favorable : "
                 f"{_fr(f_.loc[12], 2)} % puis {_fr(f_.loc[h_explicite], 2)} %) : comme dans l'histoire, une économie dégradée "
                 f"fait baisser le taux, une économie favorable le fait remonter. Les scénarios restent proches les uns des autres : "
                 f"l'effet d'un vrai choc de taux est mesuré à part par la couche 2 (±200 pb, macro du central inchangée). "
                 f"Limite connue : à 1 an, l'éventail est plus étroit que l'histoire (un mouvement de 2 points y est plus rare).",
            largeur=190)
    savefig(fig, "taux_synthese")
    plt.close(fig)


def figure_controle_pmms20(ctrl, actifs, marche_ref):
    """Justification du nœud 20 ans : poids implicite du PMMS 30 ans à l'octroi contre les deux interpolations."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ecl_prepay.market.incitation import noeuds_interpolation
    from ecl_prepay.reporting import INK_2, MUTED, lecture, note, savefig, set_style
    set_style()
    BLEU, ORANGE = "#2a78d6", "#eb6834"
    x, w = noeuds_interpolation()
    fig, ax = plt.subplots(figsize=(10.5, 5.4))
    ax.plot([x[0] / 12, x[-1] / 12], [0, 1], color=MUTED, lw=1.6, ls="--", label="interpolation linéaire sur la durée")
    ax.plot(np.array(x) / 12, w, color=BLEU, lw=2.4, marker="o", ms=7, mec="white", mew=1.5,
            label="interpolation retenue (nœuds de config/donnees.yaml)")
    ax.scatter(ctrl["terme_mois"] / 12, ctrl["poids_implicite_brut"], s=60, facecolor="white", edgecolor=ORANGE, lw=1.8,
               zorder=5, label="poids implicite à l'octroi, brut")
    ax.scatter(ctrl["terme_mois"] / 12, ctrl["poids_implicite_profil_egal"], s=60, color=ORANGE, zorder=6,
               label="poids implicite à l'octroi, à profil d'emprunteur égal")
    r20 = ctrl.set_index("terme_mois").loc[240]
    note(ax, f"prêts à 20 ans : {_fr(r20['poids_implicite_profil_egal'], 2)} à profil égal\n"
             f"({_fr(r20['poids_implicite_brut'], 2)} brut), contre {_fr(r20['poids_lineaire_duree'], 2)} en linéaire",
         (20, r20["poids_implicite_profil_egal"]), xytext=(-30, 40), ha="right")
    if 300 in ctrl["terme_mois"].values:
        r25 = ctrl.set_index("terme_mois").loc[300]
        note(ax, f"25 ans (point de contrôle, hors calage) :\n{_fr(r25['poids_implicite_profil_egal'], 2)} contre "
                 f"{_fr(r25['poids_retenu'], 2)} interpolé", (25, r25["poids_implicite_profil_egal"]), xytext=(-20, -70), ha="right", va="top")
    ax.set(xlim=(14, 31), ylim=(-0.08, 1.12), xlabel="durée du contrat (années)", ylabel="poids du PMMS 30 ans dans le taux de référence")
    ax.set_xticks([15, 20, 25, 30])
    ax.legend(loc="lower right", fontsize=9)
    ax.set_title("Quel taux de marché pour un prêt à 20 ans ? Ce que dit la tarification à l'octroi", loc="left")
    fig.tight_layout()
    a20 = actifs[actifs["orig_term"].between(181, 240)]
    part20 = a20["upb_final"].sum() / actifs["upb_final"].sum()
    ecart = marche_ref["pmms30"] - marche_ref["pmms15"]
    biais = (r20["poids_retenu"] - r20["poids_lineaire_duree"]) * ecart
    lecture(fig, f"à profil d'emprunteur égal (FICO, LTV, DTI, montant, objet, année), le taux d'un prêt à 20 ans se place à "
                 f"{_fr(r20['poids_implicite_profil_egal'], 2)} de l'écart entre PMMS 15 et 30 ans, et non au tiers que donnerait "
                 f"une interpolation linéaire sur la durée. Le taux de référence est donc interpolé entre des nœuds calés sur "
                 f"ces données. Avec le tiers, l'incitation des prêts à 20 ans ({_pct(part20)} de l'encours actif) serait "
                 f"surestimée de {_fr(biais, 2)} pt à l'arrêté. Le contrôle est recalculé à chaque exécution.", largeur=135)
    savefig(fig, "taux_controle_pmms20")
    plt.close(fig)


def main() -> int:
    t0 = time.time()
    cfg = charger_config("etude_taux")
    decalage = charger_config("donnees")["decalages"]["incitation"]
    fin = pd.Period(str(END_OBS), "M")
    m30, m15 = _mensuel("MORTGAGE30US").loc[:fin], _mensuel("MORTGAGE15US").loc[:fin]
    marche = pd.DataFrame({"pmms30": m30, "pmms15": m15})
    SORTIES.mkdir(parents=True, exist_ok=True)
    resume = {}

    # Cycles depuis 1971
    cyc = R.cycles(m30.loc[cfg["cycles"]["debut"]:], cfg["cycles"]["seuil_points"])
    cyc.assign(debut=cyc["debut"].astype(str), fin=cyc["fin"].astype(str)).to_csv(SORTIES / "cycles_pmms.csv", index=False)
    comp = cyc[cyc["complete"]]
    resume["cycles"] = {"phases_completes": int(len(comp)),
                        "hausse_mediane": {"amplitude": float(comp[comp.sens == "hausse"]["amplitude"].median()),
                                           "duree_mois": float(comp[comp.sens == "hausse"]["duree_mois"].median())},
                        "baisse_mediane": {"amplitude": float(comp[comp.sens == "baisse"]["amplitude"].median()),
                                           "duree_mois": float(comp[comp.sens == "baisse"]["duree_mois"].median())},
                        "phase_en_cours": {k: (str(v) if isinstance(v, pd.Period) else v)
                                           for k, v in cyc.iloc[-2].to_dict().items()}}

    # Régimes de Markov
    mk = cfg["markov"]
    dy = m30.diff().loc[mk["debut"]:mk["fin"]]
    tabs, meilleur = [], None
    for k in mk["regimes"]:
        tab, pr, bic, _ = R.regimes_markov(dy, k, mk["graine"], mk["essais"], mk["ecart_type_min"])
        tabs.append(tab.assign(k=k, bic=bic))
        if meilleur is None or bic < meilleur[0]:
            meilleur = (bic, k, pr)
    pd.concat(tabs).to_csv(SORTIES / "regimes_markov.csv", index=False)
    probas = meilleur[2]
    probas.assign(mois=probas.index.astype(str)).to_csv(SORTIES / "regimes_probabilites.csv", index=False)
    agite = probas.iloc[:, -1].gt(0.5)
    tab_retenu = next(t for t in tabs if int(t["k"].iloc[0]) == meilleur[1])
    resume["markov"] = {"regimes_retenus": meilleur[1], "bic": {int(t["k"].iloc[0]): float(t["bic"].iloc[0]) for t in tabs},
                        "ecart_type_pt_mois": [float(v) for v in tab_retenu["ecart_type_pt_mois"]],
                        "part_mois_regime_agite": {f"{a}–{a + 4}": float(v) for a, v in
                                                   agite.groupby(agite.index.year // 5 * 5).mean().items()}}

    # Position du portefeuille
    prets = load_loans()
    pf = cfg["portefeuille"]
    cdo = charger_config("donnees")
    ctrl = poids_implicite(prets, marche, cdo["decalages"]["octroi"], tuple(cdo["pmms_de_meme_duree"]["durees_controle"]))
    ctrl.to_csv(SORTIES / "controle_pmms20.csv", index=False)
    resume["controle_pmms20"] = ctrl.set_index("terme_mois")[["poids_implicite_brut", "poids_implicite_profil_egal",
                                                               "poids_retenu", "poids_lineaire_duree"]].to_dict("index")
    noeuds_mois = cdo["pmms_de_meme_duree"]["noeuds_mois"]
    derive = (ctrl["poids_implicite_profil_egal"] - ctrl["poids_retenu"]).abs()[ctrl["terme_mois"].isin(noeuds_mois)].max()
    if derive > cdo["pmms_de_meme_duree"]["tolerance_controle"]:
        print(f"ALERTE : poids implicite du 30 ans éloigné des nœuds de config/donnees.yaml (écart max {derive:.2f})")
    pos = R.position_portefeuille(prets, marche, pf["debut"], END_OBS, decalage, pf["groupes_duree"], pf["seuils_incitation"])
    pos.assign(mois=pos["mois"].astype(str)).to_csv(SORTIES / "position_portefeuille.csv", index=False)
    a = _agreger(pos, ["part_incitation_sup_+0.5", "part_incitation_inf_-2"])
    resume["portefeuille"] = {str(m): {"dans_la_monnaie": float(a.at[pd.Period(m, "M"), "part_incitation_sup_+0.5"]),
                                       "verrouille": float(a.at[pd.Period(m, "M"), "part_incitation_inf_-2"])}
                              for m in ["2012-12", "2016-08", "2019-06", "2020-12", "2023-10", str(fin)]}

    # À la date d'arrêté
    actifs = R.incitation_a_l_arrete(prets, marche, END_OBS, decalage)
    actifs.to_csv(SORTIES / "incitation_arrete.csv", index=False)
    ref = fin - decalage
    ecart = float(marche.at[ref, "pmms30"] - marche.at[ref, "pmms15"])
    courbe = R.part_dans_la_monnaie(actifs, np.round(np.arange(2.0, 8.01, 0.05), 2), ecart, pf["dans_la_monnaie"])
    courbe.to_csv(SORTIES / "part_monnaie_selon_pmms.csv", index=False)
    p30 = float(marche.at[ref, "pmms30"])
    w = actifs["upb_final"]
    resume["arrete"] = {"mois": str(fin), "pmms30_reference": p30, "pmms15_reference": float(marche.at[ref, "pmms15"]),
                        "prets_actifs": int(len(actifs)), "encours_md": float(w.sum() / 1e9),
                        "dans_la_monnaie": float(w[actifs["incitation"] > pf["dans_la_monnaie"]].sum() / w.sum()),
                        "verrouille": float(w[actifs["incitation"] < pf["verrouille"]].sum() / w.sum()),
                        "dans_la_monnaie_si_pmms_moins_1pt": float(np.interp(p30 - 1, courbe["pmms30"], courbe["part"])),
                        "dans_la_monnaie_si_pmms_moins_2pt": float(np.interp(p30 - 2, courbe["pmms30"], courbe["part"])),
                        "dans_la_monnaie_si_pmms_plus_1pt": float(np.interp(p30 + 1, courbe["pmms30"], courbe["part"])),
                        "par_generation": {nom: {"part_encours": float(w[actifs["vintage"].between(d, f)].sum() / w.sum()),
                                                 "incitation_mediane": float(actifs.loc[actifs["vintage"].between(d, f), "incitation"].median())}
                                           for nom, (d, f) in GROUPES_GENERATION.items()}}

    # Corrélations taux / chômage / prix selon le régime (V2)
    cc = cfg["correlations"]
    macro = load_macro(debut=cc["debut"], fin=str(fin))
    p_agite = probas.iloc[:, -1]
    corr = R.correlations_par_regime(macro, p_agite, cc["horizons"], cc["bloc_mois"], cc["tirages"], cc["graine"])
    corr.to_csv(SORTIES / "correlations_regimes.csv", index=False)
    dec = R.correlations_decalees(macro, 12, cc["decalage_max"])
    dec.to_csv(SORTIES / "correlations_decalees.csv", index=False)
    epi = R.bilan_episodes(macro, cc["episodes"])
    epi.to_csv(SORTIES / "episodes.csv", index=False)
    hist12 = R.variations_macro(macro, 12)
    # Trajectoires du BVAR : variations sur 12 mois entre les mois 12 et `horizon_simulation`, départ = dernier mois observé
    z = np.load(ROOT / "outputs" / "scenarios" / "trajectoires_mc.npz")
    noms = list(z["variables"])
    T = z["trajectoires"][:, : cc["horizon_simulation"], :]
    depart = macro.iloc[-1][noms].to_numpy(float)
    T = np.concatenate([np.broadcast_to(depart, (T.shape[0], 1, T.shape[2])), T], axis=1)
    sim = {v: (T[:, 12:, i] - T[:, :-12, i]).ravel() for i, v in enumerate(noms)}
    sel = R.taux_selon_chomage(hist12["pmms30"].to_numpy(), hist12["chomage"].to_numpy(), cc["classes_chomage"]).assign(source="histoire 1992–2026")
    sel = pd.concat([sel, R.taux_selon_chomage(sim["pmms30"], sim["chomage"], cc["classes_chomage"]).assign(source="BVAR (1 000 trajectoires)")],
                    ignore_index=True)
    sel.to_csv(SORTIES / "taux_selon_chomage.csv", index=False)
    c12 = corr[corr["horizon_mois"] == 12].set_index(["decoupage", "paire"])
    k_min = dec[dec["serie"] == "chomage"].set_index("decalage_mois")["correlation"]
    resume["correlations"] = {
        "taux_chomage_12m": {d: {"correlation": float(c12.at[(d, "pmms30–chomage"), "correlation"]),
                                 "ic90": [float(c12.at[(d, "pmms30–chomage"), "ic90_bas"]), float(c12.at[(d, "pmms30–chomage"), "ic90_haut"])]}
                             for d in ["ensemble", "régime calme", "régime agité"]},
        "taux_chomage_12m_bvar": R.correlation_ponderee(sim["pmms30"], sim["chomage"]),
        "decalage_correlation_max_mois": int(k_min.idxmin()),
        "taux_si_chomage_plus_1pt": {r["source"]: {"dpmms_moyenne": float(r["dpmms_moyenne"]), "part_baisse_taux": float(r["part_baisse_taux"])}
                                     for _, r in sel[sel["classe"].astype(str).str.startswith("chômage ≥")].iterrows()},
        "episodes": epi.set_index("episode")[["pmms30_pt", "chomage_pt", "prix_pct"]].to_dict("index")}

    # Distribution des variations du PMMS à 1 et 3 ans (V4)
    vc = cfg["variations"]
    lignes, distrib = [], {}
    for h in vc["horizons"]:
        for deb in vc["debuts"]:
            serie = m30.loc[deb:]
            lignes.append({"horizon_mois": h, "source": f"histoire {deb[:4]}–{fin.year}", **R.quantiles_variations(serie, h, vc["quantiles"], vc["chocs"])})
            distrib[(h, f"histoire {deb[:4]}–{fin.year}")] = serie.diff(h).dropna().to_numpy()
        dsim = z["trajectoires"][:, h - 1, noms.index("pmms30")] - depart[noms.index("pmms30")]   # mois h après l'arrêté
        q = {f"q{int(round(100 * x)):02d}": float(np.quantile(dsim, x)) for x in vc["quantiles"]}
        q.update({f"freq_{c:+g}pt": float((dsim <= c).mean() if c < 0 else (dsim >= c).mean()) for c in vc["chocs"]})
        lignes.append({"horizon_mois": h, "source": "BVAR (1 000 trajectoires)", "n_mois": len(dsim), **q})
        distrib[(h, "BVAR (1 000 trajectoires)")] = dsim
    var = pd.DataFrame(lignes)
    resume["depart_simulation_pmms30"] = float(depart[noms.index("pmms30")])
    var.to_csv(SORTIES / "variations_pmms.csv", index=False)
    niv = R.variations_par_niveau(m30.loc[vc["debuts"][0]:], 12, vc["niveaux_depart"])
    niv.to_csv(SORTIES / "variations_selon_niveau.csv", index=False)
    resume["variations"] = {f"{int(r['horizon_mois'])}m | {r['source']}": {k: r[k] for k in ["q05", "q50", "q95", "freq_-2pt", "freq_+2pt"]}
                            for _, r in var.iterrows()}

    figures(m30.loc[cfg["cycles"]["debut"]:], cyc, probas, pos, actifs, courbe, p30, cfg, resume)
    figures_correlations(corr, epi, sel, dec, var, distrib, resume, cfg)
    figure_synthese(m30, cfg)
    figure_controle_pmms20(ctrl, actifs, marche.loc[ref])
    resume["duree_s"] = round(time.time() - t0, 1)
    (SORTIES / "resume_taux.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"Étude des taux en {time.time() - t0:.1f} s → {SORTIES.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
