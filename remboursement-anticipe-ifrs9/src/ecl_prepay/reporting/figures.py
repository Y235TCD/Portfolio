# Refonte 28/11/2026 : extrait de l'ancien paquet (plotting.py) sans changement du code des fonctions.
# Modifications 29/11/2026 :
#   - set_style passe par seaborn (sns.set_theme, style « whitegrid ») en gardant les mêmes couleurs et réglages ;
#   - ajout de note() : commentaire encadré sur fond blanc, avec flèche, lisible au-dessus des courbes ;
#   - text.parse_math désactivé (montants en dollars) ;
#   - ajout de lecture() : phrase « Lecture : … » sous la figure, pour dire ce qu'il faut retenir (espace insécable
#     avant %, pt et pb).
#   - Phase 8 : savefig() enregistre aussi outputs/figures/rapport/<name>.png, sans la phrase « Lecture » (la légende
#     et le texte du rapport la portent) et en plus haute définition.
"""Style graphique commun : mêmes couleurs et même rendu dans tous les notebooks.

Usage :
    from ecl_prepay.reporting import set_style, COLORS, SEQ_CMAP, savefig
    set_style()
"""
import matplotlib as mpl
import textwrap

import matplotlib.pyplot as plt
import seaborn as sns
from matplotlib.colors import LinearSegmentedColormap

from ..config import FIGURES_DIR

# Couleurs catégorielles : toujours dans cet ordre, jamais recyclées.
COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100",
          "#e87ba4", "#008300", "#6250d6", "#e34948"]

# Une couleur fixe par événement (la couleur suit l'entité, pas le rang).
EVENT_COLORS = {
    "RA volontaire": COLORS[0],
    "défaut": COLORS[1],
    "actif (censuré)": "#898781",
    "censure technique": COLORS[3],
    "maturité": COLORS[2],
}

# Dégradé séquentiel (une seule teinte, clair -> foncé) pour les heatmaps.
SEQ_CMAP = LinearSegmentedColormap.from_list(
    "bleu", ["#f9f9f7", "#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"]
)

INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"


def set_style():
    sns.set_theme(context="notebook", style="whitegrid", palette=COLORS, font_scale=0.95)
    mpl.rcParams.update({
        "figure.facecolor": "#fcfcfb",
        "axes.facecolor": "#fcfcfb",
        "savefig.facecolor": "#fcfcfb",
        "text.parse_math": False,          # « $ » affiché tel quel (montants en dollars), pas de formules
        "font.family": "sans-serif",
        "font.sans-serif": ["Inter", "Helvetica Neue", "Arial", "DejaVu Sans"],
        "figure.dpi": 110,
        "font.size": 10,
        "axes.edgecolor": AXIS,
        "axes.labelcolor": INK_2,
        "axes.titlecolor": INK,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": GRID,
        "grid.linewidth": 0.6,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "xtick.labelcolor": INK_2,
        "ytick.labelcolor": INK_2,
        "legend.frameon": False,
        "lines.linewidth": 2,
        "axes.prop_cycle": mpl.cycler(color=COLORS),
    })


def note(ax, texte: str, xy, xytext=(10, 10), ha="left", va="bottom", fleche: bool = True, couleur: str = INK):
    """Commentaire encadré (fond blanc) pointant sur `xy` en coordonnées des données ; `xytext` en points."""
    return ax.annotate(
        texte, xy, xytext=xytext, textcoords="offset points", ha=ha, va=va, fontsize=9, color=couleur,
        bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=AXIS, lw=0.8),
        arrowprops=dict(arrowstyle="-", color=MUTED, lw=0.8, shrinkA=0, shrinkB=3) if fleche else None, zorder=5)


def lecture(fig, texte: str, largeur: int = 170):
    """Ajoute sous la figure une phrase « Lecture : … » (à appeler après tight_layout)."""
    texte = texte.replace(" %", "\u00a0%").replace(" pt", "\u00a0pt").replace(" pb", "\u00a0pb")   # pas de coupure avant l'unité
    t = fig.text(0.01, -0.01, textwrap.fill("Lecture : " + texte, largeur, break_on_hyphens=False), ha="left", va="top",
                 fontsize=9.5, color=INK_2, transform=fig.transFigure)
    fig._lectures = getattr(fig, "_lectures", []) + [t]          # retirée de la version « rapport » (savefig)
    return t


def savefig(fig, name: str):
    """Enregistre la figure dans outputs/figures/<name>.png."""
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES_DIR / f"{name}.png", bbox_inches="tight", dpi=150)
    # version du rapport : sans la phrase « Lecture », 200 dpi
    (FIGURES_DIR / "rapport").mkdir(exist_ok=True)
    lectures = getattr(fig, "_lectures", [])
    for t in lectures:
        t.set_visible(False)
    fig.savefig(FIGURES_DIR / "rapport" / f"{name}.png", bbox_inches="tight", dpi=200)
    for t in lectures:
        t.set_visible(True)
