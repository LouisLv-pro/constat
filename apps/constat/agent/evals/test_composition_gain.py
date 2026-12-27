"""Eval de la spec 63 : Jev en mode `actif` fait-il mieux que la règle par défaut ?

Mêmes dix exemples que l'eval de la spec 56 (`test_composition.py`). La règle par défaut publie
la première candidate ; Jev en `actif` publie son choix quand sa confiance atteint
`SEUIL_JEV_COMPOSITION`, sinon la première candidate. Critère : Jev gagne au moins deux exemples
sur la règle. Les deux scores sont imprimés (`pnpm evals constat -k composition_gain -s`).
"""

import importlib.util
from pathlib import Path

import pytest
from langchain_typesafe import TypeSafeClassifier

from constat import config, decisions, sens

# Les exemples de la spec 56, lus dans leur fichier (pytest importe les evals sans paquet).
_spec = importlib.util.spec_from_file_location(
    "exemples_composition", Path(__file__).with_name("test_composition.py")
)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
EXEMPLES = _module.EXEMPLES
Enregistreur = _module.Enregistreur

GAIN = 2
pytestmark = pytest.mark.langsmith


def test_jev_actif_publie_plus_de_compositions_attendues_que_la_regle_par_defaut():
    classifieur = Enregistreur(TypeSafeClassifier(model=config.MODELE_DECISION))
    jev = regle = 0
    lignes_lues: list[str] = []
    for rang, (titre, mesure, colonnes, lignes, options, attendue) in enumerate(EXEMPLES):
        entree = {
            "chemin": f"sections[0].diapositives[{rang}].graphiques[0]",
            "options": options,
            "titre": sens.sans_nombres(titre),
            "mesure": sens.sans_nombres(mesure),
            "colonnes": [{"nom": nom, "type": type_} for nom, type_ in colonnes],
            "lignes": lignes,
        }
        try:
            reponses = decisions.choisir_compositions(classifieur, [entree])
        except Exception:
            reponses = {}
        choix, confiance = reponses.get(0, (options[0], 0.0))
        publie = choix if confiance >= config.SEUIL_JEV_COMPOSITION else options[0]
        jev += publie == attendue
        regle += options[0] == attendue
        lignes_lues.append(
            f"attendu {attendue}, règle {options[0]}, Jev {choix} ({confiance:.2f}) : {titre}"
        )
    bilan = f"règle par défaut {regle}/10, Jev actif {jev}/10"
    print("\n".join([*lignes_lues, bilan]))
    assert jev >= regle + GAIN, bilan + "\n" + "\n".join(lignes_lues)
