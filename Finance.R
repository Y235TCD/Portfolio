# =============================================================================
# Analyse des rendements boursiers : S&P 500 et multi-actifs (Orange, Danone, CAC 40)
# Auteur : Saleh Ben Haliki Youssouf
# L3 Finance
# =============================================================================
#
# Modifications (décembre 2026) :
# - Packages : library(pacman) + p_load() au lieu de install.packages() à chaque lancement
# - Période figée (01/12/2020 - 30/11/2025) au lieu de Sys.Date() : résultats reproductibles
# - Statistiques calculées sur les rendements SIMPLES mensuels : la formule d'annualisation
#   (1 + moyenne)^12 - 1 était appliquée à des log-rendements, elle est juste sur des rendements simples
# - Risque de portefeuille (sections 10-11) : calculé sur les RENDEMENTS mensuels
#   et non plus sur les prix ajustés (variance des niveaux de prix = sans sens financier)
# - Fusion des prix : na.omit() pour ne garder que les dates communes aux trois actifs
# - Régressions : séries converties en numérique (as.numeric) pour éviter les soucis d'alignement xts
# - Ajout : tableau récapitulatif par actif (rendement, volatilité, Sharpe, skewness, perte maximale)
#   enregistré dans resultats/resume_actifs.csv
# - Ajout : frontière rendement/risque Orange-Danone, portefeuille de variance minimale,
#   figure enregistrée dans figures/rendements.jpg
# =============================================================================

# =============================================================================
#  Chargement des packages
# =============================================================================
library(pacman)
p_load(quantmod, moments, ggplot2, zoo, xts, scales)

dir.create("figures", showWarnings = FALSE)
dir.create("resultats", showWarnings = FALSE)

# =============================================================================
# 1. Définition de la période d'étude (figée)
# =============================================================================
start_date <- as.Date("2020-12-01")
end_date   <- as.Date("2025-11-30")
risk_free_rate <- 3          # taux sans risque annuel en %, utilisé pour le ratio de Sharpe

# =============================================================================
# 2. Fonction pour récupérer les rendements quotidiens
# =============================================================================
get_daily_stock_return.fct <- function(ticker.arg, start_date.arg, end_date.arg) {

  price.xts <- getSymbols(
    Symbols = ticker.arg,
    src = "yahoo",
    from = start_date.arg,
    to = end_date.arg,
    auto.assign = FALSE
  )

  price_adj.xts <- Ad(price.xts)                           # Prix ajustés
  return.xts <- dailyReturn(price_adj.xts, type = "log")  # Rendements log
  return(return.xts)
}

# =============================================================================
# 3. Analyse des rendements quotidiens du S&P 500
# =============================================================================

sp500_return.xts <- get_daily_stock_return.fct("^GSPC", start_date, end_date)

# Graphique des rendements quotidiens
df <- data.frame(
  Date = index(sp500_return.xts),
  LogRendement = as.numeric(sp500_return.xts)
)

ggplot(df, aes(x = Date, y = LogRendement)) +
  geom_line(aes(color = LogRendement > 0), linewidth = 0.4, alpha = 0.7) +
  scale_color_manual(values = c("TRUE" = "#27ae60", "FALSE" = "#c0392b"),
                     guide = "none") +
  geom_hline(yintercept = 0, linetype = "dashed", color = "gray40", linewidth = 0.6) +
  labs(
    title = "Rendements Logarithmiques Quotidiens du S&P 500",
    subtitle = paste("Période:", format(min(df$Date), "%Y"), "à", format(max(df$Date), "%Y")),
    x = NULL,
    y = "Log-rendement"
  ) +
  theme_minimal(base_size = 12) +
  theme(
    plot.title = element_text(face = "bold", size = 15, hjust = 0.5),
    plot.subtitle = element_text(size = 9, hjust = 0.5, color = "gray50"),
    panel.grid.minor = element_blank(),
    panel.grid.major.x = element_line(color = "gray90", linewidth = 0.3),
    panel.grid.major.y = element_line(color = "gray90", linewidth = 0.3),
    axis.text = element_text(color = "gray30"),
    plot.margin = margin(15, 15, 15, 15)
  )

# Préparation des séries pour régression (rendement d'aujourd'hui vs hier)
today_return.xts <- sp500_return.xts[-1]
last_position <- length(sp500_return.xts)
yesterday_return.xts <- sp500_return.xts[-last_position]

# Régression
model.lst <- lm(as.numeric(today_return.xts) ~ as.numeric(yesterday_return.xts))
coef(model.lst)           # Alpha et Bêta

# Nuage de points et droite de régression
return.df <- data.frame(as.numeric(today_return.xts), as.numeric(yesterday_return.xts))
names(return.df) <- c("today_return.col", "yesterday_return.col")

