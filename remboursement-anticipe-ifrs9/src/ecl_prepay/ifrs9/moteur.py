"""Moteur ECL IFRS 9 avec remboursement anticipé (Phase 6, 29/11/2026).

Pour chaque prêt actif à la date d'arrêté, chaque trajectoire macro s (taux 30 et 15 ans, prix FHFA, chômage) et
chaque mois futur k = 1..durée restante :

    h_RA,s(k)  hasard de RA, modèle livré (verrouillage), incitation = taux du contrat − PMMS de même durée en k − 2
    h_D,s(k)   hasard de défaut, modèle livré (V8, mois de report exclus), × ajustement d'expert au chômage
    S_s(k)     survie = Π_{u≤k} (1 − h_RA,s(u) − h_D,s(u))
    EAD(k)     solde au dernier paiement avant le défaut (k − m mensualités payées après l'arrêté, m = mensualités
               impayées au franchissement des 90 jours) + intérêts courus impayés (m mois au taux du contrat) ;
               encours OBSERVÉ à l'arrêté (remboursements partiels inclus), ré-amorti sur la durée restante
    LGD_s(k)   LGD structurelle V7 sur la LTV de marché (EAD / valeur du bien indexée FHFA), nette de l'assurance
    DF(k)      (1 + TIE)^(−k/12), TIE = taux du contrat, identique dans tous les scénarios

    ECL_s = Σ_k S_s(k−1) · h_D,s(k) · LGD_s(k) · EAD(k) · DF(k)     (12 mois : k ≤ 12 ; à vie : toute la durée)

Les hasards utilisent les mêmes définitions qu'à l'estimation (panel prêt × mois) : âge, LTV courante sur le solde
théorique et l'indice décalé, burnout, saison, chômage décalé. Paramètres : config/ifrs9.yaml.

Modification 29/11/2026 : ajout de sensibilite_staging() (annexe : seuils relatifs et absolus de dégradation).
Modification 29/11/2026 (Phase 8) : projeter() accepte lgd_params (sensibilités de la LGD) et h_ra_constant
(point de comparaison « RA constant ») ; sans ces arguments, le calcul est inchangé.
Modification 04/12/2026 (date du défaut) :
  - EAD(k) = solde au DERNIER PAIEMENT : le défaut est daté au franchissement des 90 jours, le solde est figé
    `echeances_impayees` mensualités plus tôt (3 par défaut, mesuré dans la base par pipeline/04c_date_defaut.py),
    plus les intérêts contractuels courus et impayés sur ces mensualités (`interets_courus`) ; config/ifrs9.yaml,
    section ead. Avec echeances_impayees = 1 et interets_courus = false, on retrouve l'ancienne EAD (solde en début
    de mois k) ;
  - la LTV amortie de la règle de fin d'assurance (78 %) reste calculée sur l'échéancier contractuel ;
  - projeter() accepte ead_params (sensibilité à la convention d'EAD).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.special import expit

from ..config import charger_config
from ..data.loans import yyyymm_to_index
from ..data.panel import BURNOUT_SEUIL, HPI_LAG, INCENTIVE_LAG, UNEMPLOYMENT_LAG, balance_fraction
from ..market.incitation import poids_30_ans
from ..models.defaut import design_def_pour
from ..models.ra import design_ra_pour
from .ajustements import facteur_chomage
from .lgd import lgd_nette_mi, lgd_structurelle

_EAD = charger_config("ifrs9").get("ead", {})
EAD_ECHEANCES_IMPAYEES = int(_EAD.get("echeances_impayees", 1))   # 1 = ancienne convention (solde en début de mois k)
EAD_INTERETS_COURUS = bool(_EAD.get("interets_courus", False))

ORIG_LAG = charger_config("donnees")["decalages"]["octroi"]
STATIQUES = ["orig_rate", "orig_term", "orig_upb", "fico", "ltv", "dti", "dti_missing", "purpose", "occupancy",
             "channel", "n_borrowers", "first_time_buyer", "mi_pct", "spread_orig", "mkt_rate_orig"]


def _idx(p: pd.Period) -> int:
    return p.year * 12 + p.month


@dataclass
class Marche:
    """Séries mensuelles indexées par le mois absolu (année × 12 + mois) : historique puis trajectoire(s).

    Chaque série est un tableau (n_trajectoires, n_mois) ; `base` est le mois absolu de la colonne 0."""
    base: int
    pmms30: np.ndarray
    pmms15: np.ndarray
    hpi: np.ndarray
    chomage: np.ndarray

    def valeur(self, nom: str, mois_abs: np.ndarray, traj: np.ndarray | int = 0) -> np.ndarray:
        s = getattr(self, nom)
        j = np.clip(np.asarray(mois_abs) - self.base, 0, s.shape[1] - 1)    # au-delà de l'horizon : dernière valeur
        return s[traj, j]

    @property
    def n_traj(self) -> int:
        return self.pmms30.shape[0]


def marche_scenarios(hist: pd.DataFrame, arrete: pd.Period, futurs: dict) -> Marche:
    """Historique (colonnes mort30, mort15, prix_immo = FHFA, chomage) jusqu'à l'arrêté, puis trajectoires futures.

    `futurs` : {"pmms30", "pmms15", "hpi", "chomage"} → tableaux (n_traj, H), mois 1..H après l'arrêté."""
    h = hist.loc[:arrete]
    debut = h.index[0]
    n_traj = np.asarray(futurs["pmms30"]).reshape(-1, np.shape(futurs["pmms30"])[-1]).shape[0]
    series = {}
    for nom, col in [("pmms30", "mort30"), ("pmms15", "mort15"), ("hpi", "prix_immo"), ("chomage", "chomage")]:
        passe = h[col].interpolate(limit_area="inside").ffill().to_numpy(float)
        fut = np.asarray(futurs[nom], dtype=float).reshape(n_traj, -1)
        series[nom] = np.concatenate([np.broadcast_to(passe, (n_traj, len(passe))), fut], axis=1)
    return Marche(base=_idx(debut), **series)


