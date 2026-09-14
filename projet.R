# ============================================================================
# PROJET : Impact des chocs pétroliers sur le risque de défaut souverain
#          Nigeria (2010-2024)
# AUTEUR : Saleh Ben Haliki Youssouf
# DATE   : Janvier 2025
# ============================================================================

library(lmtest)
library(sandwich)
library(vars)
library(tseries)
library(urca)
library(moments)
library(stargazer)
library(tempdisagg)
library(xtable)
library(zoo)
library(lubridate)
library(tempdisagg)
library(readxl)
library(writexl)
library(ggplot2)
library(tidyr)
library(dplyr)
library(tidyverse)
library(vars)

rep <- '/Users/youss/Documents/Cour Maserati /Memoire /Base de données'

# Palette de couleurs
color_primary <- "#2E86AB"
color_secondary <- "#A23B72"
color_tertiary <- "#F18F01"

# ============================================================================
# FONCTIONS HELPER
# ============================================================================

# Fonction pour créer le format de date standardisé "YYYY-Q#"
create_date_label <- function(year, quarter) {
  return(paste0(year, "-Q", quarter))
}

# Fonction pour convertir "2010-Q1" en date pour les graphiques
parse_quarter_date <- function(date_string) {
  as.Date(as.yearqtr(date_string, format = "%Y-Q%q"))
}

# ============================================================================
# SECTION 1 : VARIABLE DÉPENDANTE - SPREAD OBLIGATIONS 10 ANS
# ============================================================================

# ----------------------------------------------------------------------------
# 1.1 Rendements Nigeria 10 ans (Source: Investing.com)
# ----------------------------------------------------------------------------

nigeria_10y <- read_csv('/Users/youss/Downloads/Nigeria 10-Year Bond Yield Historical Data.csv') %>%
  mutate(
    Date = mdy(Date),
    year = year(Date),
    quarter = quarter(Date)
  ) %>%
  filter(year >= 2010, year <= 2024) %>%
  group_by(year, quarter) %>%
  summarise(yield_nigeria_10y = mean(Price, na.rm = TRUE), .groups = 'drop') %>%
  mutate(date = create_date_label(year, quarter)) %>%
  select(date, yield_nigeria_10y)

# ----------------------------------------------------------------------------
# 1.2 Rendements USA 10 ans (Source: FRED)
# ----------------------------------------------------------------------------

usa_10y <- read_excel("/Users/youss/Documents/GS10.xlsx", sheet = 2) %>%
  rename(Date = observation_date, Yield = GS10) %>%
  mutate(
    Date = ymd(Date),
    year = year(Date),
    quarter = quarter(Date)
  ) %>%
  filter(year >= 2010, year <= 2024) %>%
  group_by(year, quarter) %>%
  summarise(yield_usa_10y = mean(Yield, na.rm = TRUE), .groups = 'drop') %>%
  mutate(date = create_date_label(year, quarter)) %>%
  select(date, yield_usa_10y)

 
# ----------------------------------------------------------------------------
# 1.3 Calcul du Spread
# ----------------------------------------------------------------------------

spread_10y <- nigeria_10y %>%
  inner_join(usa_10y, by = "date") %>%
  mutate(spread_10y = yield_nigeria_10y - yield_usa_10y) %>%
  arrange(date)

cat("Observations spread 10Y:", nrow(spread_10y), "\n")
cat("Période:", min(spread_10y$date), "à", max(spread_10y$date), "\n")
cat("Moyenne spread:", round(mean(spread_10y$spread_10y), 2), "%\n")
cat("Écart-type:", round(sd(spread_10y$spread_10y), 2), "%\n")
cat("Maximum:", round(max(spread_10y$spread_10y), 2), "%\n")
cat("Mininum:", round(min(spread_10y$spread_10y), 2), "%\n")

# Graphique
ggplot(spread_10y, aes(x = parse_quarter_date(date), y = spread_10y)) +
  geom_line(color = "#D62828", linewidth = 1.2) +
  geom_hline(yintercept = 0, linetype = "dashed", color = "gray50") +
  scale_x_date(date_labels = "%Y", date_breaks = "2 years") +
  labs(
    x = "Année",
    y = "Spread (points de pourcentage)"
  ) +
  theme_minimal() +
  theme(plot.title = element_text(face = "bold", size = 14))

ggplot(spread_10y, aes(y = spread_10y)) +
  geom_boxplot(fill = "#D62828", alpha = 0.6) +
  labs(title = "Distribution Spread", y = "Spread (pp)") +
  theme_minimal() +
  theme(axis.text.x = element_blank(), axis.ticks.x = element_blank())

# ============================================================================
# SECTION 2 : VARIABLES PÉTROLIÈRES (2010-2024)
# ============================================================================

cat("\n=== SECTION 2 : VARIABLES PÉTROLIÈRES ===\n")

# ----------------------------------------------------------------------------
# 2.1 Production de pétrole (Source: Central Bank of Nigeria)
# ----------------------------------------------------------------------------

cbn_prod_nigeria <- read_excel('/Users/youss/Downloads/CRUDEOILDATACBN.xlsx')

nigeria_prod_trim_10_24 <- cbn_prod_nigeria %>%
  mutate(
    domProd = as.numeric(domProd),
    quarter = (tmonth - 1) %/% 3 + 1
  ) %>%
  filter(tyear >= 2010, tyear <= 2024) %>%
  group_by(year = tyear, quarter) %>%
  summarise(prod_mbpd = mean(domProd, na.rm = TRUE), .groups = 'drop') %>%
  mutate(date = create_date_label(year, quarter)) %>%
  select(date, prod_mbpd)

# ----------------------------------------------------------------------------
# 2.2 Exportations de pétrole (Source: Central Bank of Nigeria)
# ----------------------------------------------------------------------------

nigeria_export_trim_10_24 <- cbn_prod_nigeria %>%
  mutate(
    crudeOilExp = as.numeric(crudeOilExp),
    quarter = (tmonth - 1) %/% 3 + 1
  ) %>%
  filter(tyear >= 2010, tyear <= 2024) %>%
  group_by(year = tyear, quarter) %>%
  summarise(export_mbpd = mean(crudeOilExp, na.rm = TRUE), .groups = 'drop') %>%
  mutate(date = create_date_label(year, quarter)) %>%
  select(date, export_mbpd)

# ----------------------------------------------------------------------------
# 2.3 Prix du pétrole Brent (Source: Central Bank of Nigeria)
# ----------------------------------------------------------------------------

# Prix nominal
prix_brent_10_24 <- cbn_prod_nigeria %>%
  mutate(
    crudeOilPrice = as.numeric(crudeOilPrice),
    quarter = (tmonth - 1) %/% 3 + 1
  ) %>%
  filter(tyear >= 2010, tyear <= 2024) %>%
  group_by(year = tyear, quarter) %>%
  summarise(crudeOilPrice = mean(crudeOilPrice, na.rm = TRUE), .groups = 'drop') %>%
  mutate(date = create_date_label(year, quarter)) %>%
  select(date, crudeOilPrice)

# Graphique Prix Brent
ggplot(prix_brent_10_24, aes(x = parse_quarter_date(date), y = crudeOilPrice)) +
  geom_line(color = color_primary, linewidth = 1) +
  scale_x_date(date_labels = "%Y", date_breaks = "3 years") +
  labs( x = "Année", y = "Prix (USD/baril)") +
  theme_minimal()

