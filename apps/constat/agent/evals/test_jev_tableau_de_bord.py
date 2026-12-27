"""Evals de la spec 112 (Jev et les tableaux de bord), avec le vrai Jev : `pnpm evals constat`.

Seuils de la spec :
- la forme d'une vignette : dix titres avec leurs colonnes, 8 sur 10, et au moins autant que la règle
  seule (le premier candidat). En dessous, les vignettes reviennent à la règle ;
- la trame : dix demandes, 8 sur 10. Atteint, passer `CONSTAT_JEV_TRAME` à `actif`.

Seul Jev est réel : aucun appel à un modèle de langage. La forme est demandée par
`decisions.choisir_compositions`, comme dans `test_composition.py`, avec les options que la règle déclare
pour ces colonnes (relevées le 2026-12-26). La trame passe par l'agent, en `ombre`, avec un faux modèle :
sa réponse se lit dans `decisions_du_tour`. Une panne compte comme un raté (sans clé, tout est raté).
Un échec isolé se relance une fois.
"""

import importlib
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_typesafe import ClassifierRequest, ClassifierResponse, TypeSafeClassifier

from constat import config, decisions, sens
from constat.graph import build_agent
from constat.projets import ajouter_source, creer_projet

SEUIL = 8
pytestmark = pytest.mark.langsmith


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


# --- La forme d'une vignette ------------------------------------------------------------------------------

Colonnes = list[tuple[str, str]]
MOIS_CA: Colonnes = [("mois", "date"), ("ca", "nombre")]
VILLE_CA: Colonnes = [("ville", "texte"), ("ca", "nombre")]
CANAL_CA: Colonnes = [("canal", "texte"), ("ca", "nombre")]
MOIS_CANAL: Colonnes = [("mois", "date"), ("canal", "texte"), ("ca", "nombre")]
VILLE_PRODUIT: Colonnes = [("ville", "texte"), ("produit", "texte"), ("ca", "nombre")]

PEU_DE_MOIS = ["courbe", "barres", "kpi_tendance"]
UN_TEXTE = ["barres", "barres_classees", "anneau"]
PAR_MODALITE = ["courbe", "barres_empilees", "carte_chaleur", "petits_multiples"]
DEUX_TEXTES = ["barres_groupees", "barres_empilees", "carte_chaleur"]

# (titre, colonnes, lignes, options dans l'ordre de la règle, attendue). Un titre de vignette nomme la
# mesure, il ne conclut pas : c'est sa tournure qui dit la forme.
VIGNETTES: list[tuple[str, Colonnes, int, list[str], str]] = [
    ("Évolution du CA par mois", MOIS_CA, 6, PEU_DE_MOIS, "courbe"),
    ("CA des trois derniers mois, comparés entre eux", MOIS_CA, 3, PEU_DE_MOIS, "barres"),
    ("CA du dernier mois et sa tendance", MOIS_CA, 6, PEU_DE_MOIS, "kpi_tendance"),
    ("Classement des villes par CA", VILLE_CA, 9, UN_TEXTE, "barres_classees"),
    ("Répartition du CA entre les canaux", CANAL_CA, 3, UN_TEXTE, "anneau"),
    ("Part de chaque canal dans le CA total", CANAL_CA, 4, UN_TEXTE, "anneau"),
    ("Évolution du CA de chaque canal", MOIS_CANAL, 36, PAR_MODALITE, "courbe"),
    ("CA mensuel total, décomposé par canal", MOIS_CANAL, 36, PAR_MODALITE, "barres_empilees"),
    ("CA des produits, côte à côte dans chaque ville", VILLE_PRODUIT, 9, DEUX_TEXTES, "barres_groupees"),
    ("Croisement des villes et des produits, par intensité de CA", VILLE_PRODUIT, 48, DEUX_TEXTES, "carte_chaleur"),
]  # fmt: skip


def test_jev_choisit_la_forme_attendue_mieux_que_la_regle_pour_8_vignettes_sur_10() -> None:
    # Bug attrapé : une question écrite pour les titres-constats d'un support, que Jev lit mal sur un
    # titre qui ne fait que nommer la mesure ; la règle seule ferait alors aussi bien, sans attendre.
    assert len(VIGNETTES) == 10
    classifieur = Enregistreur(TypeSafeClassifier(model=config.MODELE_DECISION))
    entrees = [
        {
            "chemin": f"onglets[0].vignettes[{rang}]",
            "options": options,
            "titre": sens.sans_nombres(titre),
            "mesure": "CA",
            "colonnes": [{"nom": nom, "type": type_} for nom, type_ in colonnes],
            "lignes": lignes,
        }
        for rang, (titre, colonnes, lignes, options, _) in enumerate(VIGNETTES)
    ]
    # Les vignettes d'un tableau partent ensemble : l'eval aussi.
    reponses = decisions.choisir_compositions(classifieur, entrees)

    rates: list[str] = []
    for rang, (titre, _, _, options, attendue) in enumerate(VIGNETTES):
        assert attendue in options
        choisie, confiance = reponses.get(rang, ("aucune réponse", 0.0))
        # Sous le seuil, c'est la règle qui dessine.
        dessinee = choisie if confiance >= config.SEUIL_JEV_COMPOSITION else options[0]
        if dessinee != attendue:
            rates.append(
                f"{titre!r} : {dessinee} (Jev : {choisie}, {confiance:.2f}), attendu {attendue}"
            )
    regle = sum(options[0] == attendue for _, _, _, options, attendue in VIGNETTES)
    reussis = len(VIGNETTES) - len(rates)
    bilan = "\n".join(
        [f"forme : Jev {reussis}/10, règle seule {regle}/10", *classifieur.erreurs, *rates]
    )
    print(bilan)
    assert reussis >= max(SEUIL, regle), bilan