def etat_arrete(prets: pd.DataFrame, marche: Marche, arrete: pd.Period) -> pd.DataFrame:
    """Prêts actifs à l'arrêté : âge, durée restante, encours observé, valeur du bien, burnout passé, stage d'office."""
    a = prets.loc[prets["event"].eq(0) & prets["upb_final"].gt(0) & prets["ltv"].notna()
                  & prets["mkt_rate_orig"].notna()].copy()
    t0 = _idx(arrete)
    first = yyyymm_to_index(a["first_pay"]).to_numpy()
    a["age0"] = t0 - first + 1                                    # âge au mois d'arrêté (1 = mois du 1er paiement)
    a["restant"] = a["rem_months_final"].fillna(a["orig_term"] - a["age0"]).clip(lower=1).astype(int)
    a["w30"] = poids_30_ans(a["orig_term"].to_numpy())
    hpi_orig = marche.valeur("hpi", first - ORIG_LAG)
    hpi_0 = marche.valeur("hpi", np.full(len(a), t0 - HPI_LAG))
    a["valeur_bien0"] = a["orig_upb"] / (a["ltv"] / 100) * hpi_0 / hpi_orig
    a["hpi_orig"] = hpi_orig
    # burnout à l'arrêté : mois passés (1er paiement → arrêté inclus) avec une incitation > seuil
    couples = np.c_[a["orig_rate"].to_numpy(float), a["w30"].to_numpy(float)]
    uniq, rang = np.unique(couples, axis=0, return_inverse=True)
    rang = rang.ravel()
    mois = np.arange(first.min(), t0 + 1)
    ref = (marche.valeur("pmms15", mois - INCENTIVE_LAG)[:, None]
           + uniq[None, :, 1] * (marche.valeur("pmms30", mois - INCENTIVE_LAG) - marche.valeur("pmms15", mois - INCENTIVE_LAG))[:, None])
    itm = (uniq[None, :, 0] - ref > BURNOUT_SEUIL).astype(np.int32)
    cs = np.vstack([np.zeros((1, len(uniq)), np.int32), np.cumsum(itm, axis=0)])
    a["burnout0"] = cs[t0 - mois[0] + 1, rang] - cs[first - mois[0], rang]
    a["retard"] = pd.to_numeric(a["dlq_final"], errors="coerce").fillna(0).astype(int)
    return a.reset_index(drop=True)


