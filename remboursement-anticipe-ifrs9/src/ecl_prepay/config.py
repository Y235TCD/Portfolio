"""Chemins du projet et lecture des hypothèses.

Tous les chemins sont définis ICI et nulle part ailleurs. Toutes les hypothèses d'expert
(décalages, nœuds, LGD, seuils) sont dans config/*.yaml, jamais en dur dans le code.

    config/     donnees.yaml · modeles.yaml · ifrs9.yaml
    data/       raw/ (base prêts, non versionnée) · external/ (FRED, FHFA) · interim/ (fichiers de travail)
    notebooks/  l'analyse, dans l'ordre de l'histoire (1_portefeuille → 4_composite_ifrs9, puis annexes)
    outputs/    modeles/ (coefficients, covariances, validations) · figures/ · journal/
"""
# Modifications (refonte, 28/11/2026) :
#   - chemins de la nouvelle arborescence (data/, outputs/, config/) ;
#   - charger_config() lit config/<nom>.yaml ; nom des fichiers de prêts et date d'arrêté lus dans donnees.yaml ;
#   - variables d'environnement renommées : anciens noms remplacés par ECL_DATA et ECL_END_OBS.
import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
MARKET_DIR = DATA_DIR / "external"
TEMP_DIR = DATA_DIR / "interim"
MODELS_DIR = ROOT / "outputs" / "modeles"
FIGURES_DIR = ROOT / "outputs" / "figures"


@lru_cache(maxsize=None)
def charger_config(nom: str) -> dict:
    """Hypothèses de config/<nom>.yaml (lues une seule fois par session)."""
    with open(CONFIG_DIR / f"{nom}.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


_DONNEES = charger_config("donnees")

# Base de prêts. Ordre de recherche :
#   1. variable d'environnement ECL_DATA (ex. une nouvelle base) ;
#   2. le CSV brut s'il est déposé dans data/raw/ ;
#   3. la version compressée.
_CSV_BRUT = RAW_DIR / _DONNEES["fichier_prets"]["brut"]
_CSV_GZ = RAW_DIR / _DONNEES["fichier_prets"]["compresse"]
DATA_PATH = Path(os.environ.get("ECL_DATA") or (_CSV_BRUT if _CSV_BRUT.exists() else _CSV_GZ))

# Dernier mois observé dans la base (fin de suivi = date de censure).
# Si une nouvelle base va plus loin, on surcharge avec ECL_END_OBS=AAAAMM.
END_OBS = int(os.environ.get("ECL_END_OBS", _DONNEES["date_arrete"]))

# Codes de dtt_evenement
EVENTS = {
    0: "actif (censuré)",
    1: "RA volontaire",
    2: "défaut",
    3: "censure technique",
    4: "maturité",
}
