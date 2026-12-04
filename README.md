# Portfolio

**Saleh Ben Haliki Youssouf** · Master MASERATI (Data Science)
🌐 **[Voir mon site portfolio](https://y235tcd.github.io)** · 📧 youssoufsalehhaliki@gmail.com

**Compétences** : finance quantitative · économétrie · machine learning · backtesting
**Outils** : Python · R · SAS · Excel · Power BI (Power Query, DAX)

---

## Projets

| Projet | Domaine | Outils | Fichiers |
|---|---|---|---|
| Remboursement anticipé et pertes attendues IFRS 9 | Risque de crédit | Python | [Rapport](./remboursement-anticipe-ifrs9/docs/remboursement-anticipe-ecl-ifrs9.pdf) · [Code](./remboursement-anticipe-ifrs9) |
| Détection de fraude bancaire | Machine learning | Python | [Notebook](./Projet%20kaggle%202.ipynb) |
| Chocs pétroliers et risque souverain (Nigeria) | Économétrie | R | [Mémoire](./Memoire.pdf) · [Script](./projet.R) |
| Backtesting de stratégies sur Capgemini | Trading | Excel | [Fichier](./Analyse%20capgemini.xlsx) |
| Rendements boursiers et portefeuille Orange–Danone | Finance quantitative | R | [Script](./Finance.R) |
| Dashboard de suivi des ventes | BI | Power BI | [Fichier](./sales.pbix) |
| Accès aux centres de santé (Centre-Val de Loire) | Géodata / dataviz | R Shiny | [Application en ligne](https://01a2426a-7ed6-c5a3-65d3-1118cbc3dedd.share.connect.posit.cloud/) · [Code](./dashboard-centres-sante-cvl) |

---

### 🏦 Remboursement anticipé et pertes attendues IFRS 9
805 591 crédits immobiliers à taux fixe de Freddie Mac (2010-2026) ; portefeuille de 326 590 prêts actifs (78,7 Md$)
- **Méthode** : logits en temps discret pour le remboursement anticipé et le défaut (risques concurrents), validation hors période (2010-2019 → 2020-2025), trois scénarios macroéconomiques tirés d'un BVAR, moteur ECL IFRS 9 avec staging, chocs de taux de ±200 pb
- **Résultats** : le remboursement anticipé réduit l'ECL à vie de **56 %** ; un taux de remboursement constant la surestime de **20 %** et ne réagit pas aux taux. À 1 point d'incitation, un prêt type est remboursé dans l'année avec une probabilité de **53 %**, contre **20 %** avec une LTV de 110 % : les facteurs de crédit freinent le refinancement
- Pipeline reproductible en une commande, 102 tests, rapport de 28 pages · *sujet inspiré du DRiM Game 2026*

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
- **Résultat** : RSI 30 j / 20 % = **+1 219 €**, contre +64 € pour les moyennes mobiles

<p align="center"><img src="figures/capgemini.jpg" width="85%" alt="Gain net après frais par stratégie et par réglage"></p>

### 📈 Rendements boursiers et portefeuille Orange–Danone
S&P 500, CAC 40, Orange et Danone, 12/2020 – 11/2025 (quantmod, ggplot2)
- **Indicateurs** : rendement et volatilité annualisés, ratio de Sharpe, skewness, perte maximale, corrélations
- **Portefeuille** : frontière rendement/risque Orange–Danone et portefeuille de variance minimale
- **Résultat** : Orange a le meilleur Sharpe (**0,83**) ; un portefeuille **41 % Orange / 59 % Danone** ramène la volatilité à **13,4 %**, sous celle de chaque titre

<p align="center"><img src="figures/rendements.jpg" width="75%" alt="Frontière rendement/risque Orange–Danone"></p>

### 📊 Dashboard ventes (Power BI)
Données 2023 : 1 043 lignes, 500 commandes, 4 régions
- **Modèle** : schéma en étoile construit sous Power Query, 8 mesures DAX
- **Pages** : suivi des ventes et analyse des annulations
- **Chiffres clés** : CA de **2,40 M€**, panier moyen ≈ 4 800 €, **24,6 %** de commandes annulées

<p align="center"><img src="figures/powerbi.jpg" width="85%" alt="Page Suivi des ventes (aperçu reconstruit à partir du fichier .pbix)"></p>

### 🗺️ Accès aux centres de santé en Centre-Val de Loire (R Shiny)
👉 **[Ouvrir l'application en ligne](https://01a2426a-7ed6-c5a3-65d3-1118cbc3dedd.share.connect.posit.cloud/)** (Posit Connect Cloud ; quelques secondes de chargement si elle est en veille)

Tableau de bord interactif (flexdashboard + Shiny) croisant les logements sociaux (RPLS 2025) et les centres de santé (BPE 2025)
- **Indicateur** : distance de chaque parcelle de logements sociaux au centre de santé le plus proche, et nombre de centres à moins de 3 km
- **Filtres** : département, type de logement, année de construction, éloignement minimal (pour isoler les logements les moins bien desservis)
- **Sorties** : carte Leaflet (couleur au choix, taille proportionnelle au nombre de logements, clusters), distribution des distances (densité ou histogramme), indicateurs clés
- **Optimisation** : `reactive()` partagé, `debounce()`, `leafletProxy()` pour mettre la carte à jour sans la reconstruire