# Boxplot Prix Brent
ggplot(prix_brent_10_24, aes(y = crudeOilPrice)) +
  geom_boxplot(fill = color_primary, alpha = 0.6) +
  labs(title = "Distribution Prix Brent", y = "Prix (USD/baril)") +
  theme_minimal() +
  theme(axis.text.x = element_blank(), axis.ticks.x = element_blank())

# CPI données IMF base 100
CPI_nigeria_imf <- read_csv("/Users/youss/Downloads/CPI.csv")

nigeria_cpi_10_24 <- CPI_nigeria_imf %>%
  pivot_longer(
    cols = starts_with("20"), 
    names_to = "date", 
    values_to = "CPI"
  ) %>%
  select(date, CPI)

# Prix réel
prix_réel_10_24 <- prix_brent_10_24 %>%
  mutate(prix_réel = crudeOilPrice / nigeria_cpi_10_24$CPI * 100) %>%
  select(date, prix_réel)

# Graphique Prix réel
ggplot(prix_réel_10_24, aes(x = parse_quarter_date(date), y = prix_réel)) +
  geom_line(color = color_secondary, linewidth = 1) +
  scale_x_date(date_labels = "%Y", date_breaks = "3 years") +
  labs(x = "Année", y = "Prix (USD/baril)") +
  theme_minimal()

# CPI usa

CPI_usa_imf <- read_csv('/Users/youss/Documents/CPI Usa.csv')

usa_cpi_10_24 <- CPI_usa_imf %>%
  pivot_longer(
    cols = starts_with("20"), 
    names_to = "date", 
    values_to = "CPI_USA"
  ) %>%
  select(date, CPI_USA)

# Prix réel CPI usa

prix_réel_usa_10_24 <- prix_brent_10_24 %>%
  mutate(prix_réel_USA = crudeOilPrice / usa_cpi_10_24$CPI_USA * 100) %>%
  select(date, prix_réel_USA)
summary(prix_réel_usa_10_24)
sd(prix_réel_usa_10_24$prix_réel_USA,na.rm=TRUE)

#Graphique  Prix réel Usa
ggplot(prix_réel_usa_10_24, aes(x = parse_quarter_date(date), y = prix_réel_USA)) +
  geom_line(color = color_secondary, linewidth = 1) +
  scale_x_date(date_labels = "%Y", date_breaks = "3 years") +
  labs(x = "Année", y = "Prix (USD/baril)") +
  theme_minimal()

# ----------------------------------------------------------------------------
# 2.4 Revenus pétroliers
# ----------------------------------------------------------------------------

# Revenus nominaux
nigeria_revenus_petroliers_10_24 <- prix_brent_10_24 %>%
  inner_join(nigeria_export_trim_10_24, by = "date") %>%
  mutate(
    year = as.numeric(substr(date, 1, 4)),
    quarter = as.numeric(substr(date, 7, 7)), 
    nb_jours = case_when(
      quarter == 1 ~ ifelse(leap_year(year), 91, 90),
      quarter == 2 ~ 91,
      quarter == 3 ~ 92,
      quarter == 4 ~ 92
    ),
    revenus_trim_MUSD_nominal = crudeOilPrice * export_mbpd * nb_jours
  ) %>%
  select(date, revenus_trim_MUSD_nominal)

# Revenus réels
nigeria_revenus_petroliers_réels_10_24 <- prix_réel_10_24 %>%
  inner_join(nigeria_export_trim_10_24, by = "date") %>%
  mutate(
    year = as.numeric(substr(date, 1, 4)),
    quarter = as.numeric(substr(date, 7, 7)),
    nb_jours = case_when(
      quarter == 1 ~ ifelse(leap_year(year), 91, 90),
      quarter == 2 ~ 91,
      quarter == 3 ~ 92,
      quarter == 4 ~ 92
    ),
    revenus_trim_MUSD_réel = prix_réel * export_mbpd * nb_jours
  ) %>%
  select(date, revenus_trim_MUSD_réel)

# ----------------------------------------------------------------------------
# 2.5 Part de production du Nigeria
# ----------------------------------------------------------------------------

# Données OPEP
opep_prod <- read_excel("/Users/youss/Downloads/CRUDEOILPRODUCTIONOPEP.xlsx", skip = 2)

# Production mondiale totale
opep_world <- opep_prod %>%
  slice(60)

# Production mondiale totale trimestrielle (2010-2024)
opep_world_10_24 <- opep_world %>%
  select(all_of(as.character(2010:2024))) %>%
  pivot_longer(cols = everything(), names_to = "Year", values_to = "Value") %>%
  crossing(Quarter = 1:4) %>%
  mutate(
    year = as.numeric(Year),
    quarter = Quarter,
    date = create_date_label(year, quarter),
    Prod = Value / 100
  ) %>%
  select(date, Prod)
opep_world_10_24 <- opep_world_10_24 %>%
  rename(Prod_World=Prod)

# Production des pays membres de l'OPEP
opep_membre <- opep_prod %>%
  slice(62)

# Production totale des pays membres (2010-2024)
opep_membre_10_24 <- opep_membre %>%
  select(all_of(as.character(2010:2024))) %>%
  pivot_longer(cols = everything(), names_to = "Year", values_to = "Value") %>%
  crossing(Quarter = 1:4) %>%
  mutate(
    year = as.numeric(Year),
    quarter = Quarter,
    date = create_date_label(year, quarter),
    Prod = Value / 100
  ) %>%
  select(date, Prod)
opep_membre_10_24 <- opep_membre_10_24%>%
  rename(Prod_opep = Prod) 
  

# Part du Nigeria dans la production mondiale et OPEP
nigeria_part_prod_10_24 <- nigeria_prod_trim_10_24 %>%
  inner_join(opep_world_10_24, by = "date", suffix = c("_nigeria", "_world")) %>%
  inner_join(opep_membre_10_24, by = "date") %>%
  mutate(
    part_mondiale = (prod_mbpd / Prod_World) * 100,
    part_opep = (prod_mbpd / Prod_opep) * 100
  ) %>%
  select(date, part_mondiale, part_opep)

# Graphiques de la part mondiale et OPEP
ggplot(nigeria_part_prod_10_24, aes(x = parse_quarter_date(date),format = "%Y-Q%q",
                                    y = part_mondiale)) +
  geom_line(color = color_secondary, linewidth = 1.2) +
  scale_x_date(date_labels = "%Y", date_breaks = "2 years") +
  labs(
    x = "Année", 
    y = "Part (%)"
  ) +
  theme_minimal() +
  theme(
    plot.title = element_text(face = "bold", size = 14),
    plot.subtitle = element_text(size = 11),
    axis.title = element_text(size = 11),
    axis.text = element_text(size = 10)
  )

ggplot(nigeria_part_prod_10_24, aes(x = parse_quarter_date(date), y = part_opep)) +
  geom_line(color = color_primary, linewidth = 1.2) +
  scale_x_date(date_labels = "%Y", date_breaks = "2 years") +
  labs(
    title = "Part de la production pétrolière du Nigeria dans la production mondiale des pays membre de l'OPEP",
    subtitle = "Période 2010-2024",
    x = "Année", 
    y = "Part (%)"
  ) +
  theme_minimal() +
  theme(
    plot.title = element_text(face = "bold", size = 14),
    plot.subtitle = element_text(size = 11),
    axis.title = element_text(size = 11),
    axis.text = element_text(size = 10)
  )

