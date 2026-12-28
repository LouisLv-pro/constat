"""Spec 50, partie 2 coupée (décision 0011 proposée) : ce que le modèle voit ne change pas.

Tant que `config.MESURE_COMPILEE` est coupé, le schéma et la docstring de l'outil `interroger`
sont ceux d'avant la spec 50, au caractère près (figés ici), et la tête ne porte aucune dimension.
"""

import json

import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool

from constat import config
from constat.tools import creer_outils

SCHEMA_INTERROGER_AVANT_SPEC_50 = {
    "type": "function",
    "function": {
        "name": "interroger",
        "description": (
            "Exécute une requête SQL (DuckDB, lecture seule) sur les tables du contexte et\n"
            "l'enregistre comme analyse. À appeler avant de citer un nombre.\n\n"
            "- sql : un seul SELECT (ou WITH ... SELECT), 1 à 200 lignes.\n"
            "- id : kebab-case (ex. ventes-par-ville) ; un id pris est remplacé.\n"
            "- description : mesure, unité, périmètre."
        ),
        "parameters": {
            "properties": {
                "sql": {"type": "string"},
                "id": {"type": "string"},
                "description": {"type": "string"},
            },
            "required": ["sql", "id", "description"],
            "type": "object",
        },
    },
}


def test_coupee_le_schema_d_interroger_est_celui_d_avant_au_caractere_pres(tmp_path, monkeypatch):
    # Bug attrapé : la seconde définition de l'outil (avec `mesure`) fuit dans la version coupée,
    # ou `sql` devient facultatif, ou l'ordre des arguments change : le préfixe mis en cache
    # (spec 23) et le comportement du modèle changeraient sans décision.
    monkeypatch.setattr(config, "MESURE_COMPILEE", False)

    (interroger, *_) = creer_outils(tmp_path)

    rendu = json.dumps(convert_to_openai_tool(interroger), ensure_ascii=False)
    assert rendu == json.dumps(SCHEMA_INTERROGER_AVANT_SPEC_50, ensure_ascii=False)


@pytest.mark.parametrize("active", [False, True])
def test_les_deux_versions_d_interroger_gardent_le_meme_nom_et_cinq_outils(
    tmp_path, monkeypatch, active
):
    # Bug attrapé : la version active renommée (`interroger_mesure`) ou un outil de plus.
    monkeypatch.setattr(config, "MESURE_COMPILEE", active)

    assert [o.name for o in creer_outils(tmp_path)] == [
        "interroger",
        "relire",
        "afficher",
        "composer_support",
        "composer_tableau_de_bord",
        "memoriser",
        "enregistrer",
    ]
