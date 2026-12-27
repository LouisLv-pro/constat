"""Lexique du sens (spec 31) : un mot de direction est un verbe ou un nom selon ce qui l'entoure.

Seuls les cas que la couverture rattache à `sens` depuis la relecture du lot 3 sont ici ; le reste
du contrôle de sens passe par les supports.
"""

import pytest

from constat import sens

SERIE_BAISSE = [
    {"mois": "2026-01", "ca": 420},
    {"mois": "2026-02", "ca": 400},
    {"mois": "2026-03", "ca": 388},
]
SERIE_HAUSSE = [
    {"mois": "2026-01", "ca": 300},
    {"mois": "2026-02", "ca": 350},
    {"mois": "2026-03", "ca": 420},
]


def test_un_verbe_suivi_de_de_et_d_une_quantite_reste_un_verbe():
    # Bug attrapé : « La marge baisse de 3 points » est lu comme le nom « baisse » (déterminant
    # deux mots avant, « de » derrière) : faux négatif sur la tournure la plus courante.
    constats = sens.controler("La marge baisse de 3 points.", SERIE_HAUSSE, [])

    assert [c["nature"] for c in constats] == ["direction"]


@pytest.mark.parametrize(
    "phrase",
    [
        # Déterminant juste devant, même suivi de « de » et d'une quantité.
        "Une baisse de 3 points pèse sur le trimestre.",
        # Adjectif entre le déterminant et le mot, complément derrière.
        "La forte baisse de TVA porte sur le trimestre.",
    ],
)
def test_un_nom_apres_un_determinant_reste_un_nom(phrase):
    # Bug attrapé : la règle du verbe suivi d'une quantité avale le nom (« la baisse de… »).
    assert sens.controler(phrase, SERIE_HAUSSE, []) == []


def test_croire_n_est_pas_croitre():
    # Bug attrapé : « croit » (croire) est pris pour « croît » (croître) : un faux constat de
    # direction sur « La direction croit à une reprise ».
    assert sens.controler("La direction croit à une reprise.", SERIE_BAISSE, []) == []
    assert len(sens.controler("Le CA croît.", SERIE_BAISSE, [])) == 1
    assert len(sens.controler("Le CA a crû.", SERIE_BAISSE, [])) == 1
