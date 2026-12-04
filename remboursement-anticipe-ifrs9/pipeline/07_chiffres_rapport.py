# Créé le 29/11/2026 (Phase 8) : chiffres du rapport lus dans les sorties du pipeline.
# Modification 04/12/2026 (lisibilité du staging) : ECL retenue décomposée par stage (stage 1 à 12 mois, stage 2 à
#   vie), par scénario et au total (ecl_synthese.csv, resume_ecl.json : stages).
# Modifications 29/11/2026 : chiffres de la section 4 (coefficients RA et défaut, rapports de cotes, verrouillage,
#   validation hors reports, erreurs-types, 2020–2021) ; nb() garde le signe en mode texte.
#   Sections 1, 2, 3, 5 et 7 : historique des taux, position du portefeuille, événements, scénarios, backtest, grille.
#   04/12/2026 : retrait de calibration_modele_livre_2023_2025.csv (fichier non produit par le pipeline).
#   Robustesse (S5b) : comparaison au RA constant et sensibilités LGD / chômage (macros et tableau d'annexe).
#   Section 6 : paramètres LGD, ajustement chômage et staging (config/ifrs9.yaml), segments, staging, Monte-Carlo.
#   04/12/2026 (date du défaut) : chiffres de S4c (moment du défaut, mensualités impayées au défaut), convention d'EAD
#   (config/ifrs9.yaml, ead) et effet de l'EAD lu dans les sensibilités de S5b.
"""Étape 7 du pipeline : écrit docs/rapport/chiffres.tex, une macro LaTeX par chiffre cité dans le rapport.

    python pipeline/07_chiffres_rapport.py

Aucun chiffre du rapport n'est tapé à la main : le texte LaTeX appelle \\ECLretenue, \\EffetRA, etc. Relancer cette
étape après le pipeline met le rapport à jour. Chaque macro indique en commentaire le fichier dont elle vient.

Entrées  : outputs/modeles/, outputs/ecl/, outputs/sensibilites/, base de prêts (effectif après nettoyage)
Sorties  : docs/rapport/chiffres.tex ; docs/rapport/tableaux/ (tableaux d'annexe)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ecl_prepay.config import ROOT  # noqa: E402

SORTIE = ROOT / "docs" / "rapport" / "chiffres.tex"
OUT = ROOT / "outputs"


def nb(x: float, d: int = 0) -> str:
    """Nombre à la française pour LaTeX : espace fine pour les milliers, virgule décimale, vrai signe moins."""
    s = f"{abs(x):,.{d}f}".replace(",", "\\,").replace(".", "{,}")
    return ("$-$" if x < 0 else "") + s


def pct(x: float, d: int = 1) -> str:
    return nb(100 * x, d) + "\\,\\%"


def md(x: float, d: int = 1) -> str:
    return nb(x / 1e6, d) + "\\,M\\$"


def main() -> int:
    m = []                                                            # (nom, valeur, source)
    add = lambda nom, val, src: m.append((nom, val, src))             # noqa: E731

    # Données
    try:
        from ecl_prepay.data import load_loans
        base = load_loans()
        add("NbPrets", nb(len(base)), "base de prêts après nettoyage (load_loans)")
        ev = base["event_label"].value_counts(normalize=True)
        add("PartEvRA", pct(ev.get("RA volontaire", 0)), "load_loans : part des prêts remboursés par anticipation")
        add("PartEvDef", pct(ev.get("défaut", 0)), "load_loans : part des prêts en défaut")
        add("PartEvActif", pct(ev.get("actif (censuré)", 0)), "load_loans : part des prêts encore actifs")
        add("PartQuinzeAns", pct((base["orig_term"] <= 180).mean(), 0), "load_loans : durée ≤ 15 ans")
        add("PartVingtAns", pct(((base["orig_term"] > 180) & (base["orig_term"] < 300)).mean(), 0), "load_loans : durée 15–25 ans")
    except FileNotFoundError:
        add("NbPrets", "\\textit{n.d.}", "base de prêts absente")

    # Taux (S3)
    rt = json.loads((OUT / "taux" / "resume_taux.json").read_text(encoding="utf-8"))
    cyc = pd.read_csv(OUT / "taux" / "cycles_pmms.csv")
    bas = cyc[(cyc["fin"] == "2020-12") & (cyc["sens"] == "baisse")].iloc[0]
    haut = cyc[(cyc["fin"] == "2023-10") & (cyc["sens"] == "hausse")].iloc[0]
    add("PMMSbas", nb(bas["niveau_fin"], 2) + "\\,\\%", "cycles_pmms.csv : fin de la baisse 2018-11 → 2020-12")
    add("PMMSdebutBaisse", nb(bas["niveau_debut"], 2) + "\\,\\%", "cycles_pmms.csv : début de la baisse 2018-11")
    add("PMMShaut", nb(haut["niveau_fin"], 2) + "\\,\\%", "cycles_pmms.csv : fin de la hausse 2020-12 → 2023-10")
    add("DureeHausse", nb(haut["duree_mois"]), "cycles_pmms.csv : durée de la hausse 2020-12 → 2023-10 (mois)")
    cm = rt["cycles"]
    add("NbPhases", nb(cm["phases_completes"]), "resume_taux.json : cycles.phases_completes")
    add("HausseMedAmp", nb(cm["hausse_mediane"]["amplitude"], 1), "resume_taux.json : cycles.hausse_mediane.amplitude")
    add("HausseMedDuree", nb(cm["hausse_mediane"]["duree_mois"]), "resume_taux.json : cycles.hausse_mediane.duree_mois")
    add("BaisseMedAmp", nb(-cm["baisse_mediane"]["amplitude"], 1), "resume_taux.json : cycles.baisse_mediane.amplitude (valeur absolue)")
    add("BaisseMedDuree", nb(cm["baisse_mediane"]["duree_mois"]), "resume_taux.json : cycles.baisse_mediane.duree_mois")
    mk = rt["markov"]["part_mois_regime_agite"]
    add("AgiteVingt", pct(mk["2020–2024"], 0), "resume_taux.json : markov.part_mois_regime_agite.2020–2024")
    add("AgiteQuinze", pct(mk["2015–2019"], 0), "resume_taux.json : markov.part_mois_regime_agite.2015–2019")
    pf = rt["portefeuille"]
    add("MonnaieDecVingt", pct(pf["2020-12"]["dans_la_monnaie"], 0), "resume_taux.json : portefeuille.2020-12.dans_la_monnaie")
    add("VerrouOctVingtTrois", pct(pf["2023-10"]["verrouille"], 0), "resume_taux.json : portefeuille.2023-10.verrouille")
    add("MonnaieOctVingtTrois", pct(pf["2023-10"]["dans_la_monnaie"], 1), "resume_taux.json : portefeuille.2023-10.dans_la_monnaie")
    ar = rt["arrete"]
    add("PMMSarrete", nb(ar["pmms30_reference"], 2) + "\\,\\%", "resume_taux.json : arrete.pmms30_reference")
    add("MonnaieArrete", pct(ar["dans_la_monnaie"], 0), "resume_taux.json : arrete.dans_la_monnaie")
    add("VerrouArrete", pct(ar["verrouille"], 0), "resume_taux.json : arrete.verrouille")
    add("MonnaieMoinsUn", pct(ar["dans_la_monnaie_si_pmms_moins_1pt"], 0), "resume_taux.json : arrete.dans_la_monnaie_si_pmms_moins_1pt")
    add("MonnaieMoinsDeux", pct(ar["dans_la_monnaie_si_pmms_moins_2pt"], 0), "resume_taux.json : arrete.dans_la_monnaie_si_pmms_moins_2pt")
    add("MonnaiePlusUn", pct(ar["dans_la_monnaie_si_pmms_plus_1pt"], 0), "resume_taux.json : arrete.dans_la_monnaie_si_pmms_plus_1pt")
    pg = ar["par_generation"]
    add("PartGenVingt", pct(pg["2020–2021"]["part_encours"], 0), "resume_taux.json : arrete.par_generation.2020–2021.part_encours")
    add("IncMedVingt", nb(pg["2020–2021"]["incitation_mediane"], 1), "resume_taux.json : arrete.par_generation.2020–2021.incitation_mediane")
    add("IncMedRecent", nb(pg["2022–2026"]["incitation_mediane"], 1), "resume_taux.json : arrete.par_generation.2022–2026.incitation_mediane")
    p20 = rt["controle_pmms20"]["240"]
    add("PoidsVingtImpl", nb(p20["poids_implicite_profil_egal"], 2), "resume_taux.json : controle_pmms20.240.poids_implicite_profil_egal")
    add("PoidsVingtRetenu", nb(p20["poids_retenu"], 2), "resume_taux.json : controle_pmms20.240.poids_retenu")

    # Scénarios (S1, S2)
    rsc = json.loads((OUT / "scenarios" / "resume.json").read_text(encoding="utf-8"))
    add("FenetreDebut", rsc["fenetre"][0], "scenarios/resume.json : fenetre[0]")
    add("FenetreFin", rsc["fenetre"][1], "scenarios/resume.json : fenetre[1]")
    add("NbRetards", nb(rsc["bvar"]["retards"]), "scenarios/resume.json : bvar.retards")
    add("NbTirages", nb(rsc["tirages"]), "scenarios/resume.json : tirages")
    add("NbTrajMC", nb(rsc["trajectoires_mc"]), "scenarios/resume.json : trajectoires_mc")
    qn = rsc["quadrature"]["percentiles_noeuds"]
    for v_, n_ in zip(qn, ["Fav", "Cen", "Adv"]):
        add(f"Perc{n_}", nb(100 * v_, 1), f"scenarios/resume.json : quadrature.percentiles_noeuds ({n_})")
    an = rsc["quadrature"]["ancrages"]
    add("AncrePMMS", nb(an["pmms30"], 2) + "\\,\\%", "scenarios/resume.json : quadrature.ancrages.pmms30")
    add("AncreChomage", nb(an["chomage"], 2) + "\\,\\%", "scenarios/resume.json : quadrature.ancrages.chomage")
    add("DepartPMMS", nb(rsc["depart"]["pmms30"], 2) + "\\,\\%", "scenarios/resume.json : depart.pmms30")
    add("DepartChomage", nb(rsc["depart"]["chomage"], 1) + "\\,\\%", "scenarios/resume.json : depart.chomage")
    sc = pd.read_csv(OUT / "scenarios" / "scenarios.csv").query("methode == 'quadrature'")
    for n_, s_ in [("Fav", "favorable"), ("Cen", "central"), ("Adv", "adverse")]:
        d_ = sc[sc["scenario"] == s_].sort_values("h")
        add(f"ChomTrenteSix{n_}", nb(float(d_.loc[d_["h"] == 36, "chomage"].iloc[0]), 1) + "\\,\\%", f"scenarios.csv : {s_}, chômage à 36 mois")
        h0, h36 = rsc["depart"]["hpi"], float(d_.loc[d_["h"] == 36, "hpi"].iloc[0])
        add(f"PrixTrenteSix{n_}", pct(h36 / h0 - 1, 0), f"scenarios.csv : {s_}, variation des prix FHFA sur 36 mois")
        add(f"PMMSmoy{n_}", nb(float(d_["pmms30"].mean()), 2) + "\\,\\%", f"scenarios.csv : {s_}, PMMS 30 ans moyen")
    bt = pd.read_csv(OUT / "scenarios" / "validation" / "synthese_backtest.csv")
    bt = bt[(bt["modele"] == "principal") & bt["periode"].str.startswith("origines")]
    for var, n_ in [("pmms30", "PMMS"), ("chomage", "Chom"), ("log_hpi", "Prix")]:
        for h_, nh in [(12, "Douze"), (36, "TrenteSix")]:
            add(f"Couv{n_}{nh}", pct(float(bt[(bt["variable"] == var) & (bt["h"] == h_)]["couverture_90"].iloc[0]), 0),
                f"synthese_backtest.csv : principal, {var}, h={h_}, couverture_90")
    add("NbOrigines", nb(json.loads((OUT / "scenarios" / "validation" / "resume_validation.json").read_text(encoding="utf-8"))["origines_glissantes"]),
        "resume_validation.json : origines_glissantes")

    # Modèles (S4, S4b)
    r4 = json.loads((OUT / "modeles" / "resume_modeles.json").read_text(encoding="utf-8"))
    v = r4["validation"]
    add("NbPretsEchantillon", nb(r4["prets"]), "resume_modeles.json : prets")
    add("AUCraEst", nb(v["pp12"]["estimation"]["auc"], 2), "resume_modeles.json : validation.pp12.estimation.auc")
    add("AUCraTest", nb(v["pp12"]["test"]["auc"], 2), "resume_modeles.json : validation.pp12.test.auc")
    add("PPtestObs", pct(v["pp12"]["test"]["observe"]), "validation.pp12.test.observe")
    add("PPtestPred", pct(v["pp12"]["test"]["predit"]), "validation.pp12.test.predit")
    add("AUCpdEst", nb(v["pd12"]["estimation"]["auc"], 2), "validation.pd12.estimation.auc")
    add("AUCpdTest", nb(v["pd12"]["test"]["auc"], 2), "validation.pd12.test.auc")
    lec = pd.read_csv(OUT / "modeles" / "facteurs_ra_lecture.csv")
    def pp(fac, prof, inc=1.0):
        x = lec[(lec["facteur"] == fac) & (lec["profil"] == prof) & (lec["incitation"].round(2) == inc)]
        return float(x["pp12"].iloc[0])
    add("PPref", pct(pp("FICO", "760 (référence)"), 0), "facteurs_ra_lecture.csv : référence, incitation 1 pt")
    add("PPltvCentDix", pct(pp("LTV courante", "110 %"), 0), "facteurs_ra_lecture.csv : LTV 110 %, 1 pt")
    add("PPficoSixCents", pct(pp("FICO", "600"), 0), "facteurs_ra_lecture.csv : FICO 600, 1 pt")
    add("PPmontantCent", pct(pp("Montant à l'octroi", "100 k$"), 0), "facteurs_ra_lecture.csv : 100 k$, 1 pt")
    add("PPburnoutTrenteSix", pct(pp("Burnout (mois passés dans la monnaie)", "36"), 0), "facteurs_ra_lecture.csv : burnout 36")

    # Section 4 : coefficients des modèles livrés (log-odds mensuels) et rapports de cotes
    import math
    cra = pd.read_csv(OUT / "modeles" / "ra_livre_coefficients.csv", index_col=0)["coef"]
    cdf = pd.read_csv(OUT / "modeles" / "defaut_livre_coefficients.csv", index_col=0)["coef"]
    for nom, var in [("CoefIncPlus", "inc+"), ("CoefIncFicoBas", "inc+_x_fico<680"), ("CoefIncLtvHaut", "inc+_x_ltvc>90"),
                     ("CoefIncMontant", "inc+_x_log_montant"), ("CoefIncBurnout", "inc+_x_log_burnout"),
                     ("CoefIncSolde", "inc+_x_log_solde"), ("CoefLtvSup", "ltvc_cl_ltvc>100"), ("CoefLtvNeuf", "ltvc_cl_ltvc90-100"),
                     ("CoefLogSolde", "log_solde_restant"), ("CoefVerrou", "verrou"), ("CoefInvest", "investissement"),
                     ("CoefRAFicoSix", "fico_cl_fico<620"), ("CoefRAFicoSixDeux", "fico_cl_fico620-679")]:
        add(nom, nb(cra[var], 2), f"ra_livre_coefficients.csv : {var}")
    add("ORltvSupRA", nb(math.exp(cra["ltvc_cl_ltvc>100"]), 2), "exp(coef ltvc>100), modèle de RA livré")
    for nom, var in [("CoefDefFicoSix", "fico_fico<620"), ("CoefDefFicoSixDeux", "fico_fico620-679"), ("CoefDefLtvSup", "ltvc_ltvc>100"),
                     ("CoefDefDti", "dti_dti43-50"), ("CoefDefSpread", "spread_octroi"), ("CoefDefPmms", "pmms_octroi"),
                     ("CoefDefChomage", "chomage"), ("CoefDefCoEmp", "plusieurs_emprunteurs")]:
        add(nom, nb(cdf[var], 2), f"defaut_livre_coefficients.csv : {var}")
    for nom, var in [("ORdefFicoSix", "fico_fico<620"), ("ORdefLtvSup", "ltvc_ltvc>100"), ("ORdefCoEmp", "plusieurs_emprunteurs")]:
        add(nom, nb(math.exp(cdf[var]), 1), f"exp(coef {var}), modèle de défaut livré")
    vl = r4["verrou_livre"]
    add("PValNoeudVerrou", nb(vl["p_noeud"], 2), "resume_modeles.json : verrou_livre.p_noeud")
    vv = r4["verrouillage"]
    add("VerrouObs", pct(vv["observe_sous_moins2"]), "verrouillage.observe_sous_moins2 (2023–2025, incitation < −2)")
    add("VerrouPred", pct(vv["verrouillage_sous_moins2"]), "verrouillage.verrouillage_sous_moins2")
    add("VerrouPlancher", pct(vv["plancher_sous_moins2"]), "verrouillage.plancher_sous_moins2")
    q = r4["incitation_estimation_q01_q99"]
    add("IncEstQun", nb(q[0], 1), "incitation_estimation_q01_q99[0]")
    add("IncEstQnn", nb(q[1], 1), "incitation_estimation_q01_q99[1]")
    hc = v["pp12"]["test hors reports COVID"]
    add("PPtestHorsObs", pct(hc["observe"]), "validation.pp12.test hors reports COVID.observe")
    add("PPtestHorsPred", pct(hc["predit"]), "validation.pp12.test hors reports COVID.predit")
    add("PPestObs", pct(v["pp12"]["estimation"]["observe"]), "validation.pp12.estimation.observe")
    add("PPestPred", pct(v["pp12"]["estimation"]["predit"]), "validation.pp12.estimation.predit")
    dh = v["pd12"]["test hors reports COVID"]
    add("PDtestHorsObs", pct(dh["observe"], 2), "validation.pd12.test hors reports COVID.observe")
    add("PDtestHorsPred", pct(dh["predit"], 2), "validation.pd12.test hors reports COVID.predit")
    add("AUCpdTestHors", nb(dh["auc"], 2), "validation.pd12.test hors reports COVID.auc")
    add("PDtestObs", pct(v["pd12"]["test"]["observe"], 2), "validation.pd12.test.observe")
    et = r4["erreurs_types_ratio_mediane"]
    add("RatioETra", nb(et["ra"], 2), "erreurs_types_ratio_mediane.ra")
    add("RatioETdef", nb(et["defaut"], 2), "erreurs_types_ratio_mediane.defaut")
    a21 = pd.read_csv(OUT / "modeles" / "annexe_2020_2021_ra_par_incitation.csv")
    dom = a21[(a21["periode"] == "2020–2021") & ~a21["classe"].str.contains("hors domaine")]
    add("RatioRAvingt", nb((dom["observe"] * dom["prets"]).sum() / (dom["predit"] * dom["prets"]).sum(), 2),
        "annexe_2020_2021_ra_par_incitation.csv : 2020–2021, observé / prédit pondéré, dans le domaine")
    ref11 = a21[(a21["periode"] == "2011–2019")]
    add("RatioRAonze", nb((ref11["observe"] * ref11["prets"]).sum() / (ref11["predit"] * ref11["prets"]).sum(), 2),
        "annexe_2020_2021_ra_par_incitation.csv : 2011–2019, observé / prédit pondéré")

    # ECL (S5)
    r5 = json.loads((OUT / "ecl" / "resume_ecl.json").read_text(encoding="utf-8"))
    add("Arrete", r5["arrete"], "resume_ecl.json : arrete")
    add("NbPretsActifs", nb(r5["prets"]), "resume_ecl.json : prets")
    add("Encours", nb(r5["encours"] / 1e9, 1) + "\\,Md\\$", "resume_ecl.json : encours")
    add("ECLretenue", md(r5["ecl_retenue"]), "resume_ecl.json : ecl_retenue")
    add("Couverture", nb(1e4 * r5["couverture"], 1) + "\\,pb", "resume_ecl.json : couverture")
    add("AjustChomage", md(r5["ajustement_chomage"]), "resume_ecl.json : ajustement_chomage")
    add("EffetRA", pct(r5["effet_ra_relatif"], 0), "resume_ecl.json : effet_ra_relatif")
    add("EffetMI", pct(r5["effet_assurance_relatif"], 0), "resume_ecl.json : effet_assurance_relatif")
    add("PartStageDeux", pct(r5["part_stage2_prets"], 2), "resume_ecl.json : part_stage2_prets")
    add("PDdouze", pct(r5["pd12_ponderee_moyenne"], 2), "resume_ecl.json : pd12_ponderee_moyenne")
    add("PPdouze", pct(r5["pp12_ponderee_moyenne"]), "resume_ecl.json : pp12_ponderee_moyenne")
    add("VieAttendue", nb(r5["vie_attendue_centrale_ans"], 1) + "\\,ans", "resume_ecl.json : vie_attendue_centrale_ans")
    for s, n in [("favorable", "Fav"), ("central", "Cen"), ("adverse", "Adv")]:
        add(f"ECLvie{n}", md(r5["ecl_vie_par_scenario"][s]), f"resume_ecl.json : ecl_vie_par_scenario.{s}")
        add(f"ECLret{n}", md(r5["ecl_retenue_par_scenario"][s]), f"resume_ecl.json : ecl_retenue_par_scenario.{s}")
        add(f"Poids{n}", pct(r5["poids"][s], 0), f"resume_ecl.json : poids.{s}")
    add("ECLvieSansRA", md(r5["pont"]["sans_ra"]), "resume_ecl.json : pont.sans_ra")
    mc = r5["monte_carlo"]
    add("EcartMC", pct(mc["ponderee"] / mc["moyenne"] - 1), "resume_ecl.json : monte_carlo")

    # Section 6 : hypothèses (config/ifrs9.yaml) et résultats détaillés
    from ecl_prepay.config import charger_config
    ci = charger_config("ifrs9")
    add("LGDfrais", pct(ci["lgd"]["frais"], 0), "config/ifrs9.yaml : lgd.frais")
    add("LGDdecote", pct(ci["lgd"]["decote"], 0), "config/ifrs9.yaml : lgd.decote")
    add("LGDdelai", nb(ci["lgd"]["delai_mois"]), "config/ifrs9.yaml : lgd.delai_mois")
    add("LGDplancher", pct(ci["lgd"]["plancher"], 0), "config/ifrs9.yaml : lgd.plancher")
    add("LGDfinMI", nb(ci["lgd"]["fin_assurance_ltv"]) + "\\,\\%", "config/ifrs9.yaml : lgd.fin_assurance_ltv")
    aj = ci["ajustement_chomage"]
    add("AjMult", nb(aj["multiplicateur_par_point"], 2), "config/ifrs9.yaml : ajustement_chomage.multiplicateur_par_point")
    add("AjMultBas", nb(aj["sensibilite"][0], 2), "config/ifrs9.yaml : ajustement_chomage.sensibilite[0]")
    add("AjMultHaut", nb(aj["sensibilite"][1], 2), "config/ifrs9.yaml : ajustement_chomage.sensibilite[1]")
    add("AjRef", nb(aj["chomage_reference"], 1) + "\\,\\%", "config/ifrs9.yaml : ajustement_chomage.chomage_reference")
    add("SeuilStaging", nb(ci["staging"]["seuil_relatif"], 1), "config/ifrs9.yaml : staging.seuil_relatif")
    add("ECLretModele", md(r5["ecl_retenue_modele"]), "resume_ecl.json : ecl_retenue_modele")
    add("PartStageDeuxEnc", pct(r5["part_stage2_encours"], 2), "resume_ecl.json : part_stage2_encours")
    syn = pd.read_csv(OUT / "ecl" / "ecl_synthese.csv").set_index("scenario")
    add("ECLviePond", md(syn.loc["pondéré", "ecl_vie"]), "ecl_synthese.csv : pondéré, ecl_vie")
    for s, n in [("favorable", "Fav"), ("central", "Cen"), ("adverse", "Adv"), ("pondéré", "Pond")]:
        add(f"ECLretSun{n}", md(syn.loc[s, "ecl_retenue_stage1"]), f"ecl_synthese.csv : {s}, ecl_retenue_stage1")
        add(f"ECLretSdeux{n}", md(syn.loc[s, "ecl_retenue_stage2"]), f"ecl_synthese.csv : {s}, ecl_retenue_stage2")
    sg5 = r5["stages"]
    enc5 = sg5["1"]["encours"] + sg5["2"]["encours"]
    add("PretsStageUn", nb(sg5["1"]["prets"]), "resume_ecl.json : stages.1.prets")
    add("PretsStageDeux", nb(sg5["2"]["prets"]), "resume_ecl.json : stages.2.prets")
    add("PartEncStageUn", pct(sg5["1"]["encours"] / enc5, 1), "resume_ecl.json : stages, part de l'encours en stage 1")
    add("PartECLStageDeux", pct(sg5["2"]["ecl"] / r5["ecl_retenue"], 1), "resume_ecl.json : stages.2.ecl / ecl_retenue")
    add("RetStageUn", md(r5["retenue_stage1"]), "resume_ecl.json : retenue_stage1")
    add("RetStageDeux", md(r5["retenue_stage2"]), "resume_ecl.json : retenue_stage2")
    add("VieStageUnCen", md(r5["pont"]["vie_stage1"]), "resume_ecl.json : pont.vie_stage1 (central)")
    add("VieStageDeuxCen", md(r5["pont"]["vie_stage2"]), "resume_ecl.json : pont.vie_stage2 (central)")
    add("RetStageUnCen", md(r5["pont"]["retenue_stage1_central"]), "resume_ecl.json : pont.retenue_stage1_central")
    cv1, cv2 = sg5["1"]["ecl"] / sg5["1"]["encours"], sg5["2"]["ecl"] / sg5["2"]["encours"]
    add("RatioCouvStages", nb(cv2 / cv1, 0), "resume_ecl.json : stages, couverture stage 2 / stage 1")
    stg = pd.read_csv(OUT / "ecl" / "staging.csv")
    for st, n in [(1, "Un"), (2, "Deux")]:
        g = stg[stg["stage"] == st]
        add(f"CouvStage{n}", nb(1e4 * g["ecl"].sum() / g["encours"].sum(), 1) + "\\,pb", f"staging.csv : stage {st}, ecl / encours")
    seg = pd.read_csv(OUT / "ecl" / "ecl_par_segment.csv")
    def sg(axe, segm, col):
        return float(seg[(seg["axe"] == axe) & (seg["segment"] == segm)][col].iloc[0])
    add("RedRAverrou", pct(sg("incitation", "verrouillé (< −2)", "reduction_ra"), 0), "ecl_par_segment.csv : verrouillé, reduction_ra")
    add("RedRAmonnaie", pct(sg("incitation", "dans la monnaie (> 0,5)", "reduction_ra"), 0), "ecl_par_segment.csv : dans la monnaie, reduction_ra")
    add("VieVerrou", nb(sg("incitation", "verrouillé (< −2)", "vie_attendue") / 12, 1) + "\\,ans", "ecl_par_segment.csv : verrouillé, vie_attendue")
    add("VieMonnaie", nb(sg("incitation", "dans la monnaie (> 0,5)", "vie_attendue") / 12, 1) + "\\,ans", "ecl_par_segment.csv : dans la monnaie, vie_attendue")
    add("PartVerrou", pct(sg("incitation", "verrouillé (< −2)", "part_encours"), 0), "ecl_par_segment.csv : verrouillé, part_encours")
    add("PartMonnaie", pct(sg("incitation", "dans la monnaie (> 0,5)", "part_encours"), 0), "ecl_par_segment.csv : dans la monnaie, part_encours")
    add("RedRArecent", pct(sg("generation", "2022–2026", "reduction_ra"), 0), "ecl_par_segment.csv : génération 2022–2026, reduction_ra")
    add("PartRecent", pct(sg("generation", "2022–2026", "part_encours"), 0), "ecl_par_segment.csv : génération 2022–2026, part_encours")
    ss = pd.read_csv(OUT / "ecl" / "staging_sensibilite.csv")
    r11 = ss[(ss["type"] == "relative") & (ss["seuil"].round(2) == 1.10)].iloc[0]
    add("StageUnDixPart", pct(r11["part_prets_s2"], 1), "staging_sensibilite.csv : relatif 1,10, part_prets_s2")
    add("StageUnDixECL", md(r11["ecl_retenue"]), "staging_sensibilite.csv : relatif 1,10, ecl_retenue")
    pp = pd.read_csv(OUT / "ecl" / "ecl_par_pret.csv.gz", usecols=["pd12_sans_ra", "pd12_octroi"])
    add("RatioPDmax", nb(float((pp["pd12_sans_ra"] / pp["pd12_octroi"]).max()), 2), "ecl_par_pret.csv.gz : max(pd12 pondérée / pd12 octroi)")
    add("RatioPDmed", nb(float((pp["pd12_sans_ra"] / pp["pd12_octroi"]).median()), 2), "ecl_par_pret.csv.gz : médiane du ratio")
    add("MCpCinq", md(mc["p05"], 2), "resume_ecl.json : monte_carlo.p05 (1 000 prêts)")
    add("MCpNonante", md(mc["p95"], 2), "resume_ecl.json : monte_carlo.p95 (1 000 prêts)")

    # Sensibilités (S6)
    c2 = pd.read_csv(OUT / "sensibilites" / "couche2.csv").set_index("choc_pb")
    for ch, n in [(-200, "Baisse"), (200, "Hausse")]:
        add(f"ECLvie{n}", md(c2.loc[ch, "ecl_vie"]), f"couche2.csv : ecl_vie, {ch:+d} pb")
        add(f"VarECLvie{n}", pct(c2.loc[ch, "variation_ecl_vie"], 0), f"couche2.csv : variation_ecl_vie, {ch:+d} pb")
        add(f"VarECLret{n}", pct(c2.loc[ch, "variation_ecl_retenue"], 0), f"couche2.csv : variation_ecl_retenue, {ch:+d} pb")
        add(f"PPdouze{n}", pct(c2.loc[ch, "pp12"]), f"couche2.csv : pp12, {ch:+d} pb")
        add(f"Vie{n}", nb(c2.loc[ch, "vie_attendue"] / 12, 1) + "\\,ans", f"couche2.csv : vie_attendue, {ch:+d} pb")
    dec = pd.read_csv(OUT / "sensibilites" / "decomposition.csv")
    a = dec[(dec["mesure"] == "ecl_vie") & (dec["scenario"] == "adverse")].iloc[0]
    for col, n in [("ecart_total", "Total"), ("effet_macro", "Macro"), ("effet_taux", "Taux"), ("interaction", "Inter")]:
        add(f"DecAdv{n}", md(a[col]), f"decomposition.csv : adverse, ecl_vie, {col}")
    ir = pd.read_csv(OUT / "sensibilites" / "irrbb_annexe.csv")
    port = ir[ir["segment"] == "portefeuille"].set_index("choc_pb")
    add("MultBaisse", nb(port.loc[-200, "multiplicateur_modele"], 2), "irrbb_annexe.csv : portefeuille, −200 pb")
    add("MultHausse", nb(port.loc[200, "multiplicateur_modele"], 2), "irrbb_annexe.csv : portefeuille, +200 pb")
    rs = json.loads((OUT / "sensibilites" / "resume_sensibilites.json").read_text(encoding="utf-8"))
    hd = {str(k): x for k, x in rs["part_encours_hors_domaine"].items()}
    add("HorsDomaine", pct(hd["-200"], 0), "resume_sensibilites.json : part_encours_hors_domaine.-200")

    gr = pd.read_csv(OUT / "sensibilites" / "grille.csv")
    for ch, n_ in [(-200, "Baisse"), (0, "Cen"), (200, "Hausse")]:
        g_ = gr[gr["choc_pb"] == ch].set_index("macro")["ecl_vie"]
        add(f"EcartGrille{n_}", md(g_["adverse"] - g_["favorable"]), f"grille.csv : adverse − favorable, {ch:+d} pb")
    add("GrilleMin", md(gr["ecl_vie"].min()), "grille.csv : minimum")
    add("GrilleMax", md(gr["ecl_vie"].max()), "grille.csv : maximum")
    fav = dec[(dec["mesure"] == "ecl_vie") & (dec["scenario"] == "favorable")].iloc[0]
    for col, n_ in [("ecart_total", "Total"), ("effet_macro", "Macro"), ("effet_taux", "Taux"), ("interaction", "Inter")]:
        add(f"DecFav{n_}", md(fav[col]), f"decomposition.csv : favorable, ecl_vie, {col}")
    add("DecAdvShapMacro", md(a["shapley_macro"]), "decomposition.csv : adverse, shapley_macro")
    add("DecAdvShapTaux", md(a["shapley_taux"]), "decomposition.csv : adverse, shapley_taux")
    for ch, n_ in [(-225, "BaisseLong"), (225, "HausseLong")]:
        add(f"VarECLvie{n_}", pct(c2.loc[ch, "variation_ecl_vie"], 0), f"couche2.csv : variation_ecl_vie, {ch:+d} pb")
    add("ECLretBaisse", md(c2.loc[-200, "ecl_retenue"]), "couche2.csv : ecl_retenue, −200 pb")
    add("ECLretHausse", md(c2.loc[200, "ecl_retenue"]), "couche2.csv : ecl_retenue, +200 pb")
    inc = pd.read_csv(OUT / "sensibilites" / "couche2_par_incitation.csv")
    for cl, n_ in [("verrouillé (< −2)", "Verrou"), ("0 à 0,5", "Proche"), ("dans la monnaie (> 0,5)", "Monnaie")]:
        for ch, nh in [(-200, "Baisse"), (200, "Hausse")]:
            add(f"VarInc{n_}{nh}", pct(float(inc[(inc["classe"] == cl) & (inc["choc_pb"] == ch)]["variation_ecl_vie"].iloc[0]), 0),
                f"couche2_par_incitation.csv : {cl}, {ch:+d} pb, variation_ecl_vie")

    add("MultBaleBaisse", nb(port.loc[-200, "multiplicateur_bale"], 1), "irrbb_annexe.csv : multiplicateur_bale, −200 pb")
    add("MultBaleHausse", nb(port.loc[200, "multiplicateur_bale"], 1), "irrbb_annexe.csv : multiplicateur_bale, +200 pb")
    add("PlafondInc", nb(charger_config("modeles")["ra"]["plafond_incitation"]), "config/modeles.yaml : ra.plafond_incitation")

    # Robustesse (S5b)
    rb = json.loads((OUT / "robustesse" / "resume_robustesse.json").read_text(encoding="utf-8"))
    add("CPRhist", pct(rb["cpr_historique"], 1), "resume_robustesse.json : cpr_historique")
    cn = pd.read_csv(OUT / "robustesse" / "comparaison_naif.csv").set_index(["approche", "trajectoire"])
    add("ECLvieNaif", md(cn.loc[("RA constant", "central"), "ecl_vie"]), "comparaison_naif.csv : RA constant, central, ecl_vie")
    add("ECLretNaif", md(cn.loc[("RA constant", "pondéré"), "ecl_retenue"]), "comparaison_naif.csv : RA constant, pondéré, ecl_retenue")
    add("ECLviePondNaif", md(cn.loc[("RA constant", "pondéré"), "ecl_vie"]), "comparaison_naif.csv : RA constant, pondéré, ecl_vie")
    add("VieNaif", nb(cn.loc[("RA constant", "central"), "vie_ans"], 1) + "\\,ans", "comparaison_naif.csv : RA constant, central, vie_ans")
    add("PPnaif", pct(cn.loc[("RA constant", "central"), "pp12"], 1), "comparaison_naif.csv : RA constant, central, pp12")
    add("ECLvieNaifBaisse", md(cn.loc[("RA constant", "central −200 pb"), "ecl_vie"]), "comparaison_naif.csv : RA constant, −200 pb")
    add("ECLvieNaifHausse", md(cn.loc[("RA constant", "central +200 pb"), "ecl_vie"]), "comparaison_naif.csv : RA constant, +200 pb")
    add("EcartNaifModele", pct(cn.loc[("RA constant", "central"), "ecl_vie"] / cn.loc[("modèle", "central"), "ecl_vie"] - 1, 0),
        "comparaison_naif.csv : RA constant / modèle − 1, central, ecl_vie")
    # écart par classe d'incitation : non calculé ici (agrégat seulement)
    sh = pd.read_csv(OUT / "robustesse" / "sensibilites_hypotheses.csv")
    t = ["% Généré par pipeline/07_chiffres_rapport.py (sensibilites_hypotheses.csv)\n",
         "\\begin{tabular}{lcccc}\n\\toprule\n",
         "Variante & ECL retenue & Écart & ECL à vie pondérée & Écart \\\\\n\\midrule\n"]
    for _, r_ in sh.iterrows():
        e1 = "---" if r_["variante"] == "hypothèses retenues" else pct(r_["ecart_retenue"], 0)
        e2 = "---" if r_["variante"] == "hypothèses retenues" else pct(r_["ecart_vie"], 0)
        lib = str(r_["variante"]).replace("×", "$\\times$")
        t.append(f"{lib} & {md(r_['ecl_retenue'])} & {e1} & {md(r_['ecl_vie'])} & {e2} \\\\\n")
    t.append("\\bottomrule\n\\end{tabular}\n")
    (SORTIE.parent / "tableaux").mkdir(exist_ok=True)
    (SORTIE.parent / "tableaux" / "sensibilites_hypotheses.tex").write_text("".join(t), encoding="utf-8")
    for nom, var in [("SensLGDbas", "LGD basse"), ("SensLGDhaut", "LGD haute"), ("SensChomBas", "× 1,10"), ("SensChomHaut", "× 1,20"),
                     ("SensEADancienne", "ancienne convention"), ("SensEADsansInt", "sans intérêts courus")]:
        x = sh[sh["variante"].str.contains(var, regex=False)].iloc[0]
        add(nom, pct(x["ecart_retenue"], 0), f"sensibilites_hypotheses.csv : {x['variante']}, ecart_retenue")
        add(nom + "Abs", pct(abs(x["ecart_retenue"]), 0), f"valeur absolue de {nom}")
    for nom, var in [("SensEADancienneVie", "ancienne convention"), ("SensEADsansIntVie", "sans intérêts courus")]:
        x = sh[sh["variante"].str.contains(var, regex=False)].iloc[0]
        add(nom, pct(x["ecart_vie"], 1), f"sensibilites_hypotheses.csv : {x['variante']}, ecart_vie")
    x = sh[sh["variante"].str.contains("ancienne convention", regex=False)].iloc[0]
    add("ECLretAncienneEAD", md(x["ecl_retenue"]), "sensibilites_hypotheses.csv : ancienne convention, ecl_retenue")
    add("HausseEADretenue", pct(1 / (1 + x["ecart_retenue"]) - 1, 1), "1 / (1 + écart de l'ancienne convention) − 1, ECL retenue")
    add("HausseEADvie", pct(1 / (1 + x["ecart_vie"]) - 1, 1), "1 / (1 + écart de l'ancienne convention) − 1, ECL à vie")
    add("EADecheances", nb(ci["ead"]["echeances_impayees"]), "config/ifrs9.yaml : ead.echeances_impayees")

    # Moment du défaut et solde au défaut (S4c)
    rd = json.loads((OUT / "modeles" / "resume_date_defaut.json").read_text(encoding="utf-8"))
    add("AgePicDef", nb(rd["age_pic_hors_reports"]), "resume_date_defaut.json : age_pic_hors_reports")
    add("HdefPic", pct(rd["h_pic_hors_reports"], 3), "resume_date_defaut.json : h_pic_hors_reports")
    add("HdefAnUn", pct(rd["h_moyen_an1_hors_reports"], 3), "resume_date_defaut.json : h_moyen_an1_hors_reports")
    add("HdefAnTroisCinq", pct(rd["h_moyen_an3_5_hors_reports"], 3), "resume_date_defaut.json : h_moyen_an3_5_hors_reports")
    add("HdefAnHuitDix", pct(rd["h_moyen_an8_10_hors_reports"], 3), "resume_date_defaut.json : h_moyen_an8_10_hors_reports")
    add("RapportAnTroisUn", nb(rd["rapport_an3_5_an1"], 1), "resume_date_defaut.json : rapport_an3_5_an1")
    add("CIFdefDouze", pct(rd["cif_def_12"], 1), "resume_date_defaut.json : cif_def_12")
    add("CIFdefCentVingt", pct(rd["cif_def_120"], 1), "resume_date_defaut.json : cif_def_120")
    add("PartDefAvantDouze", pct(rd["part_cif_120_avant_12"], 0), "resume_date_defaut.json : part_cif_120_avant_12")
    add("PartDefNonante", pct(rd["part_statut_90j"], 0), "resume_date_defaut.json : part_statut_90j")
    add("PartReconst", pct(rd["part_reconstitues"], 0), "resume_date_defaut.json : part_reconstitues")
    add("EchImpMode", nb(rd["mode"]), "resume_date_defaut.json : mode")
    add("EchImpMoy", nb(rd["moyenne"], 1), "resume_date_defaut.json : moyenne")
    rep = pd.read_csv(OUT / "modeles" / "defaut_echeances_impayees.csv").set_index("echeances_impayees")["part"]
    add("PartEchImpMode", pct(rep.loc[rd["mode"]], 0), "defaut_echeances_impayees.csv : part au mode")
    add("PartEchImpDeuxQuatre", pct(rd["part_2_a_4"], 0), "resume_date_defaut.json : part_2_a_4")

    cfgl = ci["lgd"]["sensibilite"]
    add("LGDfraisBas", pct(cfgl["frais"][0], 0), "config/ifrs9.yaml : lgd.sensibilite.frais[0]")
    add("LGDfraisHaut", pct(cfgl["frais"][1], 0), "config/ifrs9.yaml : lgd.sensibilite.frais[1]")
    add("LGDdecoteBas", pct(cfgl["decote"][0], 0), "config/ifrs9.yaml : lgd.sensibilite.decote[0]")
    add("LGDdecoteHaut", pct(cfgl["decote"][1], 0), "config/ifrs9.yaml : lgd.sensibilite.decote[1]")

    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    # Tableaux d'annexe (LaTeX), générés à partir des sorties
    tab_dir = SORTIE.parent / "tableaux"
    tab_dir.mkdir(exist_ok=True)
    ss = pd.read_csv(OUT / "ecl" / "staging_sensibilite.csv")
    t = ["% Généré par pipeline/07_chiffres_rapport.py (staging_sensibilite.csv)\n",
         "\\begin{tabular}{lcccc}\n\\toprule\n",
         "Règle de dégradation & Prêts en stage 2 & Encours en stage 2 & Prêts déclenchés par la PD & ECL retenue \\\\\n\\midrule\n"]
    for _, r_ in ss.iterrows():
        regle = (f"relative $\\times$ {nb(r_['seuil'], 2)}" if r_["type"] == "relative" else f"absolue $+$ {nb(r_['seuil'], 1)} pt")
        if r_["retenue"]:
            regle = "\\textbf{" + regle + " (retenue)}"
        t.append(f"{regle} & {pct(r_['part_prets_s2'], 2)} & {pct(r_['part_encours_s2'], 2)} & {nb(r_['prets_sicr_pd'])} & {md(r_['ecl_retenue'])} \\\\\n")
    t.append("\\bottomrule\n\\end{tabular}\n")
    (tab_dir / "staging_sensibilite.tex").write_text("".join(t), encoding="utf-8")
    t = ["% Généré par pipeline/07_chiffres_rapport.py (irrbb_annexe.csv)\n",
         "\\begin{tabular}{lccccc}\n\\toprule\n",
         "Segment & Part de l'encours & PP12 sans choc & $\\times$ modèle $-$200 pb & $\\times$ modèle $+$200 pb & Vie (ans) \\\\\n\\midrule\n"]
    for segm, d_ in ir[ir["choc_pb"].abs() == 200].groupby("segment", sort=False):
        d_ = d_.set_index("choc_pb")
        lib = str(segm).replace("−", "$-$").replace("<", "$<$").replace(">", "$>$")
        t.append(f"{lib} & {pct(d_.loc[-200, 'part_encours'], 0)} & {pct(d_.loc[-200, 'pp12_base'], 1)} & "
                 f"{nb(d_.loc[-200, 'multiplicateur_modele'], 2)} & {nb(d_.loc[200, 'multiplicateur_modele'], 2)} & "
                 f"{nb(d_.loc[-200, 'vie_base_mois'] / 12, 1)} \\\\\n")
    t.append("\\midrule\nApproche standard de Bâle & & & " + nb(port.loc[-200, "multiplicateur_bale"], 1) + " & "
             + nb(port.loc[200, "multiplicateur_bale"], 1) + " & \\\\\n\\bottomrule\n\\end{tabular}\n")
    (tab_dir / "irrbb.tex").write_text("".join(t), encoding="utf-8")

    lignes = ["% Généré par pipeline/07_chiffres_rapport.py : ne pas modifier à la main.\n"]
    lignes += [f"\\newcommand{{\\{n}}}{{{val}\\xspace}}   % {src}\n" for n, val, src in m]
    SORTIE.write_text("".join(lignes), encoding="utf-8")
    print(f"{len(m)} chiffres → {SORTIE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
