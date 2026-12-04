# Créé le 29/11/2026 (Phase 8) : lecture des facteurs de risque de crédit du RA en probabilité à 12 mois.
"""Étape 4b du pipeline : facteurs de risque de crédit du remboursement anticipé, lus sur des prêts types.

    python pipeline/04b_facteurs_ra.py

Les coefficients du logit de RA ne se lisent pas directement (log-odds mensuels, splines, interactions avec
l'incitation). On les traduit en probabilité de RA à 12 mois (PP12, hors défaut concurrent) pour un prêt de
référence dont un seul facteur change à la fois : FICO, LTV courante, montant à l'octroi, burnout.

Entrées  : outputs/modeles/ra_livre_coefficients.csv (S4), config/modeles.yaml (profils_ra)
Sorties  : outputs/modeles/facteurs_ra_profils.csv   PP12 par facteur, profil et incitation (grille complète)
           outputs/modeles/facteurs_ra_lecture.csv   PP12 aux incitations lues et rapport au profil de référence
           outputs/figures/modeles_facteurs_ra.png
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ecl_prepay.config import ROOT, charger_config  # noqa: E402
from ecl_prepay.models.profils import table_profils  # noqa: E402

SORTIES = ROOT / "outputs" / "modeles"


def _fr(x: float, d: int = 0) -> str:
    return f"{x:.{d}f}".replace(".", ",").replace("-", "−")


def lecture_points(t: pd.DataFrame, points: list[float]) -> pd.DataFrame:
    """PP12 aux incitations lues, et rapport à la référence du même facteur."""
    s = t[np.isclose(t["incitation"].to_numpy()[:, None], np.array(points)[None, :]).any(axis=1)].copy()
    s["incitation"] = s["incitation"].round(2)
    ref = s[s["reference"]].set_index(["facteur", "incitation"])["pp12"]
    s["rapport_reference"] = s["pp12"] / ref.reindex(pd.MultiIndex.from_frame(s[["facteur", "incitation"]])).to_numpy()
    return s


def figure(t: pd.DataFrame, lec: pd.DataFrame) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import seaborn as sns
    from ecl_prepay.reporting import COLORS, lecture, savefig, set_style
    set_style()
    GRIS = "#52514c"
    facteurs = list(dict.fromkeys(t["facteur"]))
    fig, axes = plt.subplots(2, 2, figsize=(13, 9), sharex=True, sharey=True)
    for ax, f in zip(axes.ravel(), facteurs):
        d = t[t["facteur"] == f]
        profils = list(dict.fromkeys(d["profil"]))
        autres = iter(COLORS)
        pal = {p: (GRIS if d.loc[d["profil"] == p, "reference"].iloc[0] else next(autres)) for p in profils}
        sns.lineplot(d, x="incitation", y=d["pp12"] * 100, hue="profil", hue_order=profils, palette=pal, ax=ax,
                     linewidth=2)
        lignes = ax.get_lines()[:len(profils)]
        for ln, p in zip(lignes, profils):
            if pal[p] == GRIS:
                ln.set_linestyle("--")
        ax.axvline(0, color="#c3c2b7", lw=1)
        ax.set_title(f, loc="left")
        ax.set(xlabel="incitation (taux du contrat − PMMS de même durée, points)", ylabel="PP12 (%)")
        ax.legend(lignes, profils, title=None, fontsize=8.5, loc="upper left")
    fig.tight_layout()

    def r(fac, prof, inc):
        x = lec[(lec["facteur"] == fac) & (lec["profil"] == prof) & np.isclose(lec["incitation"], inc)]
        return float(x["pp12"].iloc[0])
    ref = r("FICO", "760 (référence)", 1.0)
    ltv110 = r("LTV courante", "110 %", 1.0)
    fico600 = r("FICO", "600", 1.0)
    m100 = r("Montant à l'octroi", "100 k$", 1.0)
    bo36 = r("Burnout (mois passés dans la monnaie)", "36", 1.0)
    lecture(fig, f"à 1 point d'incitation, le prêt de référence (FICO 760, LTV 70 %, 250 k$, sans burnout) a "
                 f"{_fr(100 * ref)} % de chances d'être remboursé dans l'année. Toutes choses égales par ailleurs : "
                 f"{_fr(100 * ltv110)} % avec une LTV courante de 110 %, {_fr(100 * fico600)} % avec un FICO de 600, "
                 f"{_fr(100 * m100)} % pour un prêt de 100 k$ et {_fr(100 * bo36)} % après 36 mois passés dans la monnaie "
                 f"sans rembourser. Un emprunteur aux fonds propres faibles ou au crédit dégradé refinance moins : il "
                 f"profite mal de la baisse des taux. Hors de la monnaie (incitation < 0), les profils se rapprochent.",
            largeur=190)
    savefig(fig, "modeles_facteurs_ra")
    plt.close(fig)


def main() -> int:
    c = charger_config("modeles")["profils_ra"]
    coefs = pd.read_csv(SORTIES / "ra_livre_coefficients.csv", index_col=0)["coef"]
    debut, fin, pas = c["incitations"]
    inc = np.round(np.arange(debut, fin + pas / 2, pas), 2)
    t = table_profils(coefs, c["reference"], c["variations"], inc)
    t.to_csv(SORTIES / "facteurs_ra_profils.csv", index=False)
    lec = lecture_points(t, c["incitations_lues"])
    lec.to_csv(SORTIES / "facteurs_ra_lecture.csv", index=False)
    figure(t, lec)
    print(f"Facteurs du RA : {t['profil'].nunique()} profils × {len(inc)} incitations → outputs/modeles/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
