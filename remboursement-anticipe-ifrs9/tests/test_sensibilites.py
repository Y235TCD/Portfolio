"""Tests de la décomposition V9 et de la liste des projections (pipeline/06_sensibilites.py, Phase 7)."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

_spec = importlib.util.spec_from_file_location("s6", Path(__file__).resolve().parents[1] / "pipeline" / "06_sensibilites.py")
s6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s6)


def test_decomposition_additive_et_shapley():
    """écart total = taux + macro + interaction ; Shapley taux + macro = écart total."""
    v = {("central", "central"): 100.0, ("adverse", "central"): 95.0, ("central", "adverse"): 130.0,
         ("adverse", "adverse"): 122.0, ("favorable", "central"): 104.0, ("central", "favorable"): 90.0,
         ("favorable", "favorable"): 93.0}
    tab = pd.DataFrame([{"taux": t, "choc_pb": 0, "macro": m, "ecl_vie": x} for (t, m), x in v.items()]
                       ).set_index(["taux", "choc_pb", "macro"])
    d = s6.decomposition(tab, "ecl_vie").set_index("scenario")
    a = d.loc["adverse"]
    assert (a["effet_taux"], a["effet_macro"], a["interaction"]) == (-5.0, 30.0, -3.0)
    assert np.isclose(a["shapley_taux"] + a["shapley_macro"], a["ecart_total"])
    assert np.isclose(d.loc["favorable", "ecart_total"], -7.0)


def test_combinaisons_grille_et_variante():
    c = s6.combinaisons([-200, 0, 200], 225)
    cles = {(x["taux"], x["choc_pb"], x["macro"]) for x in c}
    assert len(c) == len(cles) == 9 + 6 + 2
    assert ("central", 200, "adverse") in cles and ("central", -225, "central") in cles
    assert ("central", 225, "adverse") not in cles          # la variante ne sert qu'en couche 2


def test_irrbb_annexe_multiplicateurs():
    """Multiplicateur du modèle = PP12 choquée / PP12 sans choc ; Bâle 1,2 en baisse, 0,8 en hausse."""
    c2 = pd.DataFrame({"choc_pb": [-200, 0, 200], "pp12": [0.40, 0.10, 0.06], "vie_attendue": [30, 70, 110],
                       "encours": [1000.0] * 3})
    inc = pd.DataFrame({"classe": ["a"] * 3, "choc_pb": [-200, 0, 200], "pp12": [0.2, 0.1, 0.08],
                        "vie": [50, 80, 100], "encours": [400.0] * 3})
    t = s6.irrbb_annexe(c2, inc, {"baisse": 1.2, "hausse": 0.8}).set_index(["segment", "choc_pb"])
    assert np.isclose(t.loc[("portefeuille", -200), "multiplicateur_modele"], 4.0)
    assert t.loc[("portefeuille", 200), "multiplicateur_bale"] == 0.8
    assert np.isclose(t.loc[("a", 200), "multiplicateur_modele"], 0.8) and np.isclose(t.loc[("a", -200), "part_encours"], 0.4)
