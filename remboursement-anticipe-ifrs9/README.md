# Remboursement anticipé et pertes attendues IFRS 9

**Crédits immobiliers américains à taux fixe (Freddie Mac, générations 2010 à 2026)**

Un crédit immobilier à 30 ans dure rarement 30 ans : l'emprunteur le rembourse par anticipation quand il vend son bien ou
quand il peut refinancer à un meilleur taux. Ce projet répond à deux questions de gestion des risques :

1. **Quels facteurs de risque de crédit pèsent sur la probabilité de remboursement anticipé (RA) à un an ?**
2. **Comment intégrer le RA dans les pertes de crédit attendues (ECL) IFRS 9, et qu'est-ce que cela change ?**

📄 **Rapport complet (31 pages) : [`docs/remboursement-anticipe-ecl-ifrs9.pdf`](docs/remboursement-anticipe-ecl-ifrs9.pdf)**

## Résultats clés

Portefeuille de 326 590 prêts actifs à fin mars 2026 (78,7 Md$ d'encours), sur un échantillon de 805 591 prêts.

| | |
|---|---|
| **Le crédit freine le refinancement** | À 1 point d'incitation, un prêt de référence a 53 % de chances d'être remboursé dans l'année, contre 20 % avec une LTV courante de 110 % et 40 % avec un FICO de 600. |
| **Le RA divise l'ECL à vie par plus de deux** | ECL à vie centrale : 424,0 M$ sans RA, 186,8 M$ avec le modèle de RA (−56 %). |
| **Un RA constant ne suffit pas** | Avec un taux de RA historique constant (CPR de 12,3 %), l'ECL à vie est surestimée de 20 % (224,2 M$) et ne réagit pas aux taux. |
| **L'ECL dépend fortement des taux** | Choc de −200 pb : ECL à vie de 84,1 M$, durée de vie de 6,2 à 3,0 ans. Choc de +200 pb : 274,1 M$, durée de vie de 9,7 ans. |
| **ECL IFRS 9 retenue** | 52,2 M$, soit 6,6 pb de l'encours, pondérée sur trois scénarios macroéconomiques : 48,9 M$ d'ECL à 12 mois pour les 323 800 prêts en stage 1 (99,2 % de l'encours) et 3,3 M$ d'ECL à vie pour les 2 790 prêts en stage 2. |
| **Le défaut a une date** | Le défaut culmine vers 29 mois d'âge ; au franchissement des 90 jours, le solde est figé 3 mensualités plus tôt (mode observé). Prendre l'EAD au dernier paiement, intérêts impayés compris, augmente l'ECL retenue de 6,1 %. |

<p align="center">
  <img src="outputs/figures/modeles_facteurs_ra.png" width="85%" alt="Probabilité de RA à 12 mois selon l'incitation et le profil de crédit">
</p>

<p align="center">
  <img src="outputs/figures/ecl_pont.png" width="85%" alt="Pont de l'ECL à vie sans RA à l'ECL retenue">
</p>

<p align="center">
  <img src="outputs/figures/ecl_stages.png" width="85%" alt="Composition de l'ECL retenue par stage">
</p>

## Méthode

- **Deux modèles de hasard en temps discret** (logits mensuels) pour le RA et le défaut, traités comme des **risques concurrents**. Le RA dépend de l'incitation au refinancement (taux du contrat − taux de marché de même durée), d'un terme de verrouillage hors de la monnaie et d'interactions avec le profil de crédit (FICO, LTV courante, montant, burnout).
- **Validation hors période** : estimation sur 2010–2019, test sur 2020–2025 sur des prêts jamais vus (AUC de 0,75 pour le RA et de 0,76 pour le défaut hors 2020–2021) ; erreurs-types groupées par prêt et par mois.
- **Scénarios macroéconomiques tirés d'un BVAR** mensuel (PMMS, prix immobiliers FHFA, chômage) avec a priori de Minnesota ; trois scénarios pondérés par quadrature, contrôlés par Monte-Carlo.
- **Moteur ECL à risques concurrents** : survie commune aux deux hasards, EAD au dernier paiement avant le défaut (mensualités impayées mesurées dans les données, intérêts courus compris), LGD structurelle nette de l'assurance hypothécaire, actualisation au taux effectif, staging IFRS 9.
- **Deux couches de scénarios séparées** : les scénarios IFRS 9 pondérés, et des chocs de taux de ±200 pb à macroéconomie constante pour isoler le canal des taux ; décomposition de l'écart entre scénarios en effet taux, effet macro et interaction.

## Reproduire

Les données de prêts ne sont pas redistribuées. Elles proviennent du
[Single-Family Loan-Level Dataset de Freddie Mac](https://www.freddiemac.com/research/datasets/sf-loanlevel-dataset)
(accès gratuit après inscription) ; le fichier attendu est `data/raw/freddie_mac_echantillon.csv.gz`, ou un autre chemin
indiqué par la variable `ECL_DATA`. Les séries de marché (FRED, FHFA) sont dans `data/external/`.

```bash
conda env create -f environment.yml
conda activate ecl-prepay
python run_all.py          # tests, puis tout le pipeline (environ 1 h sur un portable)
```

Chaque étape peut aussi se lancer seule (`python pipeline/05_ecl.py`, etc.). Toutes les hypothèses d'expert sont dans
`config/`, jamais dans le code, et chaque chiffre du rapport est lu dans les sorties du pipeline
(`pipeline/07_chiffres_rapport.py`).

| Étape | Script | Rôle |
|---|---|---|
| S1–S2 | `01_scenarios.py`, `02_validation_scenarios.py` | Générateur BVAR, trois scénarios, backtest |
| S3 | `03_etude_taux.py` | Cycles de taux, régimes, position du portefeuille |
| S4–S4c | `04_modeles.py`, `04b_facteurs_ra.py`, `04c_date_defaut.py` | Modèles de RA et de défaut, validation, lecture des facteurs, moment du défaut et solde au défaut |
| S5 | `05_ecl.py` | ECL IFRS 9, staging, contrôle Monte-Carlo |
| S6 | `06_sensibilites.py` | Chocs de taux, décomposition, lien avec l'IRRBB |
| S5b | `05b_robustesse.py` | Comparaison à un RA constant, sensibilités (LGD, chômage, EAD) |
| S7 | `07_chiffres_rapport.py` | Chiffres et tableaux du rapport LaTeX |

## Structure

```
config/      hypothèses d'expert et paramètres (YAML)
data/        données (brutes non versionnées) et séries de marché
docs/        rapport PDF et sources LaTeX
outputs/     figures et tableaux produits par le pipeline
pipeline/    étapes S1 à S7
src/         paquet ecl_prepay (données, marché, scénarios, modèles, IFRS 9)
tests/       tests automatiques (pytest)
```

## Limites

Le staging ne repose que sur le retard de paiement (pas d'historique de paiement dans les données) ; la LGD est
structurelle, faute de données de perte, et c'est l'hypothèse qui pèse le plus ; la sensibilité au chômage est tirée de
la littérature ; sous une baisse de 200 pb, le modèle de RA extrapole au-delà des incitations observées. Le détail est
dans la section 8 du rapport.

---

*Sujet inspiré du DRiM Game 2026.*
