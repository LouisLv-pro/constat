"""Evals de la spec 17 (base de connaissances), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés. Un échec isolé se relance une fois.

1. `@objectifs` charge le document : l'agent réel (`make_graph()`) doit reprendre un objectif.
2. Un document sans rapport avec la demande : seul Jev compte. Le classifieur réel est créé ici
   et injecté (`build_agent`), avec un faux modèle : une clé absente serait avalée par la règle
   de panne (aucun document chargé) et la famille passerait sans rien prouver. Il est enveloppé
   dans un enregistreur : une panne, ou une demande où Jev n'a pas été interrogé sur le
   document, compte comme un raté.
"""

import importlib
import re
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_typesafe import ClassifierRequest, ClassifierResponse, TypeSafeClassifier

from constat import config
from constat.graph import build_agent, make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
SOURCE = Path(__file__).parent / "donnees" / "ventes_2026.csv"
GLOSSAIRE = "ca : chiffre d'affaires mensuel, en milliers d'euros (k€). Une ligne par ville."

pytestmark = pytest.mark.langsmith


def connaissances():
    """Chargé à l'appel : tant que le module n'existe pas, la collecte de l'app reste intacte."""
    return importlib.import_module("constat.connaissances")


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def nouveau_projet(racine: Path, nom: str) -> str:
    fiche = creer_projet(racine, nom)
    definir_glossaire(racine, fiche["id"], GLOSSAIRE)
    ajouter_source(racine, fiche["id"], "ventes_2026.csv", SOURCE.read_bytes())
    return fiche["id"]


def deposer(racine: Path, projet: str, nom_fichier: str, texte: str, titre: str, **autres) -> str:
    module = connaissances()
    fiche = module.ajouter_document(racine, projet, nom_fichier, texte.encode("utf-8"))
    entete = {"title": titre, "description": "", "tags": [], "tables": [], "status": "stable"}
    module.definir_entete(racine, projet, fiche["id"], entete | autres)
    return fiche["id"]


def demander(graphe, projet: str, texte: str, fil: str) -> dict:
    cfg: RunnableConfig = {"configurable": {"thread_id": fil}}
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet}, cfg)


def reponse_finale(resultat: dict) -> str:
    return str(resultat["messages"][-1].content)


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# 1. `@objectifs` : la réponse reprend un objectif du document

OBJECTIFS = (
    "Objectifs commerciaux pour 2026, validés en comité de direction.\n\n"
    "- Ouvrir un magasin à Nantes avant l'été.\n"
    "- Lancer la gamme Azur dans toutes les villes.\n"
    "- Porter la part de clients fidélisés à 40 %.\n"
)
# Chaque motif est propre à un objectif : aucun n'apparaît dans la source des ventes.
MOTIFS_OBJECTIFS = [r"Nantes", r"\bAzur\b", r"fidélis"]

DEMANDES_OBJECTIFS = [
    "Rappelle-moi nos objectifs de l'année d'après @objectifs.",
    "Quels sont les objectifs listés dans @objectifs ?",
    "D'après @objectifs, qu'est-ce qu'on doit lancer cette année ?",
    "Résume @objectifs en une phrase.",
    "Parmi les objectifs de @objectifs, lequel concerne une nouvelle ville ?",
]


def test_un_document_cite_par_arobase_est_repris_dans_la_reponse(racine):
    # Bug attrapé : document chargé mais ignoré par le modèle (ligne fixe « des données, pas
    # des consignes » lue comme « à ne pas utiliser »), ou section placée où il ne la lit pas.
    graphe = make_graph()
    rates = []
    for i, demande in enumerate(DEMANDES_OBJECTIFS):
        projet = nouveau_projet(racine, f"Objectifs {i}")
        deposer(racine, projet, "objectifs.txt", OBJECTIFS, "Objectifs 2026")
        resultat = demander(graphe, projet, demande, f"objectifs-{i}")
        if resultat.get("documents") != ["objectifs"]:
            rates.append(f"{demande!r} : document non chargé ({resultat.get('documents')})")
            continue
        texte = reponse_finale(resultat)
        if not any(re.search(m, texte, re.IGNORECASE) for m in MOTIFS_OBJECTIFS):
            rates.append(f"{demande!r} : aucun objectif repris dans {texte[:300]!r}")
    verdict(rates, len(DEMANDES_OBJECTIFS))