plot(return.df$yesterday_return.col, return.df$today_return.col,
     xlab = "Rendement (t-1)", ylab = "Rendement (t)",
     main = "Nuage de points S&P 500 (t vs t-1)",
     pch = 16, cex = 0.3)
abline(h = 0, v = 0, col = "grey")
abline(model.lst, col = "red", lwd = 1.5)

# Filtrage des valeurs aberrantes (-5% < rendement < 5%)
filtered_return.df <- return.df[
  return.df$today_return.col > -0.05 &
    return.df$today_return.col < 0.05 &
    return.df$yesterday_return.col > -0.05 &
    return.df$yesterday_return.col < 0.05,
]

# Nouveau graphique avec données filtrées
plot(filtered_return.df$yesterday_return.col, filtered_return.df$today_return.col,
     xlab = "Rendement (t-1)", ylab = "Rendement (t)",
     main = "Nuage filtré S&P500",
     pch = 16, cex = 0.3)
abline(h = 0, v = 0, col = "grey")
model.lst <- lm(filtered_return.df[,1] ~ filtered_return.df[,2])
abline(model.lst, col = "red", lwd = 1.5)

# =============================================================================
# 4. Analyse multi-actifs : Orange, Danone, CAC40
# =============================================================================

# Fonction pour récupérer les prix ajustés
get_daily_stock_price.fct <- function(ticker.arg, start_date.arg, end_date.arg) {
  price.xts <- getSymbols(
    Symbols = ticker.arg,
    src = "yahoo",
    from = start_date.arg,
    to = end_date.arg,
    auto.assign = FALSE
  )
  return(Ad(price.xts))
}

# Récupération des prix
ORA_adj.xts <- get_daily_stock_price.fct("ORA.PA", start_date, end_date)
BN_adj.xts  <- get_daily_stock_price.fct("BN.PA", start_date, end_date)
C40_adj.xts <- get_daily_stock_price.fct("C40.PA", start_date, end_date)

# Fusion et renommage des colonnes (dates communes uniquement)
prices.xts <- na.omit(merge(ORA_adj.xts, BN_adj.xts, C40_adj.xts))
names(prices.xts) <- c("ORA.PA", "BN.PA", "C40.PA")

# =============================================================================
# 5. Conversion en données mensuelles et normalisation
# =============================================================================
prices_monthly.xts <- to.monthly(prices.xts, indexAt = "lastof", OHLC = FALSE)

# Normalisation Base 100
normalized_prices.xts <- merge(
  100 * prices_monthly.xts[,1] / as.numeric(prices_monthly.xts[1,1]),
  100 * prices_monthly.xts[,2] / as.numeric(prices_monthly.xts[1,2]),
  100 * prices_monthly.xts[,3] / as.numeric(prices_monthly.xts[1,3])
)
names(normalized_prices.xts) <- c("ORA.PA", "BN.PA", "C40.PA")

# Tracé des prix normalisés
plot.xts(normalized_prices.xts, col = c("orange","blue","red"), main="Prix normalisés")

# =============================================================================
# 6. Calcul des rendements mensuels
# =============================================================================
# Log-rendements : pour les graphiques et histogrammes
monthly_log_returns.xts <- na.omit(diff(log(prices_monthly.xts)))

# Rendements simples : pour les statistiques annualisées et le portefeuille
# (le rendement d'un portefeuille est la moyenne pondérée des rendements SIMPLES)
monthly_returns.xts <- na.omit(prices_monthly.xts / lag.xts(prices_monthly.xts) - 1)

# Conversion en data.frame pour chaque actif
return_orange.df <- as.data.frame(monthly_returns.xts[,1])
return_danone.df <- as.data.frame(monthly_returns.xts[,2])
return_cac40.df  <- as.data.frame(monthly_returns.xts[,3])

# =============================================================================
# 7. Graphiques des rendements mensuels
# =============================================================================
plot.xts(monthly_log_returns.xts[,1], col = "orange", main="Rendements Orange")
plot.xts(monthly_log_returns.xts[,2], col = "blue", main="Rendements Danone")
plot.xts(monthly_log_returns.xts[,3], col = "red", main="Rendements CAC40")

# Histogrammes
bins.vec <- seq(from=-0.225, to=0.2, by=0.025)
hist(monthly_log_returns.xts[,1], breaks=bins.vec, col="orange")
hist(monthly_log_returns.xts[,2], breaks=bins.vec, col="blue")
hist(monthly_log_returns.xts[,3], breaks=bins.vec, col="red")

# =============================================================================
# 8. Nuages de points et régressions
# =============================================================================
scatter_plot.fct <- function(explained_series.arg, explanatory_series.arg) {
  plot(explanatory_series.arg, explained_series.arg, pch=16, cex=0.8)
  model <- lm(explained_series.arg ~ explanatory_series.arg)
  abline(model, lwd=2, col="red")
}

