# Accès aux centres de santé en Centre-Val de Loire

Tableau de bord interactif (R, flexdashboard + Shiny) qui croise les **logements sociaux** (RPLS 2025, SDES) et les
**centres de santé** (BPE 2025, INSEE) de la région Centre-Val de Loire.

👉 **[Ouvrir l'application en ligne](https://01a2426a-7ed6-c5a3-65d3-1118cbc3dedd.share.connect.posit.cloud/)** (Posit Connect Cloud)

- **Indicateurs** : distance de chaque parcelle au centre de santé le plus proche ; nombre de centres à moins de 3 km
- **Filtres** : département, type de logement, année de construction, éloignement minimal (pour isoler les logements les moins bien desservis)
- **Sorties** : carte Leaflet (couleur au choix, taille proportionnelle au nombre de logements, clusters), distribution des distances (densité ou histogramme), parcelles affichées et distance médiane
- **Optimisation** : `reactive()` partagé, `debounce()`, `leafletProxy()` pour mettre la carte à jour sans la reconstruire

## Lancer en local

Ouvrir `app.Rmd` dans RStudio puis **Run Document**. Les données préparées sont dans `data/`.

*Sources : RPLS 2025 (SDES), BPE 2025 (INSEE).*
