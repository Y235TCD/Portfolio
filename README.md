# Portfolio

**Saleh Ben Haliki Youssouf** · Master MASERATI (Data Science)
📧 youssoufsalehhaliki@gmail.com

**Compétences** : finance quantitative · économétrie · machine learning · backtesting
**Outils** : Python · R · SAS · Excel · Power BI (Power Query, DAX)

---

## Projets

| Projet | Domaine | Outils | Fichiers |
|---|---|---|---|
| Détection de fraude bancaire | Machine learning | Python | [Notebook](./Projet%20kaggle%202.ipynb) |
| Chocs pétroliers et risque souverain (Nigeria) | Économétrie | R | [Mémoire](./Memoire.pdf) · [Script](./projet.R) |
| Backtesting de stratégies sur Capgemini | Trading | Excel | [Fichier](./Analyse%20capgemini.xlsx) |
| Rendements boursiers multi-actifs | Finance quantitative | R | [Script](./Finance.R) |
| Dashboard de suivi des ventes | BI | Power BI | [Fichier](./sales.pbix) |
| Accès aux centres de santé (Nouvelle-Aquitaine) | Géodata / dataviz | R Shiny | [App](./Dashboard%20centres%20de%20sante.Rmd) |

---

### 🔍 Détection de fraude bancaire
284 807 transactions par carte, dont **0,17 % de fraudes** (1 sur 600).
- **Méthode** : split stratifié 80/20, SMOTE appliqué dans chaque fold de validation croisée (pas de fuite), seuil de décision optimisé en CV, comparaison régression logistique / Random Forest / XGBoost
- **Résultats sur le test** : PR-AUC, la métrique adaptée au déséquilibre (un modèle aléatoire obtient 0,0017)

| Modèle | PR-AUC |
|---|---|
| Régression logistique | 0,677 |
| Random Forest | 0,802 |
| **XGBoost** | **0,810** |

→ XGBoost et la Random Forest détectent environ 75 % des fraudes avec une précision proche de 97 %.

### 🛢️ Mémoire M1 : chocs pétroliers et risque de défaut souverain au Nigeria
60 trimestres (2010-2024), 20 variables
- **Méthodes** : MCO (Newey-West), VAR avec IRF bootstrap, interpolation Denton-Cholette, batterie de tests de stationnarité
- **Résultat** : l'effet du pétrole sur le spread souverain est **indirect** et passe par le canal budgétaire. Un choc sur le ratio dette/PIB fait monter le spread de **+0,6 à +0,7 pp** au 3ᵉ trimestre.

### 💹 Backtesting Capgemini
Comparaison de trois stratégies (filtres, moyennes mobiles, RSI) sur 1 286 jours (2020-2024)
- **Résultat** : RSI 30 j / 20 % = **+1 218 €**, contre +64 € pour les moyennes mobiles

### 📈 Rendements boursiers
S&P 500, CAC 40, Orange et Danone sur 5 ans : volatilité, skewness, ratio de Sharpe, autocorrélation, optimisation de portefeuille (quantmod, ggplot2)

### 📊 Dashboard ventes (Power BI)
Données 2023 : 1 043 lignes, 500 commandes, 4 régions
- **Modèle** : schéma en étoile construit sous Power Query, 8 mesures DAX
- **Pages** : suivi des ventes et analyse des annulations
- **Chiffres clés** : CA de **2,40 M€**, panier moyen ≈ 4 800 €, **24,6 %** de commandes annulées

### 🗺️ Accès aux centres de santé en Nouvelle-Aquitaine (R Shiny)
Tableau de bord interactif (flexdashboard + Shiny) croisant les logements sociaux (RPLS 2025) et les centres de santé (BPE 2025)
- **Indicateur** : distance de chaque logement au centre de santé le plus proche (`sf::st_nearest_feature`)
- **Filtres** : département, type de logement, année de construction, éloignement minimal (pour isoler les logements les moins bien desservis)
- **Sorties** : carte Leaflet (couleur au choix, taille proportionnelle au nombre de logements, clusters), distribution des distances (densité ou histogramme), indicateurs clés
- **Optimisation** : `reactive()` partagé, `debounce()`, `leafletProxy()` pour mettre la carte à jour sans la reconstruire