# ============================================================================
# SECTION 3 : VARIABLES MACROÉCONOMIQUES (2010-2024)
# ============================================================================

# ----------------------------------------------------------------------------
# 3.1 Taux de change Naira/USD (Source: FMI)
# ----------------------------------------------------------------------------

ERNaira_USD <- read_csv('/Users/youss/Downloads/ER.csv')

taux_change_10_24 <- ERNaira_USD %>%
  filter(TYPE_OF_TRANSFORMATION == "Period average") %>%
  select(matches("^[12][0-9]{3}-Q[1-4]")) %>%
  pivot_longer(everything(), names_to = "date_raw", values_to = "taux_change") %>%
  mutate(
    year = as.numeric(substr(date_raw, 1, 4)),
    quarter = as.numeric(substr(date_raw, 7, 7)),
    date = create_date_label(year, quarter)
  ) %>%
  filter(year >= 2010, year <= 2024, !is.na(taux_change)) %>%
  select(date, taux_change)

# Graphique + Boxplot Taux de change
ggplot(taux_change_10_24, aes(x = parse_quarter_date(date), y = taux_change)) +
  geom_line(color = color_secondary, linewidth = 1) +
  scale_x_date(date_labels = "%Y", date_breaks = "5 years") +
  labs(title = "Taux de change Naira/USD (2010-2024)",
       x = "Année", y = "NGN/USD") +
  theme_minimal()

ggplot(taux_change_10_24, aes(y = taux_change)) +
  geom_boxplot(fill = color_secondary, alpha = 0.6) +
  labs(title = "Distribution Taux change", y = "NGN/USD") +
  theme_minimal() +
  theme(axis.text.x = element_blank(), axis.ticks.x = element_blank())

# ----------------------------------------------------------------------------
# 3.2 Inflation CPI (Source: Central Bank of Nigeria)
# ----------------------------------------------------------------------------

inflation_cbn <- read_excel("/Users/youss/Downloads/Inflation_Data_in_Excel.xlsx")

nigeria_inflation_10_24 <- inflation_cbn %>%
  mutate(
    allItemsYearOn = as.numeric(gsub(",", ".", allItemsYearOn)),
    quarter = case_when(
      tmonth %in% 1:3 ~ 1,
      tmonth %in% 4:6 ~ 2,
      tmonth %in% 7:9 ~ 3,
      tmonth %in% 10:12 ~ 4
    )
  ) %>%
  filter(tyear >= 2010, tyear <= 2024) %>%
  group_by(year = tyear, quarter) %>%
  summarise(inflation = mean(allItemsYearOn, na.rm = TRUE), .groups = 'drop') %>%
  mutate(date = create_date_label(year, quarter)) %>%
  select(date, inflation)

# Graphique + Boxplot Inflation
ggplot(nigeria_inflation_10_24, aes(x = parse_quarter_date(date), y = inflation)) +
  geom_line(color = color_tertiary, linewidth = 1) +
  scale_x_date(date_labels = "%Y", date_breaks = "5 years") +
  labs(title = "Inflation CPI Nigeria (2010-2024)",
       x = "Année", y = "Inflation (%)") +
  theme_minimal()

ggplot(nigeria_inflation_10_24, aes(y = inflation)) +
  geom_boxplot(fill = color_tertiary, alpha = 0.6) +
  labs(title = "Distribution Inflation", y = "Inflation (%)") +
  theme_minimal() +
  theme(axis.text.x = element_blank(), axis.ticks.x = element_blank())

# ----------------------------------------------------------------------------
# 3.3 PIB (Source: Central Bank of Nigeria)
# ----------------------------------------------------------------------------

pib_nigeria_CBN<- read_excel('/Users/youss/Documents/Maserati 1 /Memoire /Base de données/Real_GDP_in_Excel.xlsx')

pib_nairas_trim_10_24 <- pib_nigeria_CBN %>%
  filter(tyear >= 2010, tyear <= 2024, period != "Annual") %>%
  mutate(
    PIB_milliards_Naira = as.numeric(gdPatCurrentMarketPrices),
    quarter = as.numeric(gsub("Q", "", period)),
    year = tyear,
    date = create_date_label(year, quarter)
  ) %>%
  select(date, PIB_milliards_Naira)

write_csv(pib_nairas_trim_10_24,file="/Users/youss/Downloads/Real_GDP_Nairas.csv")

# ----------------------------------------------------------------------------
# 3.4 Termes de l'échange (Source: FRED)
# ----------------------------------------------------------------------------

# Données Fred (2010-2024)
terms_of_trade_Fred <- read_excel(
  '/Users/youss/Documents/Maserati 1 /Memoire /Base de données/ Terms of Trade Nigeria Fred.xlsx',
  sheet = 2
)

terms_of_trade_nigeria_FRED <- terms_of_trade_Fred %>%
  rename(date = observation_date, termsoftrade = NGATTTIX) %>%
  mutate(date = year(as.Date(date))) %>%
  slice(11:25)

# Série temporelle annuelle
terms_of_trade_ts <- ts(terms_of_trade_nigeria_FRED$termsoftrade, start = 2010, frequency = 1)

# Indicateur trimestriel : Commodity Net Export Price Index (Source: FMI)
commodity_net_export_price <- read_csv('/Users/youss/Documents/Maserati 1 /Memoire /Base de données/Commodity Net Export Price Index, Individual Commodities Weighted by Ratio of Net Exports to GDP.csv')

commodity_net_export_price_trim_10_24 <- commodity_net_export_price %>%
  pivot_longer(cols = matches("^[0-9]{4}-M[0-9]{2}$"), names_to = "Date", values_to = "Valeur") %>%
  mutate(
    Valeur = as.numeric(Valeur),
    year = as.numeric(substr(Date, 1, 4)),
    month = as.numeric(substr(Date, 7, 8)),
    quarter = ceiling(month / 3)
  ) %>%
  filter(year >= 2010, year <= 2024) %>%
  group_by(year, quarter) %>%
  summarise(termsoftrade = mean(Valeur, na.rm = TRUE), .groups = 'drop') %>%
  mutate(date = create_date_label(year, quarter))

# Série temporelle trimestrielle
start_year <- commodity_net_export_price_trim_10_24$year[1]
start_quarter <- commodity_net_export_price_trim_10_24$quarter[1]

commodity_net_export_price_ts <- ts(
  commodity_net_export_price_trim_10_24$termsoftrade,
  start = c(start_year, start_quarter),
  frequency = 4
)

# INTERPOLATION DENTON-CHOLETTE
modele_denton_terms <- td(
  terms_of_trade_ts ~ 0 + commodity_net_export_price_ts, 
  method = "denton-cholette", 
  conversion = "mean", 
  criterion = "proportional"
)

terms_of_trade_valeur <- predict(modele_denton_terms)

terms_of_trade_trim_10_24 <- commodity_net_export_price_trim_10_24 %>%
  mutate(termsoftrade = as.numeric(terms_of_trade_valeur)) %>%
  select(date, termsoftrade)