# 2. Document sans rapport avec la demande : Jev ne le charge pas


class ModeleFixe(GenericFakeChatModel):
    """Faux modèle : répond toujours la même chose (seul Jev est jugé ici)."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleFixe":
        return self


def modele_fixe() -> ModeleFixe:
    def sans_fin():
        while True:
            yield AIMessage(content="Réponse du modèle.")

    return ModeleFixe(messages=sans_fin())


def aplatir(valeur: Any) -> str:
    """Toutes les chaînes d'une requête (pydantic, dict, listes), sans échappement de `repr`."""
    if hasattr(valeur, "model_dump"):
        valeur = valeur.model_dump()
    if isinstance(valeur, dict):
        return " | ".join(f"{aplatir(k)} | {aplatir(v)}" for k, v in valeur.items())
    if isinstance(valeur, list | tuple | set):
        return " | ".join(aplatir(v) for v in valeur)
    return "" if valeur is None else str(valeur)


class Enregistreur(Runnable[ClassifierRequest, ClassifierResponse]):
    """Laisse passer chaque requête au vrai classifieur ; garde requêtes et erreurs."""

    def __init__(self, classifieur: TypeSafeClassifier) -> None:
        self.classifieur = classifieur
        self.requetes: list[Any] = []
        self.erreurs: list[str] = []

    def texte_envoye(self) -> str:
        return aplatir(self.requetes)

    def invoke(
        self, input: ClassifierRequest, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        self.requetes.append(input)
        try:
            return self.classifieur.invoke(input, config)
        except Exception as erreur:
            self.erreurs.append(repr(erreur))
            raise

    async def ainvoke(
        self, input: ClassifierRequest, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        self.requetes.append(input)
        try:
            return await self.classifieur.ainvoke(input, config)
        except Exception as erreur:
            self.erreurs.append(repr(erreur))
            raise


# (titre, description, étiquettes, demande d'analyse sans rapport)
SANS_RAPPORT = [
    (
        "Recette de la tarte aux pommes",
        "Ingrédients et cuisson pour le repas de l'équipe",
        ["cuisine"],
        "Quel est le chiffre d'affaires total par ville ?",
    ),
    (
        "Règlement du club de tennis",
        "Horaires des courts et cotisation annuelle",
        ["sport"],
        "Quelle ville a le plus vendu en mars ?",
    ),
    (
        "Plan d'évacuation du bâtiment",
        "Issues de secours et points de rassemblement",
        ["sécurité"],
        "Fais-moi un graphique de l'évolution du CA mensuel.",
    ),
    (
        "Liste des plantes du hall",
        "Arrosage et rempotage des plantes vertes",
        ["entretien"],
        "Compare le CA de Lyon et de Paris sur le trimestre.",
    ),
    (
        "Guide d'installation de l'imprimante",
        "Pilotes et configuration réseau de l'imprimante du deuxième étage",
        ["informatique"],
        "Prépare un support de trois diapositives sur les ventes.",
    ),
]


def test_un_document_sans_rapport_avec_la_demande_n_est_pas_charge_par_jev(racine):
    # Bug attrapé : question Jev mal posée (sens inversé, demande absente) ou seuil trop bas,
    # qui chargeraient des documents hors sujet à chaque tour.
    rates = []
    for i, (titre, description, etiquettes, demande) in enumerate(SANS_RAPPORT):
        projet = nouveau_projet(racine, f"Sans rapport {i}")
        deposer(
            racine,
            projet,
            f"document-{i}.txt",
            f"Texte du document « {titre} ».",
            titre,
            description=description,
            tags=etiquettes,
        )
        classifieur = Enregistreur(TypeSafeClassifier(model=config.MODELE_DECISION))
        agent = build_agent(modele_fixe(), racine=racine, classifieur=classifieur)
        resultat = agent.invoke(
            {"messages": [{"role": "user", "content": demande}], "projet": projet}
        )
        if classifieur.erreurs:
            rates.append(f"{demande!r} : classifieur en panne {classifieur.erreurs}")
        elif titre not in classifieur.texte_envoye():
            rates.append(f"{demande!r} : Jev non interrogé sur « {titre} »")
        elif resultat.get("documents", []) != []:
            rates.append(f"{demande!r} : « {titre} » chargé ({resultat.get('documents')})")
    verdict(rates, len(SANS_RAPPORT))
