"""Eval de la spec 56 (composition d'un graphique par Jev), avec le vrai Jev : `pnpm evals constat`.

Seuil de la spec : 8 exemples sur 10. Dix couples (titre en français, forme du tableau) dont la
composition attendue est écrite à la main ; les options sont celles que la règle de la spec 55
déclare valides pour cette forme (hors `tableau`). Un échec isolé se relance une fois.

Seul Jev est réel ici. Il est interrogé par `decisions.choisir_compositions`, avec ce que
`supports` lui envoie (titre sans ses nombres, mesure, colonnes et types, nombre de lignes), et
non par `composer` : en mode `ombre` (défaut), la composition publiée est celle de la règle et
l'eval ne mesurerait pas Jev. Le classifieur est créé dans le test et enveloppé dans un
enregistreur : une panne compte comme un raté (sans clé, chaque exemple est raté).
"""

from typing import Any

import pytest
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_typesafe import ClassifierRequest, ClassifierResponse, TypeSafeClassifier

from constat import config, decisions, sens

SEUIL = 8
pytestmark = pytest.mark.langsmith

SERIE = ["courbe", "barres"]  # une date, un nombre
PAR_MODALITE = ["courbe", "barres_empilees"]  # une date, un texte, un nombre
DEUX_TEXTES = ["barres_groupees", "barres_empilees"]  # deux textes, un nombre

# (titre, mesure, colonnes `(nom, type)`, lignes, options dans l'ordre de la règle, attendue)
EXEMPLES: list[tuple[str, str, list[tuple[str, str]], int, list[str], str]] = [
    (
        "Le chiffre d'affaires progresse depuis janvier",
        "CA",
        [("mois", "date"), ("ca", "nombre")],
        9,
        SERIE,
        "courbe",
    ),
    (
        "Mars est le meilleur mois du trimestre",
        "CA",
        [("mois", "date"), ("ca", "nombre")],
        3,
        SERIE,
        "barres",
    ),
    (
        "Les ventes reculent mois après mois depuis l'été 2025",
        "Ventes",
        [("mois", "date"), ("ventes", "nombre")],
        12,
        SERIE,
        "courbe",
    ),
    (
        "Juillet concentre le plus de commandes de l'année",
        "Commandes",
        [("mois", "date"), ("commandes", "nombre")],
        12,
        SERIE,
        "barres",
    ),
    (
        "Le taux de désabonnement remonte depuis deux trimestres",
        "Désabonnement",
        [("trimestre", "date"), ("taux_churn", "nombre")],
        8,
        SERIE,
        "courbe",
    ),
    (
        "Le deuxième trimestre devance nettement les trois autres",
        "CA",
        [("trimestre", "date"), ("ca", "nombre")],
        4,
        SERIE,
        "barres",
    ),
    (
        "Lyon rattrape Paris au fil des mois",
        "CA",
        [("mois", "date"), ("ville", "texte"), ("ca", "nombre")],
        18,
        PAR_MODALITE,
        "courbe",
    ),
    (
        "La vente en ligne pèse 40 % du total des ventes de chaque mois",
        "Ventes",
        [("mois", "date"), ("canal", "texte"), ("ventes", "nombre")],
        24,
        PAR_MODALITE,
        "barres_empilees",
    ),
    (
        "Les vélos se vendent mieux que les trottinettes dans chaque région",
        "Ventes",
        [("region", "texte"), ("produit", "texte"), ("ventes", "nombre")],
        10,
        DEUX_TEXTES,
        "barres_groupees",
    ),
    (
        "Dans chaque région, trois gammes se partagent le chiffre d'affaires",
        "CA",
        [("region", "texte"), ("gamme", "texte"), ("ca", "nombre")],
        15,
        DEUX_TEXTES,
        "barres_empilees",
    ),
]


class Enregistreur(Runnable[ClassifierRequest, ClassifierResponse]):
    """Laisse passer chaque requête au vrai classifieur et garde ses erreurs."""

    def __init__(self, classifieur: TypeSafeClassifier) -> None:
        self.classifieur = classifieur
        self.erreurs: list[str] = []

    def invoke(
        self, input: ClassifierRequest, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        try:
            return self.classifieur.invoke(input, config)
        except Exception as erreur:
            self.erreurs.append(repr(erreur))
            raise


def test_jev_choisit_la_composition_attendue_pour_8_titres_sur_10():
    assert len(EXEMPLES) == 10
    classifieur = Enregistreur(TypeSafeClassifier(model=config.MODELE_DECISION))
    rates: list[str] = []
    for rang, (titre, mesure, colonnes, lignes, options, attendue) in enumerate(EXEMPLES):
        assert attendue in options
        entree = {
            "chemin": f"sections[0].diapositives[{rang}].graphiques[0]",
            "options": options,
            "titre": sens.sans_nombres(titre),
            "mesure": sens.sans_nombres(mesure),
            "colonnes": [{"nom": nom, "type": type_} for nom, type_ in colonnes],
            "lignes": lignes,
        }
        erreurs = len(classifieur.erreurs)
        reponses = decisions.choisir_compositions(classifieur, [entree])
        if len(classifieur.erreurs) > erreurs:
            rates.append(f"{titre!r} : classifieur en panne ({classifieur.erreurs[-1]})")
        elif 0 not in reponses:
            rates.append(f"{titre!r} : aucune réponse lisible")
        elif reponses[0][0] != attendue:
            choix, confiance = reponses[0]
            rates.append(f"{titre!r} : {choix} (confiance {confiance:.2f}), attendu {attendue}")
    reussis = len(EXEMPLES) - len(rates)
    assert reussis >= SEUIL, f"{reussis}/10 (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)