# Graphique 
ggplot(terms_of_trade_trim_10_24, aes(x = parse_quarter_date(date), y = termsoftrade)) +
  geom_line(color = "blue", linewidth = 1) +
  scale_x_date(date_labels = "%Y", date_breaks = "5 years") +
  theme_minimal() +
  labs(
    title = "Termes de l'échange trimestriels (Désagrégation Denton)",
    subtitle = "Interpolation via Commodity Net Export Price Index (FMI)",
    x = "Année",
    y = "Indice des termes de l'échange"
  )

# Boxplot
ggplot(terms_of_trade_trim_10_24, aes(y = termsoftrade)) +
  geom_boxplot(fill = color_tertiary, alpha = 0.6) +
  labs(title = "Distribution termes à l'échange", y = "termsoftrade") +
  theme_minimal() +
  theme(axis.text.x = element_blank(), axis.ticks.x = element_blank())

# ----------------------------------------------------------------------------
# 3.5 Dette (Debt service DBMO)
# ----------------------------------------------------------------------------

# Données trimestrielles disponibles qu'a partir  de 2012 Q4 à 2024 Q4
debt_trimestriel_13_24 <- read_excel("/Users/youss/Documents/Debt_DBMO.xlsx") %>%
  mutate(
    date = gsub(" Q-?", "-Q", Date),
    dette_milliards_usd = as.numeric(`Total Public Debt( US$ K Millions)`)
  ) %>%
  select(date,dette_milliards_usd)

#Debt réel
debt_réel_12_24 <- debt_trimestriel_13_24 %>%
  left_join(taux_change_10_24, by = "date") %>%
  left_join(nigeria_cpi_10_24, by = "date") %>%
  mutate(
    dette_milliards_nairas = dette_milliards_usd * taux_change, 
    dette_milliards_nairas_réel = (dette_milliards_nairas / CPI) *100
  ) %>%
  select(date,dette_milliards_nairas,dette_milliards_nairas_réel)
# ----------------------------------------------------------------------------
# 3.6  Reserves de change (CBN)
# ----------------------------------------------------------------------------
reservs <- read_excel("/Users/youss/Documents/Export.xlsx")
str(reservs)

reserves_trimestriel <- reservs %>%
  mutate(Date = dmy(Date)) %>%
  filter(year(Date) >= 2010 & year(Date) <= 2024) %>%
  mutate(
    Annee     = year(Date),
    Trimestre = quarter(Date)
  ) %>%
  group_by(Annee, Trimestre) %>%
  slice_max(order_by = Date, n = 1) %>%
  ungroup() %>%
  arrange(Annee, Trimestre) %>%
  mutate(
    date = paste0(Annee, "-Q", Trimestre),
    `reserves de changes` = `Liquid (USD)` / 1e9
  ) %>%
  select(date, `reserves de changes`)%>%
  distinct()



# ============================================================================
# SECTION 4 : Kilian Index  (2010-2024)
# ============================================================================

killian_index <- read_excel("/Users/youss/Documents/igrea.xlsx")
killian_index_10_24 <- killian_index %>%
  rename(Date = 1, kilian_index = 2) %>%
  filter(!is.na(kilian_index)) %>%
  mutate(
    Annee     = year(Date),
    Trimestre = quarter(Date)
  ) %>%
  filter(Annee >= 2010 & Annee <= 2024) %>%
  group_by(Annee, Trimestre) %>%
  summarise(kilian_index = mean(kilian_index, na.rm = TRUE), .groups = 'drop') %>%
  arrange(Annee, Trimestre) %>%
  mutate(date = paste0(Annee, "-Q", Trimestre)) %>%
  select(date, kilian_index)

# ----------------------------------------------------------------------------
# Base Finale
# ----------------------------------------------------------------------------

# Fusion de toutes les variables
base_10_24 <- spread_10y %>%
  # Variables pétrolières
  left_join(prix_brent_10_24,by="date") %>%
  left_join(prix_réel_10_24, by = "date") %>%
  left_join(prix_réel_usa_10_24, by = "date") %>%
  left_join(nigeria_prod_trim_10_24, by = "date") %>%
  left_join(nigeria_revenus_petroliers_réels_10_24,by="date")%>%
  left_join(nigeria_revenus_petroliers_10_24,by="date")%>%
  left_join(nigeria_export_trim_10_24, by = "date") %>%
  left_join(nigeria_part_prod_10_24, by="date")%>%
  # Variables macroéconomiques
  left_join(taux_change_10_24, by = "date") %>%
  left_join(nigeria_inflation_10_24, by = "date") %>%
  left_join(nigeria_cpi_10_24, by = "date") %>%
  left_join(pib_nairas_trim_10_24, by = "date") %>%
  left_join(terms_of_trade_trim_10_24, by = "date") %>%
  left_join(debt_réel_12_24, by = "date")%>%
  mutate(ratio=(dette_milliards_nairas_réel/PIB_milliards_Naira)*100) %>%
  left_join(reserves_trimestriel,by="date")%>%
  #Killian index
  left_join(killian_index_10_24,by="date")
write.csv(base_10_24, file='/Users/youss/Documents/base.csv', row.names = FALSE)

#Graphique part anuuelle
base_annuelle <- base_10_24 %>%
  mutate(annee = substr(date, 1, 4)) %>%
  group_by(annee) %>%
  summarise(part_annuelle = sum(part_mondiale, na.rm = TRUE))

ggplot(base_annuelle, aes(x = annee, y = part_annuelle, group = 1)) +
  geom_line(color = color_primary, linewidth = 1) +
  labs(x = "Année", y = "Part (%)") +
  theme_minimal() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1))

# ============================================================
# ANALYSE EMPIRIQUE
# ============================================================

# ----------------------------------------------------------------------------
# Statistiques descriptives
# ----------------------------------------------------------------------------

base_10_24 <- as.data.frame(base_10_24)
str(base_10_24)
summary(base_10_24)
sd(killian_index_10_24$kilian_index, na.rm = TRUE)

# ----------------------------------------------------------------------------
#  PREPARATION DES DONNEES
# ----------------------------------------------------------------------------
base_10_24_2 <- base_10_24 %>%
  select(date, spread_10y, crudeOilPrice, prix_réel,
         kilian_index, taux_change, inflation, 
         termsoftrade, ratio, `reserves de changes`)



# Base 60 observations
data_60 <- base_10_24_2 %>%
  select(spread_10y, crudeOilPrice, prix_réel,kilian_index,
         taux_change, inflation, termsoftrade, `reserves de changes`) %>%
  na.omit()

# Base 49 observations
data_49 <- base_10_24_2 %>%
  select(spread_10y, crudeOilPrice, prix_réel,kilian_index,
         taux_change, inflation, termsoftrade, `reserves de changes`,ratio) %>%
  filter(!is.na(ratio)) %>%
  na.omit()

## ----------------------------------------------------------------------------
#  MATRICES DE CORRELATION
# ----------------------------------------------------------------------------

# --- 60 observations ---
mat_60 <- data_60 %>%
  cor(use = "complete.obs")

rownames(mat_60) <- colnames(mat_60) <- c(
  "Spread", "Px. nominal", "Px. réel","Kilian",
  "Taux change", "Inflation"," Termes à l'échange", "Réserves"
)

print(xtable(mat_60,
             caption = "Matrice de corrélation -- 60 observations (2010-Q1 -- 2024-Q4)",
             label   = "tab:corr_60",
             digits  = 2),
      booktabs         = TRUE,
      include.rownames = TRUE,
      size             = "small")

