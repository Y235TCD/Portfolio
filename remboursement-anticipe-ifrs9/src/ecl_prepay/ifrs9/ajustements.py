"""Ajustements d'expert appliqués aux hasards du modèle (montrés à part dans l'ECL).

Ajout 29/11/2026 (option C, validée par Youss) : ajustement de la PD au chômage. Paramètres, sources et limites :
config/ifrs9.yaml, section ajustement_chomage.
"""
from __future__ import annotations

import numpy as np

from ..config import charger_config


def parametres_chomage() -> dict:
    return charger_config("ifrs9")["ajustement_chomage"]


def facteur_chomage(chomage, multiplicateur: float | None = None, reference: float | None = None) -> np.ndarray:
    """Facteur multiplicatif du hasard de défaut : multiplicateur ** (chômage − référence), chômage déjà décalé."""
    p = parametres_chomage()
    m = p["multiplicateur_par_point"] if multiplicateur is None else multiplicateur
    ref = p["chomage_reference"] if reference is None else reference
    if not p.get("actif", True) and multiplicateur is None:
        return np.ones_like(np.asarray(chomage, dtype=float))
    return np.exp(np.log(m) * (np.asarray(chomage, dtype=float) - ref))


def hasard_defaut_ajuste(h_d, chomage, multiplicateur: float | None = None, reference: float | None = None) -> np.ndarray:
    """Hasard mensuel de défaut ajusté, borné à [0, 1]."""
    return np.clip(np.asarray(h_d, dtype=float) * facteur_chomage(chomage, multiplicateur, reference), 0.0, 1.0)