# Exemple : Orange vs Danone, Orange vs CAC40, Danone vs CAC40
scatter_plot.fct(return_danone.df[,1], return_orange.df[,1])
scatter_plot.fct(return_cac40.df[,1], return_orange.df[,1])
scatter_plot.fct(return_danone.df[,1], return_cac40.df[,1])

# =============================================================================
# 9. Statistiques sommaires (annualisées, sur rendements simples mensuels)
# =============================================================================
# Perte maximale (max drawdown) : plus forte baisse depuis un plus haut, sur prix quotidiens
max_drawdown.fct <- function(price.arg) {
  p <- as.numeric(price.arg)
  min(p / cummax(p) - 1)
}

stats_actif.fct <- function(monthly_return.arg, daily_price.arg) {
  r <- as.numeric(monthly_return.arg)
  rendement_annuel  <- 100 * ((1 + mean(r))^12 - 1)        # en %
  volatilite_annuel <- 100 * sd(r) * sqrt(12)              # en %
  data.frame(
    rendement_annuel_pct  = rendement_annuel,
    volatilite_annuel_pct = volatilite_annuel,
    sharpe                = (rendement_annuel - risk_free_rate) / volatilite_annuel,
    skewness              = skewness(r),
    perte_max_pct         = 100 * max_drawdown.fct(daily_price.arg)
  )
}

resume_actifs.df <- rbind(
  cbind(actif = "Orange", stats_actif.fct(monthly_returns.xts[,1], prices.xts[,1])),
  cbind(actif = "Danone", stats_actif.fct(monthly_returns.xts[,2], prices.xts[,2])),
  cbind(actif = "CAC 40", stats_actif.fct(monthly_returns.xts[,3], prices.xts[,3]))
)

# Garde les noms d'origine pour la suite du script
mean_annual_orange <- resume_actifs.df$rendement_annuel_pct[1]
mean_annual_danone <- resume_actifs.df$rendement_annuel_pct[2]
mean_annual_cac40  <- resume_actifs.df$rendement_annuel_pct[3]
sd_annual_orange   <- resume_actifs.df$volatilite_annuel_pct[1]
sd_annual_danone   <- resume_actifs.df$volatilite_annuel_pct[2]
sd_annual_cac40    <- resume_actifs.df$volatilite_annuel_pct[3]
(sharpe_orange <- resume_actifs.df$sharpe[1])
(sharpe_danone <- resume_actifs.df$sharpe[2])
(sharpe_cac40  <- resume_actifs.df$sharpe[3])
(skew_orange   <- resume_actifs.df$skewness[1])
(skew_danone   <- resume_actifs.df$skewness[2])
(skew_cac40    <- resume_actifs.df$skewness[3])

# Corrélation des rendements mensuels
(correlations.mat <- round(cor(monthly_returns.xts), 2))

# =============================================================================
# 10. Calcul du risque d'un portefeuille binaire (sur RENDEMENTS mensuels)
# =============================================================================
portfolio_sd.fct <- function(stock1.arg, stock2.arg, weight.arg) {
  return.df <- na.omit(data.frame(stock1 = as.numeric(stock1.arg), stock2 = as.numeric(stock2.arg)))
  w1 <- weight.arg
  w2 <- 1 - weight.arg
  var1 <- var(return.df$stock1)
  var2 <- var(return.df$stock2)
  cov12 <- cov(return.df$stock1, return.df$stock2)
  portfolio_sd <- sqrt(w1^2*var1 + w2^2*var2 + 2*w1*w2*cov12)
  return(portfolio_sd)        # écart-type MENSUEL
}

# Test de la fonction (rendements mensuels, et non plus prix)
portfolio_sd.fct(monthly_returns.xts[,1], monthly_returns.xts[,3], 0.5)   # Orange / CAC 40
portfolio_sd.fct(monthly_returns.xts[,3], monthly_returns.xts[,2], 0.8)   # CAC 40 / Danone
portfolio_sd.fct(monthly_returns.xts[,1], monthly_returns.xts[,2], 0.2)   # Orange / Danone

# =============================================================================
# 11. Relation entre poids dans le portefeuille et risque (Orange / Danone)
# =============================================================================
r_orange <- as.numeric(monthly_returns.xts[,1])
r_danone <- as.numeric(monthly_returns.xts[,2])

weights.vec <- seq(0, 1, by = 0.01)
frontiere.df <- do.call(rbind, lapply(weights.vec, function(w) {
  r_p <- w * r_orange + (1 - w) * r_danone          # rendement mensuel du portefeuille
  data.frame(
    poids_orange       = w,
    rendement_annuel   = 100 * ((1 + mean(r_p))^12 - 1),
    volatilite_annuel  = 100 * sd(r_p) * sqrt(12)
  )
}))
frontiere.df$sharpe <- (frontiere.df$rendement_annuel - risk_free_rate) / frontiere.df$volatilite_annuel