# --- 49 observations ---
mat_49 <- data_49 %>%
  cor(use = "complete.obs")

rownames(mat_49) <- colnames(mat_49) <- c(
  "Spread", "Px. nominal", "Px. réel","Kilian",
  "Taux change", "Inflation"," Termes à l'échange", "Réserves","Ratio"
)

print(xtable(mat_49,
             caption = "Matrice de corrélation -- 49 observations (2012-Q4 -- 2024-Q4)",
             label   = "tab:corr_49",
             digits  = 2),
      booktabs         = TRUE,
      include.rownames = TRUE,
      size             = "small")

# # ----------------------------------------------------------------------------
#  TESTS DE STATIONNARITE
# # ----------------------------------------------------------------------------

toutes_vars <- c("spread_10y", "crudeOilPrice", "prix_réel",
                 "kilian_index", "taux_change", "inflation",
                 "termsoftrade", "reserves de changes", "ratio")

#----------------------------------------------------------------------------
# TABLEAU 1 : ADF + KPSS + PP
#----------------------------------------------------------------------------
resultats_stat <- data.frame(
  Variable   = character(),
  ADF_stat   = numeric(), ADF_pval   = numeric(),
  KPSS_stat  = numeric(), KPSS_pval  = character(),
  PP_stat    = numeric(), PP_pval    = numeric(),
  Conclusion = character(),
  stringsAsFactors = FALSE
)

for (var in toutes_vars) {
  serie <- base_10_24_2[[var]]
  serie <- serie[!is.na(serie)]
  
  adf  <- adf.test(serie, k = 2)
  kpss <- kpss.test(serie, null = "Level")
  pp   <- pp.test(serie)
  
  concl <- ifelse(adf$p.value < 0.05 & kpss$p.value > 0.05, "I(0)",
                  ifelse(adf$p.value >= 0.05 & kpss$p.value <= 0.05, "I(1)",
                         "Ambigu"))
  
  resultats_stat <- rbind(resultats_stat, data.frame(
    Variable   = var,
    ADF_stat   = round(adf$statistic, 3),
    ADF_pval   = round(adf$p.value, 3),
    KPSS_stat  = round(kpss$statistic, 3),
    KPSS_pval  = as.character(round(kpss$p.value, 3)),
    PP_stat    = round(pp$statistic, 3),
    PP_pval    = round(pp$p.value, 3),
    Conclusion = concl
  ))
}

print(resultats_stat)

print(xtable(resultats_stat,
             caption = "Tests de stationnarité des variables — ADF, KPSS et PP",
             label   = "tab:stationnarite",
             digits  = 3),
      booktabs         = TRUE,
      include.rownames = FALSE)

#  ----------------------------------------------------------------------------
# TABLEAU 2 : ERS + SCHMIDT-PHILLIPS + ZIVOT-ANDREWS
#  ----------------------------------------------------------------------------

# Source : Zivot & Andrews (1992), Table 2, modèle "both", 5%
cv_za <- -5.08

resultats_comp <- data.frame(
  Variable     = character(),
  ERS_stat     = numeric(),
  ERS_cv5      = numeric(),
  ERS_concl    = character(),
  SP_tau_stat  = numeric(),
  SP_tau_cv5   = numeric(),
  SP_tau_concl = character(),
  SP_rho_stat  = numeric(),
  SP_rho_cv5   = numeric(),
  SP_rho_concl = character(),
  ZA_stat      = numeric(),
  ZA_break     = character(),
  ZA_concl     = character(),
  Conclusion   = character(),
  stringsAsFactors = FALSE
)

for (var in toutes_vars) {
  
  serie <- base_10_24_2[[var]]
  serie <- ts(serie[!is.na(serie)],
              start     = c(2010, 1),
              frequency = 4)
  
  # ── ERS / DF-GLS — CV extraite automatiquement ──
  ers      <- ur.ers(serie,
                     type    = "DF-GLS",
                     model   = "trend",
                     lag.max = 2)
  ers_stat  <- round(ers@teststat, 3)
  cv_ers    <- ers@cval[2]        # colonne 2 = seuil 5%
  ers_concl <- ifelse(ers_stat < cv_ers, "I(0)", "I(1)")
  
  # ── Schmidt-Phillips tau — CV extraite automatiquement ───
  sp_tau      <- ur.sp(serie,
                       type    = "tau",
                       pol.deg = 1,
                       signif  = 0.05)
  sp_tau_stat  <- round(sp_tau@teststat, 3)
  cv_sp_tau    <- sp_tau@cval     # CV au seuil signif = 0.05
  sp_tau_concl <- ifelse(sp_tau_stat < cv_sp_tau, "I(0)", "I(1)")
  
  # ── Schmidt-Phillips rho — CV extraite automatiquement ───
  sp_rho      <- ur.sp(serie,
                       type    = "rho",
                       pol.deg = 1,
                       signif  = 0.05)
  sp_rho_stat  <- round(sp_rho@teststat, 3)
  cv_sp_rho    <- sp_rho@cval     # CV au seuil signif = 0.05
  sp_rho_concl <- ifelse(sp_rho_stat < cv_sp_rho, "I(0)", "I(1)")
  
  # ── Zivot-Andrews — CV fixe -5.08 (modèle "both") ─
  za             <- ur.za(serie,
                          model = "both",
                          lag   = 2)
  za_stat        <- round(za@teststat, 3)
  za_break_index <- za@bpoint
  bp_year        <- 2010 + floor((za_break_index - 1) / 4)
  bp_qtr         <- ((za_break_index - 1) %% 4) + 1
  za_break       <- paste0(bp_year, "-Q", bp_qtr)
  za_concl       <- ifelse(za_stat < cv_za, "I(0)*", "I(1)")
  
  # ── Conclusion finale : majorité des 4 tests ───
  votes_i0 <- sum(
    ers_concl    == "I(0)",
    sp_tau_concl == "I(0)",
    sp_rho_concl == "I(0)",
    za_concl     == "I(0)*"
  )
  
  conclusion <- ifelse(votes_i0 >= 2, "I(0)", "I(1)")
  if (za_concl == "I(0)*" & conclusion == "I(1)") {
    conclusion <- "I(1)*"
  }
  
  resultats_comp <- rbind(resultats_comp, data.frame(
    Variable     = var,
    ERS_stat     = ers_stat,
    ERS_cv5      = round(cv_ers, 3),
    ERS_concl    = ers_concl,
    SP_tau_stat  = sp_tau_stat,
    SP_tau_cv5   = round(cv_sp_tau, 3),
    SP_tau_concl = sp_tau_concl,
    SP_rho_stat  = sp_rho_stat,
    SP_rho_cv5   = round(cv_sp_rho, 3),
    SP_rho_concl = sp_rho_concl,
    ZA_stat      = za_stat,
    ZA_break     = za_break,
    ZA_concl     = za_concl,
    Conclusion   = conclusion,
    stringsAsFactors = FALSE
  ))
}

print(resultats_comp)

print(xtable(resultats_comp,
             caption = "Tests de stationnarité complémentaires — 
                        ERS, Schmidt-Phillips et Zivot-Andrews",
             label   = "tab:stationnarite_comp",
             digits  = 3),
      booktabs         = TRUE,
      include.rownames = FALSE)


# #  ----------------------------------------------------------------------------
# CONSTRUCTION DES VARIABLES TRANSFORMÉES
# ----------------------------------------------------------------------------─

