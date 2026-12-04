"""Probabilité de RA à 12 mois de prêts types, pour lire les facteurs de risque de crédit du modèle livré.

Créé le 29/11/2026 (Phase 8, section 4 du rapport).

Un prêt de référence (config/modeles.yaml, section `profils_ra`) est projeté sur 12 mois à incitation constante ;
un seul facteur change à la fois (FICO, LTV courante, montant, burnout). Le hasard mensuel est celui du modèle de RA
livré ; l'âge avance d'un mois par mois et la saison parcourt les 12 mois ; le burnout reste à sa valeur de départ
(lecture toutes choses égales par ailleurs : sinon il s'accumule dès 0,5 pt d'incitation et crée un décrochement
qui n'est pas un effet de profil). Le défaut concurrent est ignoré (PD 12 mois ≈ 0,8 % : écart négligeable) :

    PP12(profil, incitation) = 1 − Π_{k=1..12} (1 − h_RA(k))
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .pp12 import hasard
from .ra import design_ra_pour


def _lignes(profil: dict, incitations: np.ndarray, mois_depart: int = 1) -> pd.DataFrame:
    """Panel synthétique : une ligne par (incitation, mois futur k = 1..12)."""
    n = len(incitations)
    k = np.tile(np.arange(1, 13), n)
    inc = np.repeat(incitations, 12)
    p = pd.DataFrame({c: [v] * len(k) for c, v in profil.items()})
    p["incitation"] = inc
    p["age"] = profil["age"] + k - 1
    p["mois_annee"] = (mois_depart - 1 + k - 1) % 12 + 1
    p["burnout"] = float(profil["burnout"])
    p["groupe"] = np.repeat(np.arange(n), 12)
    return p


def pp12_profil(coefs_ra: pd.Series, profil: dict, incitations: np.ndarray) -> np.ndarray:
    """PP12 (hors défaut concurrent) d'un profil pour chaque incitation."""
    p = _lignes(profil, np.asarray(incitations, dtype=float))
    h = hasard(coefs_ra, design_ra_pour(coefs_ra, p))
    surv = pd.Series(np.log1p(-h)).groupby(p["groupe"].to_numpy()).sum()
    return 1 - np.exp(surv.to_numpy())


def table_profils(coefs_ra: pd.Series, reference: dict, variations: dict, incitations) -> pd.DataFrame:
    """PP12 de chaque variante (un facteur changé à la fois) sur une grille d'incitation.

    variations : {facteur: {libellé: {colonne: valeur, ...}}} ; la référence est ajoutée dans chaque facteur."""
    lignes = []
    inc = np.asarray(incitations, dtype=float)
    for facteur, variantes in variations.items():
        for lib, modifs in variantes.items():
            prof = {**reference, **modifs}
            pp = pp12_profil(coefs_ra, prof, inc)
            lignes += [{"facteur": facteur, "profil": lib, "reference": modifs == {}, "incitation": i, "pp12": v}
                       for i, v in zip(inc, pp)]
    return pd.DataFrame(lignes)