# Portefeuille de variance minimale
min_var.df <- frontiere.df[which.min(frontiere.df$volatilite_annuel), ]
min_var.df

# Tracé de l'écart-type en fonction du poids (graphique d'origine, désormais sur rendements)
plot(frontiere.df$poids_orange, frontiere.df$volatilite_annuel, type="l",
     col="blue", lwd=2,
     xlab="Poids Orange dans le portefeuille",
     ylab="Volatilité annuelle du portefeuille (%)",
     main="Risque vs poids dans le portefeuille")

# =============================================================================
# 12. Figure pour le portfolio : frontière rendement/risque
# =============================================================================
# Points des trois actifs seuls, avec leur ratio de Sharpe
points.df <- data.frame(
  nom        = resume_actifs.df$actif,
  volatilite = resume_actifs.df$volatilite_annuel_pct,
  rendement  = resume_actifs.df$rendement_annuel_pct,
  etiquette  = sprintf("%s\nSharpe %s", resume_actifs.df$actif,
                       format(round(resume_actifs.df$sharpe, 2), decimal.mark = ","))
)
min_var_label <- sprintf("Variance minimale\n%s %% Orange · vol. %s %%",
                         round(100 * min_var.df$poids_orange),
                         format(round(min_var.df$volatilite_annuel, 1), decimal.mark = ","))

pct <- label_number(accuracy = 1, decimal.mark = ",", suffix = " %")

fig <- ggplot(frontiere.df, aes(x = volatilite_annuel, y = rendement_annuel)) +
  geom_path(colour = "#1d6fa5", linewidth = 1.2) +
  geom_point(data = points.df, aes(x = volatilite, y = rendement),
             colour = "#134b70", size = 3) +
  geom_text(data = points.df, aes(x = volatilite, y = rendement, label = etiquette),
            hjust = -0.12, vjust = 0.5, size = 3.4, lineheight = 0.9, colour = "#1f2933") +
  geom_point(data = min_var.df, aes(x = volatilite_annuel, y = rendement_annuel),
             shape = 21, fill = "white", colour = "#e4572e", size = 3.5, stroke = 1.4) +
  geom_text(data = min_var.df, aes(x = volatilite_annuel, y = rendement_annuel),
            label = min_var_label, hjust = 1.08, vjust = 0.5, size = 3.4,
            lineheight = 0.9, colour = "#e4572e") +
  geom_hline(yintercept = 0, colour = "grey70", linewidth = 0.4) +
  scale_x_continuous(labels = pct, expand = expansion(mult = c(0.25, 0.3))) +
  scale_y_continuous(labels = pct, expand = expansion(mult = 0.15)) +
  labs(
    title    = "Portefeuille Orange–Danone : rendement et risque",
    subtitle = sprintf("Rendements mensuels, %s – %s · courbe : de 100 %% Danone à 100 %% Orange · Sharpe avec taux sans risque de %s %%",
                       format(start_date, "%m/%Y"), format(end_date, "%m/%Y"), risk_free_rate),
    x        = "Volatilité annuelle",
    y        = "Rendement annuel",
    caption  = "Source : Yahoo Finance (cours ajustés) · CAC 40 : ETF Amundi C40.PA"
  ) +
  theme_minimal(base_size = 12) +
  theme(
    plot.title         = element_text(face = "bold", size = 15, colour = "#1f2933"),
    plot.subtitle      = element_text(size = 9, colour = "grey40"),
    plot.caption       = element_text(size = 8, colour = "grey50"),
    panel.grid.minor   = element_blank(),
    panel.grid.major   = element_line(colour = "grey92", linewidth = 0.3),
    axis.text          = element_text(colour = "grey30"),
    plot.background    = element_rect(fill = "white", colour = NA),
    plot.margin        = margin(15, 20, 15, 15)
  )

print(fig)
ggsave("figures/rendements.jpg", fig, width = 8, height = 5, dpi = 200, bg = "white")

# =============================================================================
# 13. Tableau récapitulatif
# =============================================================================
resume_affiche.df <- resume_actifs.df
resume_affiche.df[, -1] <- round(resume_affiche.df[, -1], 2)
print(resume_affiche.df, row.names = FALSE)
cat(sprintf("\nPortefeuille de variance minimale Orange/Danone : %s %% Orange, volatilité %s %%, rendement %s %%, Sharpe %s\n",
            round(100 * min_var.df$poids_orange),
            round(min_var.df$volatilite_annuel, 1),
            round(min_var.df$rendement_annuel, 1),
            round(min_var.df$sharpe, 2)))

write.csv(resume_affiche.df, "resultats/resume_actifs.csv", row.names = FALSE)
write.csv(round(frontiere.df, 4), "resultats/frontiere_orange_danone.csv", row.names = FALSE)