data_mco <- base_10_24_2 %>%
  mutate(
    # Différences premières — variables I(1)
    d_spread        = c(NA, diff(spread_10y)),
    d_prix_réel     = c(NA, diff(prix_réel)),
    d_kilian        = c(NA, diff(kilian_index)),
    d_log_tc        = c(NA, diff(log(taux_change))),
    d_inflation     = c(NA, diff(inflation)),
    log_reserves    = log(`reserves de changes`),
  )%>%
  select(d_spread,d_prix_réel,d_kilian,d_log_tc,d_inflation,log_reserves)%>%
  na.omit()
# Sous-échantillon 49 obs pour MCO 3
data_mco_49 <- base_10_24_2 %>%
  filter(!is.na(ratio)) %>%
  mutate(
    d_spread        = c(NA, diff(spread_10y)),
    d_prix_réel     = c(NA, diff(prix_réel)),
    d_kilian        = c(NA, diff(kilian_index)),
    d_log_tc        = c(NA, diff(log(taux_change))),
    d_inflation     = c(NA, diff(inflation)),
    log_reserves    = log(`reserves de changes`),
    log_ratio       = log(ratio)
  ) %>%
  select(d_spread,d_prix_réel,d_kilian,log_reserves,log_ratio)%>%
  na.omit()

data_mco_49_bis <- base_10_24_2 %>%
  filter(!is.na(ratio)) %>%
  mutate(
    d_spread        = c(NA, diff(spread_10y)),
    d_prix_réel     = c(NA, diff(prix_réel)),
    d_kilian        = c(NA, diff(kilian_index)),
    d_log_tc        = c(NA, diff(log(taux_change))),
    d_inflation     = c(NA, diff(inflation)),
    log_reserves    = log(`reserves de changes`),
    log_ratio       = log(ratio)
  ) %>%
  select(d_spread,d_prix_réel,d_kilian,d_log_tc,d_inflation,log_reserves,log_ratio)%>%
  na.omit()
#----------------------------------------------------------------------------
# ESTIMATION MCO
#----------------------------------------------------------------------------

# MCO 1 — Canal taux de change (59 obs)
mco1 <- lm(d_spread ~ d_prix_réel + d_kilian +
             d_log_tc + log_reserves,
           data = data_mco)
summary(mco1)
# MCO 2 — Canal inflation (59 obs)
mco2 <- lm(d_spread ~ d_prix_réel + d_kilian +
             d_inflation + log_reserves,
           data = data_mco)
summary(mco2)
# MCO 3 — Canal dette/PIB (48 obs)
mco3 <- lm(d_spread ~ d_prix_réel + d_kilian +
             log_ratio + log_reserves,
           data = data_mco_49)
summary(mco3)

# MCO 4 — Canal dette/PIB + Inflation+ Taux de Change (48 obs)

mco4 <- lm(d_spread ~ d_prix_réel + d_kilian +d_log_tc+ d_inflation
             log_ratio + log_reserves,
           data = data_mco_49_bis)
summary(mco4)
mco4 <- lm(d_spread ~ d_prix_réel + d_kilian + d_log_tc + d_inflation +
             log_ratio, data =data_mco_49_bis )
summary(mco4)
##----------------------------------------------------------------------------
# RÉSULTATS AVEC ERREURS HAC (Newey-West)
#----------------------------------------------------------------------------

cat("=== MCO 1 — Canal taux de change ===\n")
coeftest(mco1, vcov = NeweyWest(mco1, lag = 3))
cat("R²        :", round(summary(mco1)$r.squared, 3), "\n")
cat("R² ajusté :", round(summary(mco1)$adj.r.squared, 3), "\n")

cat("\n=== MCO 2 — Canal inflation ===\n")
coeftest(mco2, vcov = NeweyWest(mco2, lag = 3))
cat("R²        :", round(summary(mco2)$r.squared, 3), "\n")
cat("R² ajusté :", round(summary(mco2)$adj.r.squared, 3), "\n")
summary(mco2)
cat("\n=== MCO 3 — Canal dette/PIB ===\n")
coeftest(mco3, vcov = NeweyWest(mco3, lag = 3))
cat("R²        :", round(summary(mco3)$r.squared, 3), "\n")
cat("R² ajusté :", round(summary(mco3)$adj.r.squared, 3), "\n")

##----------------------------------------------------------------------------
# TESTS DIAGNOSTIQUES
##----------------------------------------------------------------------------

cat("\n=== Tests de Breusch-Godfrey (autocorrélation, ordre 4) ===\n")
cat("MCO 1 — p-value :", round(bgtest(mco1, order = 4)$p.value, 3), "\n")
cat("MCO 2 — p-value :", round(bgtest(mco2, order = 4)$p.value, 3), "\n")
cat("MCO 3 — p-value :", round(bgtest(mco3, order = 4)$p.value, 3), "\n")

cat("\n=== Tests de Breusch-Pagan (hétéroscédasticité) ===\n")
cat("MCO 1 — p-value :", round(bptest(mco1)$p.value, 3), "\n")
cat("MCO 2 — p-value :", round(bptest(mco2)$p.value, 3), "\n")
cat("MCO 3 — p-value :", round(bptest(mco3)$p.value, 3), "\n")

cat("\n=== Tests de Jarque-Bera (normalité des résidus) ===\n")
cat("MCO 1 — p-value :", round(jarque.bera.test(residuals(mco1))$p.value, 3), "\n")
cat("MCO 2 — p-value :", round(jarque.bera.test(residuals(mco2))$p.value, 3), "\n")
cat("MCO 3 — p-value :", round(jarque.bera.test(residuals(mco3))$p.value, 3), "\n")

## ----------------------------------------------------------------------------
# TABLEAU RÉCAPITULATIF LATEX
##----------------------------------------------------------------------------
stargazer(mco1, mco2, mco3,
          se       = list(sqrt(diag(NeweyWest(mco1, lag = 3))),
                          sqrt(diag(NeweyWest(mco2, lag = 3))),
                          sqrt(diag(NeweyWest(mco3, lag = 3)))),
          title    = "Résultats des estimations MCO",
          label    = "tab:resultats_mco",
          dep.var.labels   = "$\\Delta$Spread souverain (pp)",
          covariate.labels = c("$\\Delta$Prix réel",
                               "$\\Delta$Kilian",
                               "$\\Delta\\log$(Taux de change)",
                               "$\\Delta$Inflation",
                               "$\\log$(Réserves)",
                               "$\\log$(Ratio dette/PIB)",
                               "Constante"),
          column.labels    = c("MCO 1 — Taux de change",
                               "MCO 2 — Inflation",
                               "MCO 3 — Dette/PIB"),
          omit.stat        = c("f", "ser"),
          notes            = "Erreurs standard de Newey-West ($\\ell = 3$) entre parenthèses.",
          notes.append     = FALSE,
          type             = "latex")
# ============================================================================
# ESTIMATION VAR
# ============================================================================

# ── 1. Construction des bases VAR (ordre Cholesky : kilian → prix → spread → domestique) ──

base_var <- base_10_24 %>%
  dplyr::select(date, spread_10y, prix_réel_USA, prix_réel,
                taux_change, inflation, termsoftrade, ratio,
                `reserves de changes`, kilian_index)

