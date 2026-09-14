# Portfolio 

**Saleh Ben Haliki Youssouf** | Master Maserati Data Science  
📧 youssoufsalehhaliki@gmail.com

---

## 🎯 Compétences

**Finance Quantitative** • Analyse économétrique • Machine Learning • Backtesting • Python • R • SAS • Excel

---

## 📊 Projets

### 🏆 Détection Fraude Bancaire - Machine Learning
Classification ML sur 550k transactions avec déséquilibre de classes 50/50
- **Modèle** : Logistic Regression | **AUC-ROC** : 0.95+ | **F1-Score** : Excellent
- **Stack** : Python, scikit-learn, pandas, imbalanced-learn
- [📓 Notebook Jupyter](./Projet%20Kaggle%20Credit%20Crad%20Fraude.ipynb) | [📄 PDF](./Projet%20Kaggle%20Credit%20Fraud.pdf)

### 🏆 Détection Fraude Bancaire V2 - Comparaison de Modèles
Classification ML sur dataset indépendant - comparaison de 3 algorithmes
- **Modèles testés** : Logistic Regression, Random Forest, XGBoost
- **Meilleur modèle** : XGBoost | **Accuracy** : 99.89% | **Precision** : 99.90% | **Recall** : 99.89% | **F1-Score** : 99.89%
- **Stack** : Python, XGBoost, scikit-learn, pandas
- [📓 Notebook Jupyter](./Projet%20kaggle%202.ipynb)

### 💹 Backtesting Capgemini - Trading Algorithmique
Comparaison de 3 stratégies (Filtres, Moyennes Mobiles, RSI) sur 1,286 jours
- **Meilleure stratégie** : RSI 30j/20% → **+1,218€** (+22× vs MM)
- **Période** : 2020-2024 | **Buy & Hold** : +54.9%
- [📊 Fichier Excel](./Analyse%20capgemini.xlsx)

### 📈 Analyse Rendements Boursiers - Finance Quantitative
Analyse multi-actifs (S&P500, Orange, Danone, CAC40) sur 5 ans
- **Métriques** : Sharpe ratio, skewness, volatilité, optimisation portefeuille
- **Outils** : R, quantmod, ggplot2, régression autocorrélation
- [💻 Script R](./Finance.R)


### 🛢️ Mémoire Master 1 - Econométrie
Base trimestrielle 2010-2024 : Impact chocs pétroliers sur le risque de défaut souverain du Nigeria 
- **Données** : 60 trimestres (49 pour le ratio dette/PIB), 20 variables (pétrole, macro, dette)
- **Méthodes** : MCO (Newey-West), VAR (Cholesky, IRF bootstrap 10 000 réplications), interpolation Denton-Cholette, tests de stationnarité (ADF/KPSS/PP + ERS/Schmidt-Phillips/Zivot-Andrews)
- **Résultat clé** : l'effet du prix du pétrole sur le spread souverain est indirect et conditionnel au canal budgétaire
  - MCO — canal dette publique : prix réel du pétrole significatif à 1% (β = -0.121, p < 0.001) ; ratio dette/PIB significatif à 1% (β = 1.973, p = 0.002)
  - VAR4 réordonné (choc structurel sur le ratio dette/PIB) : réponse du spread jusqu'à **+0.63 à +0.70 pp** au 3ème trimestre, IC à 90% excluant zéro sur 4 à 6 trimestres
  - Chaîne de transmission validée : choc pétrolier négatif → baisse des recettes → hausse de l'endettement → dégradation du spread souverain
  - Canaux court terme (taux de change, inflation) non significatifs, contrairement au canal budgétaire structurel
- **Conclusion** : c'est moins le niveau du prix du pétrole que la gestion budgétaire de la rente pétrolière qui détermine le risque souverain perçu par les marchés
- [📄 Mémoire complet](./Memoire.pdf)  [💻 Script R](./projet.R)
---

## 🛠️ Stack Technique

| Domaine | Technologies |
|---------|-------------|
| **Langages** | Python, R, SAS, Excel |
| **ML/Stats** | scikit-learn, imbalanced-learn, tseries |
| **Viz** | matplotlib, seaborn, ggplot2 |
| **Finance** | quantmod, Yahoo Finance API |
| **Data** | pandas, numpy, dplyr, tempdisagg |

---

## 📈 Résultats Clés

```
✓ Détection fraude : 95%+ AUC-ROC sur 550k transactions
✓ Detection de Fraude 2: XGboost F1 score 99.89%
✓ Trading algo : +1,218€ stratégie RSI (vs +64€ MM)
✓ Base économétrique : 60 trimestres × 20 variables (6 sources)
✓ Analyse quantitative : Sharpe, optimisation portefeuille, tests autocorrélation
```

---

## 🚀 Installation Rapide

```bash
# Cloner le repo
git clone https://github.com/votre-username/portfolio.git
cd portfolio

# Python (Fraud Detection)
pip install pandas numpy matplotlib seaborn scikit-learn imbalanced-learn
jupyter notebook "Projet Kaggle Credit Crad Fraude.ipynb"

# R (Rendements Boursiers)
Rscript Finance.R

# R (Mémoire Nigeria)
Rscript projet.R
```

---

## 📁 Fichiers

- **Projet Kaggle Credit Crad Fraude.ipynb** - ML Détection fraude
- **Projet kaggle 2.ipynb**- ML détection de fraude-Comparaison de modèle
- **Analyse capgemini.xlsx** - Backtesting stratégies trading
- **Finance.R** - Analyse rendements boursiers
- **projet.R** - Construction base Nigeria
-**Memoire.pdf** - Mémoire : Impact des chocs pétroliers sur le risque de défaut souverain au Nigeria (2010-2024)
- **Impact du niveau d'éducation en Malaisie.docx** - Étude économique

---

**Dernière mise à jour** : Septembre  2026

