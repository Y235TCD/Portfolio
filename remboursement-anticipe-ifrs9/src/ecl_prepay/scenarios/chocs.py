"""Chocs d'expert de la version de sélection (taux ±100 pb, prix, facteur α de PD).

Ce ne sont PAS des scénarios IFRS 9 : ils seront remplacés par les scénarios du BVAR (couche 1,
pondérés) et par les sensibilités de taux (couche 2, seul le PMMS bouge).
"""
# Refonte 28/11/2026 : extrait de l'ancien paquet (ifrs9.py) sans changement du code des fonctions.
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Scenario:
    nom: str
    choc_taux: float = 0.0                 # choc permanent sur le taux de marché (points de %) : -1 = baisse de 100 pb
    prix_immo_annuel: float = 0.0          # croissance annuelle des prix immobiliers (ex. 0.02)
    prix_immo_choc: float = 0.0            # choc ponctuel sur les prix, réparti sur 24 mois (ex. -0.15)
    alpha_pd: float = 1.0                  # facteur point-in-time sur la PD (mois 1-36), retour linéaire à 1 entre 37 et 72
    poids: float = 0.0