base_var1 <- base_var %>%
  dplyr::mutate(
    log_prix_usa     = log(prix_réel_USA),
    log_prix_nigeria = log(prix_réel),
    log_taux_change  = log(taux_change)
  ) %>%
  dplyr::select(date, kilian_index, log_prix_usa, log_prix_nigeria,
                spread_10y, log_taux_change)

base_var2 <- base_var %>%
  dplyr::mutate(
    log_prix_usa     = log(prix_réel_USA),
    log_prix_nigeria = log(prix_réel)
  ) %>%
  dplyr::select(date, kilian_index, log_prix_usa, log_prix_nigeria,
                spread_10y, inflation)

base_var3 <- base_var %>%
  dplyr::mutate(
    log_prix_usa     = log(prix_réel_USA),
    log_prix_nigeria = log(prix_réel)
  ) %>%
  dplyr::select(date, kilian_index, log_prix_usa, log_prix_nigeria,
                spread_10y, termsoftrade)

base_var4 <- base_var %>%
  dplyr::mutate(
    log_prix_usa     = log(prix_réel_USA),
    log_prix_nigeria = log(prix_réel)
  ) %>%
  dplyr::select(date, kilian_index, log_prix_usa, log_prix_nigeria,
                spread_10y, ratio) %>%
  na.omit()

base_var5 <- base_var %>%
  dplyr::mutate(
    log_prix_usa     = log(prix_réel_USA),
    log_prix_nigeria = log(prix_réel)
  ) %>%
  dplyr::select(date, kilian_index, log_prix_usa, log_prix_nigeria,
                spread_10y,`reserves de changes` )

# ── 2. Fonction générique d'estimation ──────────────────────────────────────

estimer_var <- function(base, col_prix_usa, col_prix_nigeria, label) {
  
  # Colonnes fixes à exclure pour isoler la variable domestique
  cols_fixes <- c("date", "kilian_index", "log_prix_usa", "log_prix_nigeria", "spread_10y")
  
  col_domestique <- setdiff(colnames(base), cols_fixes)
  
  # Version A : CPI USA (spécification de référence)
  vars_usa <- base %>%
    dplyr::select(kilian_index,
                  dplyr::all_of(col_prix_usa),
                  spread_10y,
                  dplyr::all_of(col_domestique))
  
  # Version B : CPI Nigeria (spécification de robustesse)
  vars_nga <- base %>%
    dplyr::select(kilian_index,
                  dplyr::all_of(col_prix_nigeria),
                  spread_10y,
                  dplyr::all_of(col_domestique))
  critere_nom <- if (nrow(base) < 55) "SC(n)" else "AIC(n)"
  
  lag_usa <- VARselect(vars_usa, lag.max = 4, type = "const")$selection[[critere_nom]]
  lag_nga <- VARselect(vars_nga, lag.max = 4, type = "const")$selection[[critere_nom]]
  cat(label, "— critère :", critere_nom, "\n")
  cat("  Retards — Version USA :", lag_usa, "| Version Nigeria :", lag_nga, "\n")
  
  cat(label, "— critère :", critere_nom, "\n")
  cat("  Retards — Version USA :", lag_usa,
      "| Version Nigeria :", lag_nga, "\n")
  
  var_usa <- VAR(vars_usa, p = lag_usa, type = "const")
  var_nga <- VAR(vars_nga, p = lag_nga, type = "const")
  
  list(usa     = var_usa,
       nga     = var_nga,
       lag_usa = lag_usa,
       lag_nga = lag_nga)
}

# ── 3. Estimation des 5 VAR ─────────────────────────────────────────────────

var1 <- estimer_var(base_var1, "log_prix_usa", "log_prix_nigeria", "VAR1 – Taux de change")
var2 <- estimer_var(base_var2, "log_prix_usa", "log_prix_nigeria", "VAR2 – Inflation")
var3 <- estimer_var(base_var3, "log_prix_usa", "log_prix_nigeria", "VAR3 – Termes de l'échange")
var4 <- estimer_var(base_var4, "log_prix_usa", "log_prix_nigeria", "VAR4 – Dette publique")
var5 <- estimer_var(base_var5, "log_prix_usa", "log_prix_nigeria", "VAR5 – Reserves de change")

# ============================================================================
# DIAGNOSTICS VAR
# ============================================================================

diagnostics_var <- function(var_obj, label) {
  
  # ── 1. Stabilité (racines) ───────────────────────────────
  racines <- roots(var_obj)
  stable  <- all(racines < 1)
  cat("\n▶ Stabilité — modulus des racines :\n")
  print(round(racines, 4))
  cat("  → Modèle", ifelse(stable, "STABLE ✓", "INSTABLE ✗"), "\n")
  
  # ── 2. Autocorrélation des résidus ───────────────────────
  # Portmanteau (asymptotique)
  pt <- serial.test(var_obj, lags.pt = 16, type = "PT.asymptotic")
  # LM test
  lm_test <- serial.test(var_obj, lags.bg = 4, type = "BG")
  
  cat(" Autocorrélation des résidus :")
  cat("  Portmanteau (lag 16) — p-value :", 
      round(pt$serial$p.value, 3), 
      ifelse(pt$serial$p.value > 0.05, " pas d'autocorrélation", " autocorrélation détectée"), "\n")
  cat("  LM test (lag 4)      — p-value :", 
      round(lm_test$serial$p.value, 3),
      ifelse(lm_test$serial$p.value > 0.05, " pas d'autocorrélation", " autocorrélation détectée"), "\n")
  
  # ── 3. Normalité des résidus ─────────────────────────────
  norm <- normality.test(var_obj, multivariate.only = TRUE)
  jb_pval <- norm$jb.mul$JB$p.value
  
  cat("\n▶ Normalité des résidus (Jarque-Bera multivarié) :\n")
  cat("  p-value :", round(jb_pval, 3),
      ifelse(jb_pval > 0.05, "✓ normalité non rejetée", "✗ normalité rejetée"), "\n")
  
  # ── Résumé ───────────────────────────────────────────────
  cat("  Stabilité          :", ifelse(stable, "OK", "PROBLÈME"), "\n")
  cat("  Autocorrélation    :", ifelse(pt$serial$p.value > 0.05, "OK", "PROBLÈME"), "\n")
  cat("  Normalité          :", ifelse(jb_pval > 0.05, "OK", "À noter (IRF robuste via bootstrap)"), "\n")
}

# ── Application aux 8 spécifications ────────────────────────────────────────

diagnostics_var(var1$usa, "VAR1 – Taux de change    | CPI USA")
diagnostics_var(var1$nga, "VAR1 – Taux de change    | CPI Nigeria")

diagnostics_var(var2$usa, "VAR2 – Inflation         | CPI USA")
diagnostics_var(var2$nga, "VAR2 – Inflation         | CPI Nigeria")

diagnostics_var(var3$usa, "VAR3 – Termes d'échange  | CPI USA")
diagnostics_var(var3$nga, "VAR3 – Termes d'échange  | CPI Nigeria")

diagnostics_var(var4$usa, "VAR4 – Dette publique    | CPI USA")
diagnostics_var(var4$nga, "VAR4 – Dette publique    | CPI Nigeria")

diagnostics_var(var5$usa, "VAR5 – Reserves de change  | CPI USA")
diagnostics_var(var5$nga, "VAR5 – Reserves de change   | CPI Nigeria")

