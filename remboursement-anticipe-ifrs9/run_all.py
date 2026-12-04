# Modifications (refonte, 28/11/2026) :
#   - chemins : 2_notebooks -> notebooks, 3_resultats/journal -> outputs/journal, 1_donnees/brut -> data/raw ;
#   - annexes A3, A5, A7, A8, A9 retirées du plan (archivées dans _archive/annexes/) ;
#   - docstring : 14 notebooks au parcours principal (et non 9) ; variables d'environnement ECL_DATA, ECL_END_OBS.
#   - étapes de pipeline (scripts de pipeline/) exécutées après les tests et avant les notebooks ; option --sans-pipeline.
#   - 29/11/2026 : étapes S4 (modèles), S4b (facteurs du RA), S5 (ECL), S5b (robustesse), S6 (couche 2, décomposition V9) et S7 (chiffres du rapport) ajoutées.
#   - 04/12/2026 : les notebooks absents du dépôt sont ignorés (la version publiée ne contient pas les anciens notebooks).
#   - 04/12/2026 : étape S4c (moment du défaut et solde au défaut) ; S6 passe avant S5b, qui lit ses sorties.
"""Relance toute la chaîne en une commande, dans l'ordre de l'histoire.

    python run_all.py                    # tests, étapes de pipeline/, puis les 14 notebooks du parcours principal
    python run_all.py --annexes          # idem, puis les annexes (challengers, compléments)
    python run_all.py --depuis 06        # reprend à partir du notebook 06
    python run_all.py --seulement 05 06  # ne relance que ces notebooks
    python run_all.py --liste            # affiche le plan sans rien exécuter

Nouvelle base : la déposer dans data/raw/ (ou ECL_DATA=/chemin/fichier.csv),
fixer le dernier mois observé (ECL_END_OBS=AAAAMM), puis relancer cette commande.

Les notebooks sont exécutés « en place » : leurs sorties, les figures (outputs/figures)
et les modèles (outputs/modeles) sont mis à jour. Un journal horodaté est écrit dans
outputs/journal/.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NB = ROOT / "notebooks"

# (code, chemin, question traitée, durée indicative en minutes)
# Étapes de pipeline/ : calculs exécutés avant les notebooks (code, script, rôle).
PIPELINE = [
    ("S1", "01_scenarios.py", "générateur de scénarios IFRS 9 (BVAR, quadrature, 1 000 trajectoires)"),
    ("S2", "02_validation_scenarios.py", "validation des scénarios (chocs, backtest, challengers, sensibilités)"),
    ("S3", "03_etude_taux.py", "étude des régimes de taux (cycles, Markov, position du portefeuille)"),
    ("S4", "04_modeles.py", "modèles RA et défaut, validation 2010–2019 → 2020–2025, modèle livré"),
    ("S4b", "04b_facteurs_ra.py", "Facteurs de risque de crédit du RA lus en PP12 sur des prêts types"),
    ("S4c", "04c_date_defaut.py", "Moment du défaut (âge du prêt) et solde au défaut (EAD du moteur)"),
    ("S5", "05_ecl.py", "ECL IFRS 9 avec RA : 3 scénarios pondérés, staging, pont, contrôle Monte-Carlo"),
    ("S6", "06_sensibilites.py", "Couche 2 (chocs de taux ±200 pb) et décomposition V9 taux × macro"),
    ("S5b", "05b_robustesse.py", "Comparaison à un RA constant (CPR historique), sensibilités LGD, chômage et EAD"),
    ("S7", "07_chiffres_rapport.py", "Chiffres et tableaux du rapport LaTeX, lus dans les sorties"),
]

PARCOURS = [
    ("01", "1_portefeuille/01_qualite_donnees.ipynb", "Q1 · la base est-elle fiable ?", 1),
    ("02", "1_portefeuille/02_portefeuille_generations.ipynb", "Q1.1 · qui sont nos clients, par génération ?", 1),
    ("03", "1_portefeuille/03_cible_ra_defaut.ipynb", "Q2.1 · quand partent-ils ? (RA vs défaut, risques concurrents)", 1),
    ("04", "1_portefeuille/04_analyse_bivariee.ipynb", "Q1.1/Q3 · quelles variables séparent ceux qui partent ?", 1),
    ("05", "2_taux/05_taux_spread_courbe_S.ipynb", "Q1.2/Q2.2 · taux de marché, spread, courbe en S", 1),
    ("05b", "2_taux/05b_courbes_reference_spread_generation.ipynb", "Q2.2 · courbe de référence (PMMS vs Trésor), spread par génération", 3),
    ("06", "3_credit/06_modele_ra_taux_x_credit.ipynb", "Q2/Q3/Q4.1 · modèle principal du RA (taux × crédit)", 3),
    ("06b", "3_credit/06b_evenements_credit_restructurations.ipynb", "Q3 · événements de crédit, restructurations", 1),
    ("07", "3_credit/07_proba_ra_1an_segmentation.ipynb", "OBJECTIF · probabilité de RA à 1 an, Q4.1 segmentation", 4),
    ("07b", "3_credit/07b_rigueur_inference.ipynb", "Rigueur : erreurs-types 2D, segmentation hors période, IC, courbe", 6),
    ("07c", "3_credit/07c_ruptures_structurelles.ipynb", "Rigueur : ruptures structurelles (Bai-Perron, Chow), fenêtre d'estimation", 3),
    ("08", "4_composite_ifrs9/08_modele_defaut_spread.ipynb", "Q4.2 · le spread dans le modèle de défaut", 3),
    ("09", "4_composite_ifrs9/09_ecl_ifrs9_avec_ra.ipynb", "Q4.3 · ECL IFRS 9 avec et sans RA", 2),
    ("10", "4_composite_ifrs9/10_robustesse_ecl.ipynb", "Q4.3 · robustesse et incertitude de l'ECL", 40),
]
ANNEXES = [
    ("A1", "annexes/A1_delais_marche_prix_etats.ipynb", "justification des délais de marché", 7),
    ("A2", "annexes/A2_cox_fine_gray.ipynb", "challenger : Cox et Fine-Gray (R)", 1),
    ("A4", "annexes/A4_ml_challengers.ipynb", "challenger : machine learning", 6),
    ("A6", "annexes/A6_stabilite_glissante.ipynb", "complément : stabilité en fenêtres glissantes", 1),
]


def executer(chemin: Path, journal) -> bool:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    cmd = [sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace",
           "--ExecutePreprocessor.timeout=-1", str(chemin)]
    out = subprocess.run(cmd, cwd=chemin.parent, env=env, capture_output=True, text=True)
    journal.write(out.stdout + out.stderr + "\n")
    if out.returncode != 0:
        print("    ÉCHEC — dernières lignes :")
        print("    " + "\n    ".join((out.stderr or out.stdout).strip().splitlines()[-12:]))
    return out.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--annexes", action="store_true", help="exécuter aussi les annexes")
    ap.add_argument("--depuis", help="code du premier notebook à exécuter (ex. 06 ou A2)")
    ap.add_argument("--seulement", nargs="+", help="codes des notebooks à exécuter")
    ap.add_argument("--sans-tests", action="store_true", help="ne pas lancer pytest avant")
    ap.add_argument("--sans-pipeline", action="store_true", help="ne pas relancer les étapes de pipeline/")
    ap.add_argument("--liste", action="store_true", help="afficher le plan sans exécuter")
    a = ap.parse_args()

    plan = PARCOURS + (ANNEXES if a.annexes or (a.seulement and any(c.startswith("A") for c in a.seulement)) else [])
    if a.depuis:
        codes = [c for c, *_ in plan]
        if a.depuis not in codes:
            ap.error(f"code inconnu : {a.depuis} (codes : {', '.join(codes)})")
        plan = plan[codes.index(a.depuis):]
    if a.seulement:
        plan = [x for x in plan if x[0] in a.seulement]
    absents = [x for x in plan if not (NB / x[1]).exists()]
    plan = [x for x in plan if (NB / x[1]).exists()]
    if absents:
        print(f"{len(absents)} notebooks absents du dépôt, ignorés (version publiée : tests et pipeline seulement).")

    print(f"Plan : {len(plan)} notebooks, environ {sum(x[3] for x in plan)} min")
    for code, chemin, question, minutes in plan:
        print(f"  {code}  {question:<62} ~{minutes} min")
    if a.liste:
        return 0

    jdir = ROOT / "outputs" / "journal"
    jdir.mkdir(parents=True, exist_ok=True)
    jpath = jdir / f"run_{datetime.now():%Y%m%d_%H%M%S}.log"
    with open(jpath, "w") as journal:
        if not a.sans_tests:
            print("\nTests automatiques…")
            env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
            t = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"],
                               cwd=ROOT, env=env, capture_output=True, text=True)
            journal.write(t.stdout + t.stderr)
            print("  " + (t.stdout.strip().splitlines() or ["?"])[-1])
            if t.returncode != 0:
                print(f"Tests en échec : arrêt. Détail dans {jpath}")
                return 1
        if not a.sans_pipeline and not a.liste:
            env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
            for code, script, role in PIPELINE:
                print(f"\n[{code}] {role}")
                t = subprocess.run([sys.executable, str(ROOT / "pipeline" / script)], cwd=ROOT, env=env,
                                   capture_output=True, text=True)
                journal.write(t.stdout + t.stderr + "\n")
                if t.returncode != 0:
                    print("    ÉCHEC — dernières lignes :\n    " + "\n    ".join(t.stderr.strip().splitlines()[-12:]))
                    return 1
                print("    " + (t.stdout.strip().splitlines() or ["ok"])[-1])
        for code, chemin, question, _ in plan:
            debut = time.time()
            print(f"\n[{code}] {question}")
            if not executer(NB / chemin, journal):
                print(f"\nArrêt sur {code}. Journal complet : {jpath}")
                print(f"Pour reprendre après correction : python run_all.py --depuis {code}")
                return 1
            print(f"    ok ({(time.time() - debut) / 60:.1f} min)")
    print(f"\nChaîne complète exécutée. Journal : {jpath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