# --- La trame de la demande ---------------------------------------------------------------------------------

AUCUNE = "aucune"
# La demande, puis les trames acceptées, par leur nom. Aucune demande ne nomme une trame.
DEMANDES: list[tuple[str, frozenset[str]]] = [
    (
        "Fais-moi un tableau de bord pour voir si chaque ville tient son objectif de CA.",
        frozenset({"Réalisé et objectif", "Écarts à l'objectif"}),
    ),
    (
        "Un tableau de bord qui classe les produits du plus vendu au moins vendu.",
        frozenset({"Palmarès", "Premiers et derniers"}),
    ),
    (
        "Je veux un tableau de bord pour suivre le CA et la marge mois après mois.",
        frozenset({"Suivi mensuel"}),
    ),
    (
        "Prépare un dashboard qui compare chaque mois au même mois de l'an dernier.",
        frozenset({"Année contre année"}),
    ),
    (
        "Un tableau de bord sur la part de chaque canal dans le CA total.",
        frozenset({"Répartition", "Concentration"}),
    ),
    (
        "Un tableau de bord d'une seule page, l'essentiel pour le comité de direction.",
        frozenset({"Synthèse sur une page", "Revue de direction", "Chiffres clés"}),
    ),
    (
        "Un tableau de bord pour comprendre d'où vient la baisse du CA entre mars et avril.",
        frozenset({"Explication d'un écart"}),
    ),
    (
        "Un tableau de bord qui montre quels mois sont toujours forts et lesquels sont creux.",
        frozenset({"Saisonnalité"}),
    ),
    (
        "Un tableau de bord du CA semaine après semaine, pour la réunion du lundi.",
        frozenset({"Suivi hebdomadaire"}),
    ),
    (
        "Un tableau de bord avec seulement la liste des lignes du fichier, sans graphique.",
        frozenset({AUCUNE}),
    ),
]


def source() -> bytes:
    """Deux ans, une ligne par semaine, ville, produit et canal : de quoi permettre ces trames."""
    lignes = ["date,ville,produit,canal,ca,marge,objectif"]
    for semaine in range(104):
        annee, rang = 2025 + semaine // 52, semaine % 52
        jour = f"{annee}-{rang // 4 % 12 + 1:02d}-{rang % 4 * 7 + 1:02d}"
        for i, ville in enumerate(("Lyon", "Paris", "Lille")):
            for j, produit in enumerate(("Chaise", "Table")):
                for k, canal in enumerate(("Boutique", "Internet")):
                    ca = 1000 + 7 * semaine + 310 * i + 170 * j + 90 * k
                    lignes.append(
                        f"{jour},{ville},{produit},{canal},{ca},{ca * 3 // 10},{ca + 40 - 9 * j}"
                    )
    return ("\n".join(lignes) + "\n").encode("utf-8")


def test_jev_reconnait_la_trame_attendue_pour_8_demandes_sur_10(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : `actif` retenu alors que Jev confond un suivi et une comparaison, ou impose
    # une trame à une demande qui n'en veut pas.
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "JEV_TRAME", "ombre")
    assert len(DEMANDES) == 10
    projet = creer_projet(tmp_path, "Essai")["id"]
    ajouter_source(tmp_path, projet, "ventes.csv", source())
    catalogue = importlib.import_module("constat.trames").catalogue(tmp_path, projet)
    noms = {x["id"]: x["nom"] for x in catalogue["trames"]}
    permises = {x["nom"] for x in catalogue["trames"] if x["possible"]} | {AUCUNE}
    classifieur = Enregistreur(TypeSafeClassifier(model=config.MODELE_DECISION))

    rates: list[str] = []
    for demande, attendues in DEMANDES:
        assert attendues & permises, f"{demande!r} : aucune trame attendue n'est permise ici"
        modele = GenericFakeChatModel(messages=iter([AIMessage(content="Entendu.")]))
        etat = build_agent(modele, racine=tmp_path, classifieur=classifieur).invoke(
            {"messages": [HumanMessage(content=demande)], "projet": projet}
        )
        lue = (etat.get("decisions_du_tour") or {}).get("trame") or {}
        reponse = lue.get("reponse")
        if noms.get(reponse, reponse) not in attendues:
            confiance = lue.get("probabilite")
            rates.append(f"{demande!r} : {reponse} ({confiance}), attendu {sorted(attendues)}")
    reussis = len(DEMANDES) - len(rates)
    bilan = "\n".join([f"trame : {reussis}/10", *classifieur.erreurs, *rates])
    print(bilan)
    assert reussis >= SEUIL, bilan
