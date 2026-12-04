"""LGD nette de l'assurance hypothécaire. Hypothèses d'expert : config/ifrs9.yaml.
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (ifrs9.py) sans changement du code des fonctions ; valeurs lues dans config/ifrs9.yaml.
# Modifications 29/11/2026 (V7) : ajout de lgd_structurelle (frais, décote de vente forcée, délai de recouvrement
#   actualisé au taux du contrat), paramètres et sources dans config/ifrs9.yaml.
from __future__ import annotations

import numpy as np

from ..config import charger_config

_LGD = charger_config("ifrs9")["lgd"]


LGD_DECOTE = _LGD["decote"]     # décote de vente forcée, en part de la valeur du bien
LGD_FRAIS = _LGD.get("frais", 0.0)          # frais de saisie et de liquidation, en part de l'EAD (V7)
LGD_DELAI = _LGD.get("delai_mois", 0)       # délai de recouvrement (mois), actualisé au taux du contrat (V7)

LGD_MIN = _LGD["plancher"]        # plancher de LGD (frais fixes, délais)

# Assurance hypothécaire privée (MI, variable mi_pct) : l'assureur paie mi_pct % de la créance en cas de défaut.
# Elle s'arrête d'office quand la LTV calculée sur la valeur D'ORIGINE du bien atteint 78 % selon le
# tableau d'amortissement (Homeowners Protection Act de 1998). Après indemnisation, il reste des frais :
# plancher réduit de moitié (hypothèse d'expert).
MI_FIN_LTV = _LGD["fin_assurance_ltv"]

LGD_MIN_MI = _LGD["plancher_avec_assurance"]

def lgd_nette_mi(lgd_brute: np.ndarray, mi_pct: np.ndarray, ltv_amortie: np.ndarray,
                 plancher: float = LGD_MIN_MI) -> np.ndarray:
    """LGD nette de l'assurance hypothécaire : LGD brute − couverture, tant que l'assurance est active.

    `ltv_amortie` : LTV d'octroi × part du capital restant (valeur d'origine du bien), en %.
    """
    couverture = np.nan_to_num(mi_pct, nan=0.0) / 100
    active = (couverture > 0) & (ltv_amortie > MI_FIN_LTV)
    return np.where(active, np.maximum(plancher, lgd_brute - couverture), lgd_brute)


def lgd_structurelle(ltv_courante, taux_contrat, frais: float = LGD_FRAIS, decote: float = LGD_DECOTE,
                     delai_mois: float = LGD_DELAI, plancher: float = LGD_MIN) -> np.ndarray:
    """LGD brute (avant assurance hypothécaire), V7.

    Perte = EAD + frais − valeur de vente actualisée ; valeur de vente = (1 − décote) × valeur du bien, perçue
    `delai_mois` après le défaut et actualisée au taux du contrat. En part de l'EAD :

        LGD = min(1, max(plancher, 1 + frais − (1 − décote) / LTV × (1 + taux)^(−délai/12)))

    `ltv_courante` en % (LTV de marché au défaut), `taux_contrat` en % annuel.
    """
    ltv = np.maximum(np.asarray(ltv_courante, dtype=float) / 100, 1e-6)
    actu = (1 + np.asarray(taux_contrat, dtype=float) / 100) ** (-delai_mois / 12)
    return np.clip(1 + frais - (1 - decote) / ltv * actu, plancher, 1.0)