def _lignes(e: pd.DataFrame, t0: int, horizon_max: int) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Lignes prêt × mois futur (k = 1..min(restant, horizon_max)) avec les variables statiques."""
    h = np.minimum(e["restant"].to_numpy(), horizon_max)
    rows = np.repeat(np.arange(len(e)), h)
    debut = np.cumsum(h) - h
    k = np.arange(len(rows)) - np.repeat(debut, h) + 1
    p = pd.DataFrame({c: e[c].to_numpy()[rows] for c in STATIQUES})
    p["age"] = e["age0"].to_numpy()[rows] + k
    p["cal"] = t0 + k
    p["mois_annee"] = (p["cal"].to_numpy() - 1) % 12 + 1
    return p, rows, k


def _actualiser_variables(p: pd.DataFrame, e: pd.DataFrame, rows: np.ndarray, k: np.ndarray, marche: Marche, traj: int,
                          h: np.ndarray) -> None:
    """Variables qui dépendent de la trajectoire : incitation, burnout, LTV courante (définition d'estimation), chômage."""
    cal = p["cal"].to_numpy()
    w = e["w30"].to_numpy()[rows]
    p15 = marche.valeur("pmms15", cal - INCENTIVE_LAG, traj)
    p30 = marche.valeur("pmms30", cal - INCENTIVE_LAG, traj)
    p["incitation"] = p["orig_rate"].to_numpy() - (p15 + w * (p30 - p15))
    itm = (p["incitation"].to_numpy() > BURNOUT_SEUIL).astype(np.int32)
    cs = np.cumsum(itm)
    debut = np.cumsum(h) - h
    avant = cs - itm - np.repeat(cs[debut] - itm[debut], h)       # mois futurs déjà passés avec incitation > seuil
    p["burnout"] = e["burnout0"].to_numpy()[rows] + avant
    bal = balance_fraction(p["orig_rate"].to_numpy() / 1200, p["orig_term"].to_numpy(), p["age"].to_numpy() - 1)
    p["ltv_courante"] = p["ltv"].to_numpy() * bal * e["hpi_orig"].to_numpy()[rows] / marche.valeur("hpi", cal - HPI_LAG, traj)
    p["chomage"] = marche.valeur("chomage", cal - UNEMPLOYMENT_LAG, traj)


def _hasard(coefs: pd.Series, X: pd.DataFrame) -> np.ndarray:
    b = coefs.drop("const")
    return expit(coefs["const"] + X[b.index].to_numpy() @ b.to_numpy())


def projeter(etat: pd.DataFrame, marche: Marche, coefs_ra: pd.Series, coefs_def: pd.Series, arrete: pd.Period,
             trajectoires=None, horizon_max: int = 480, ajustement: bool = True, taille_lot: int = 4000,
             multiplicateur: float | None = None, lgd_params: dict | None = None,
             h_ra_constant: float | None = None, ead_params: dict | None = None) -> pd.DataFrame:
    """ECL par prêt et par trajectoire. Colonnes : loan_id, traj, ecl12, ecl_vie, ecl12_modele, ecl_vie_modele
    (sans ajustement chômage), ecl_vie_brute (sans assurance), ecl_vie_sans_ra, pd12_sans_ra, pp12, vie_attendue.

    lgd_params    : paramètres de lgd_structurelle à remplacer (frais, decote, delai_mois, plancher) ; sensibilités.
    h_ra_constant : hasard mensuel de RA identique pour tous les prêts et tous les mois (point de comparaison naïf,
                    « CPR constant ») à la place du modèle de RA.
    ead_params    : convention d'EAD à remplacer (echeances_impayees, interets_courus) ; sensibilités."""
    ep = {"echeances_impayees": EAD_ECHEANCES_IMPAYEES, "interets_courus": EAD_INTERETS_COURUS, **(ead_params or {})}
    m_imp = int(ep["echeances_impayees"])
    t0 = _idx(arrete)
    trajectoires = range(marche.n_traj) if trajectoires is None else trajectoires
    sorties = []
    for d in range(0, len(etat), taille_lot):
        e = etat.iloc[d:d + taille_lot].reset_index(drop=True)
        p, rows, k = _lignes(e, t0, horizon_max)
        h = np.minimum(e["restant"].to_numpy(), horizon_max)
        n = e["restant"].to_numpy()[rows]
        r = e["orig_rate"].to_numpy()[rows] / 1200
        upb0 = e["upb_final"].to_numpy()[rows]

        def solde(j):    # solde après j mensualités payées depuis l'arrêté
            return upb0 * np.where(r > 0, ((1 + r) ** n - (1 + r) ** j) / ((1 + r) ** n - 1), 1 - j / n)

        solde_debut = solde(k - 1)                                   # solde contractuel en début de mois k
        ead = solde(np.maximum(k - m_imp, 0))                        # solde figé au dernier paiement
        if ep["interets_courus"]:
            ead = ead * (1 + m_imp * r)                              # intérêts des mensualités impayées
        df = (1 + e["orig_rate"].to_numpy()[rows] / 100) ** (-k / 12)
        ltv_amortie = e["ltv"].to_numpy()[rows] * solde_debut / e["orig_upb"].to_numpy()[rows]
        g = np.repeat(np.arange(len(e)), h)
        debut_g = np.cumsum(h) - h
        for s in trajectoires:
            _actualiser_variables(p, e, rows, k, marche, s, h)
            h_ra = (np.full(len(p), h_ra_constant) if h_ra_constant is not None
                    else _hasard(coefs_ra, design_ra_pour(coefs_ra, p)))
            h_d0 = _hasard(coefs_def, design_def_pour(coefs_def, p))
            fac = facteur_chomage(p["chomage"].to_numpy(), multiplicateur) if ajustement else 1.0
            h_d = np.clip(h_d0 * fac, 0, 1)
            valeur = e["valeur_bien0"].to_numpy()[rows] * marche.valeur("hpi", p["cal"].to_numpy() - HPI_LAG, s) / \
                marche.valeur("hpi", np.full(len(rows), t0 - HPI_LAG), s)
            lgd_b = lgd_structurelle(100 * ead / valeur, p["orig_rate"].to_numpy(), **(lgd_params or {}))
            lgd = lgd_nette_mi(lgd_b, e["mi_pct"].to_numpy()[rows], ltv_amortie)
            perte = ead * df

            def survie_avant(hr, hd):
                lg = np.log(np.clip(1.0 - hr - hd, 1e-12, None))
                cs = np.cumsum(lg)
                return np.exp(cs - lg - np.repeat(cs[debut_g] - lg[debut_g], h))   # S(k−1), remis à 1 par prêt

            S_av = survie_avant(h_ra, h_d)
            S_av0 = survie_avant(h_ra, h_d0)
            S_sr = survie_avant(np.zeros_like(h_ra), h_d)
            pm, pm0, pm_sr = S_av * h_d, S_av0 * h_d0, S_sr * h_d
            d12 = k <= 12
            agg = lambda x: np.bincount(g, weights=x, minlength=len(e))
            pd12_sr = 1 - np.exp(agg(np.log(np.clip(1 - h_d, 1e-12, 1)) * d12))
            sorties.append(pd.DataFrame({
                "loan_id": e["loan_id"].to_numpy(), "traj": s,
                "ecl12": agg(pm * lgd * perte * d12), "ecl_vie": agg(pm * lgd * perte),
                "ecl12_modele": agg(pm0 * lgd * perte * d12), "ecl_vie_modele": agg(pm0 * lgd * perte),
                "ecl_vie_brute": agg(pm * lgd_b * perte), "ecl_vie_sans_ra": agg(pm_sr * lgd * perte),
                "pd12_sans_ra": pd12_sr, "pp12": agg(S_av * h_ra * d12), "pd_vie": agg(pm),
                "vie_attendue": agg(S_av * (1 - h_ra - h_d))}))
    return pd.concat(sorties, ignore_index=True)


def pd12_octroi(etat: pd.DataFrame, marche: Marche, coefs_def: pd.Series, ajustement: bool = True,
                multiplicateur: float | None = None) -> np.ndarray:
    """PD sans RA sur les 12 prochains mois (mêmes âges que la PD actuelle), telle qu'on l'attendait à l'octroi :
    LTV d'octroi amortie avec les prix figés à l'octroi, chômage connu à l'octroi. Référence du critère de
    dégradation significative : l'écart ne reflète que l'évolution du risque de crédit (prix, chômage), pas l'âge."""
    first = yyyymm_to_index(etat["first_pay"]).to_numpy()
    rows = np.repeat(np.arange(len(etat)), 12)
    k = np.tile(np.arange(1, 13), len(etat))
    p = pd.DataFrame({c: etat[c].to_numpy()[rows] for c in STATIQUES})
    p["age"] = etat["age0"].to_numpy()[rows] + k
    bal = balance_fraction(p["orig_rate"].to_numpy() / 1200, p["orig_term"].to_numpy(), p["age"].to_numpy() - 1)
    p["ltv_courante"] = p["ltv"].to_numpy() * bal
    u0 = marche.valeur("chomage", first - UNEMPLOYMENT_LAG)[rows]
    p["chomage"] = u0
    p["mois"] = pd.Period("2015-01", "M")                          # hors fenêtre de report
    h = _hasard(coefs_def, design_def_pour(coefs_def, p))
    if ajustement:
        h = np.clip(h * facteur_chomage(u0, multiplicateur), 0, 1)
    return 1 - np.exp(np.bincount(rows, weights=np.log(np.clip(1 - h, 1e-12, 1)), minlength=len(etat)))


def staging(pd12_ponderee: np.ndarray, pd12_ref: np.ndarray, retard: np.ndarray, seuil_relatif: float,
            retard_stage2: int = 1) -> np.ndarray:
    """Stage 1 ou 2 : dégradation significative (PD 12 mois pondérée > seuil × PD à l'octroi) ou retard ≥ 30 jours."""
    return np.where((pd12_ponderee > seuil_relatif * pd12_ref) | (retard >= retard_stage2), 2, 1)


def sensibilite_staging(p: pd.DataFrame, relatifs: list[float], absolus_pt: list[float], retard_stage2: int = 1,
                        seuil_retenu: float | None = None) -> pd.DataFrame:
    """Annexe : part en stage 2 et ECL retenue selon la règle de dégradation (le filet « retard » est toujours appliqué).

    p : une ligne par prêt avec pd12_sans_ra (pondérée), pd12_octroi, retard, upb_final, ecl12, ecl_vie (pondérées).
    Règles testées : relative (PD > s × PD octroi) et absolue (PD − PD octroi > a points de %).
    """
    pd_, ref = p["pd12_sans_ra"].to_numpy(), p["pd12_octroi"].to_numpy()
    filet = p["retard"].to_numpy() >= retard_stage2
    enc = p["upb_final"].to_numpy()
    regles = [(f"relative × {s:g}", "relative", s, pd_ > s * ref) for s in relatifs]
    regles += [(f"absolue + {a:g} pt", "absolue", a, pd_ - ref > a / 100) for a in absolus_pt]
    lignes = []
    for nom, type_, val, crit in regles:
        s2 = crit | filet
        ecl = np.where(s2, p["ecl_vie"].to_numpy(), p["ecl12"].to_numpy()).sum()
        lignes.append({"regle": nom, "type": type_, "seuil": val, "retenue": type_ == "relative" and val == seuil_retenu,
                       "part_prets_s2": s2.mean(), "part_encours_s2": enc[s2].sum() / enc.sum(),
                       "prets_sicr_pd": int((crit & ~filet).sum()), "ecl_retenue": float(ecl),
                       "couverture": float(ecl / enc.sum())})
    return pd.DataFrame(lignes)