# Affiche : AIC(n)  HQ(n)  SC(n) FPE(n)
# ── 4. IRF : réponse du spread à un choc sur le prix du pétrole ─────────────

n_ahead  <- 12    # horizon 12 trimestres (3 ans)
n_boot   <- 10000  # réplications bootstrap
ci_level <- 0.90 # intervalle de confiance à 90%

tracer_irf <- function(var_obj, impulse_var, label_version, label_var) {
  
  # Extraire p directement depuis l'objet VAR — évite la dépendance à l'environnement
  p <- var_obj$p
  y <- var_obj$y
  type <- var_obj$type
  
  # Réestimer proprement avec p fixé (contourne le bug de scoping du bootstrap)
  var_clean <- VAR(y, p = p, type = type)
  
  irf_res <- irf(
    var_clean,
    impulse  = impulse_var,
    response = "spread_10y",
    n.ahead  = n_ahead,
    boot     = TRUE,
    runs     = n_boot,
    ci       = ci_level,
    ortho    = TRUE
  )
  
  plot(irf_res,
       main = paste0(label_var, " – ", label_version,
                     "\nRéponse du spread à un choc sur ", impulse_var))
}
tracer_irf(var1$usa, "log_prix_usa",     "CPI USA",     "VAR1 – Taux de change")
tracer_irf(var1$nga, "log_prix_nigeria", "CPI Nigeria", "VAR1 – Taux de change")

tracer_irf(var2$usa, "log_prix_usa",     "CPI USA",     "VAR2 – Inflation")
tracer_irf(var2$nga, "log_prix_nigeria", "CPI Nigeria", "VAR2 – Inflation")

tracer_irf(var3$usa, "log_prix_usa",     "CPI USA",     "VAR3 – Termes de l'échange")
tracer_irf(var3$nga, "log_prix_nigeria", "CPI Nigeria", "VAR3 – Termes de l'échange")

tracer_irf(var4$usa, "log_prix_usa",     "CPI USA",     "VAR4 – Dette publique")
tracer_irf(var4$nga, "log_prix_nigeria", "CPI Nigeria", "VAR4 – Dette publique")

tracer_irf(var5$usa, "log_prix_usa",     "CPI USA",     "VAR5 – Reserves de change")
tracer_irf(var5$nga, "log_prix_nigeria", "CPI Nigeria", "VAR5- Reserves de change ")

# Nouvel ordre : [kilian, log_prix, ratio, spread]

base_var4_ratio <- base_var %>%
  dplyr::mutate(
    log_prix_usa     = log(prix_réel_USA),
    log_prix_nigeria = log(prix_réel)
  ) %>%
  dplyr::select(date, kilian_index, 
                log_prix_usa, log_prix_nigeria,
                ratio,        # ← ratio avant spread
                spread_10y) %>%
  na.omit()

# Estimation
vars_usa_ratio <- base_var4_ratio %>%
  dplyr::select(kilian_index, log_prix_usa, ratio, spread_10y)

vars_nga_ratio <- base_var4_ratio %>%
  dplyr::select(kilian_index, log_prix_nigeria, ratio, spread_10y)

lag_sel <- VARselect(vars_usa_ratio, lag.max = 4, type = "const")$selection
p <- if (nrow(base_var4_ratio) < 55) lag_sel[["SC(n)"]] else lag_sel[["AIC(n)"]]

var4_ratio_usa <- VAR(vars_usa_ratio, p = p, type = "const")
var4_ratio_nga <- VAR(vars_nga_ratio, p = p, type = "const")

# IRF
tracer_irf_ratio <- function(var_obj, label_version) {
  
  p    <- var_obj$p
  y    <- var_obj$y
  type <- var_obj$type
  
  var_clean <- VAR(y, p = p, type = type)
  
  irf_res <- irf(
    var_clean,
    impulse  = "ratio",
    response = "spread_10y",
    n.ahead  = 12,
    boot     = TRUE,
    runs     = 10000,
    ci       = 0.90,
    ortho    = TRUE
  )
  
  plot(irf_res,
       main = paste0("VAR4 reordonné – Dette/PIB | ", label_version,
                     "\nRéponse du spread à un choc sur ratio dette/PIB"))
}

tracer_irf_ratio(var4_ratio_usa, "CPI USA")
tracer_irf_ratio(var4_ratio_nga, "CPI Nigeria")

diagnostics_var2 <- function(var_obj, label) {
  # ── 1. Stabilité (racines) ───────────────────────────────
  racines <- roots(var_obj)
  stable  <- all(racines < 1)
  cat("\n▶ Stabilité — modulus des racines :\n")
  print(round(racines, 4))
  cat("  → Modèle", ifelse(stable, "STABLE ✓", "INSTABLE ✗"), "\n")
  
  # ── 2. Autocorrélation des résidus ───────────────────────
  pt      <- serial.test(var_obj, lags.pt = 16, type = "PT.asymptotic")
  lm_test <- serial.test(var_obj, lags.bg = 4,  type = "BG")
  
  cat("\n▶ Autocorrélation des résidus :\n")
  cat("  Portmanteau (lag 16) — p-value :",
      round(pt$serial$p.value, 3),
      ifelse(pt$serial$p.value > 0.05, " pas d'autocorrélation", " autocorrélation détectée"), "\n")
  cat("  LM test (lag 4)      — p-value :",
      round(lm_test$serial$p.value, 3),
      ifelse(lm_test$serial$p.value > 0.05, " pas d'autocorrélation", " autocorrélation détectée"), "\n")
  
  # ── 3. Normalité des résidus ─────────────────────────────
  norm    <- normality.test(var_obj, multivariate.only = TRUE)
  jb_pval <- norm$jb.mul$JB$p.value
  cat("\n▶ Normalité des résidus (Jarque-Bera multivarié) :\n")
  cat("  p-value :", round(jb_pval, 3),
      ifelse(jb_pval > 0.05, "✓ normalité non rejetée", "✗ normalité rejetée"), "\n")
  
  # ── 4. Hétéroscédasticité (ARCH multivarié) ──────────────
  arch_test <- arch.test(var_obj, lags.multi = 5, multivariate.only = TRUE)
  arch_pval <- arch_test$arch.mul$p.value
  
  cat("\n▶ Hétéroscédasticité — ARCH multivarié (lag 5) :\n")
  cat("  p-value :", round(arch_pval, 3),
      ifelse(arch_pval > 0.05, "✓ pas d'effet ARCH", "✗ effet ARCH détecté"), "\n")
  
  # ── 5. Résumé ────────────────────────────────────────────
  cat("  Stabilité          :", ifelse(stable,                        "OK ✓",  "PROBLÈME ✗"), "\n")
  cat("  Autocorrélation    :", ifelse(pt$serial$p.value    > 0.05,   "OK ✓",  "PROBLÈME ✗"), "\n")
  cat("  Normalité          :", ifelse(jb_pval              > 0.05,   "OK ✓",  "À noter (IRF bootstrap)"), "\n")
  cat("  Hétéroscédasticité :", ifelse(arch_pval            > 0.05,   "OK ✓",  "À noter (bootstrap)"), "\n")
}

# Application aux deux modèles ratio
diagnostics_var2(var4_ratio_usa, "VAR4 Ratio dette/PIB — CPI USA")
diagnostics_var2(var4_ratio_nga, "VAR4 Ratio dette/PIB — CPI Nigeria")

