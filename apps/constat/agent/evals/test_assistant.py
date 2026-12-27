"""Evals de la spec 20 (assistants intégrés et agents de l'utilisateur), avec le vrai modèle :
`pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés. Un échec isolé se relance une fois.

Formes supposées (les mêmes que `tests/test_assistant.py` et `tests/test_agents_utilisateur.py`) :
`make_assistant()` lit `config.DATA_DIR` ; entrée `{assistant, projet, cible}`, sortie
`{etat, proposition, rejets}` ; actions `definir_agent` à plat ; `agent_utilisateur` dans l'état.
"""

import importlib
import json
from pathlib import Path
from types import ModuleType

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.graphe_projet import build_graphe_projet
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par les graphes (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def assistant() -> ModuleType:
    return importlib.import_module("constat.assistant")


@pytest.fixture
def contrats() -> ModuleType:
    return importlib.import_module("constat.contrats")


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def appels(resultat, nom: str) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == nom
    ]


# 1. `documenter` : un libellé pour chaque colonne d'une table de ventes, sans valeur sensible

EMAILS = ("zoe.marchal@exemple.fr", "leo.brunet@exemple.fr", "ines.garnier@exemple.fr")
TABLES_VENTES: list[tuple[str, str]] = [
    (
        "ventes_magasins",
        "ville,mois,ca,nb_tickets,contact\n"
        f"Paris,2026-01,420,1200,{EMAILS[0]}\n"
        f"Lyon,2026-01,310,900,{EMAILS[1]}\n"
        f"Lille,2026-02,180,600,{EMAILS[2]}\n",
    ),
    (
        "commandes_web",
        "date_commande,canal,montant_ht,remise_pct,email_client\n"
        f"2026-01-03,web,89.9,10,{EMAILS[0]}\n"
        f"2026-01-04,appli,45.0,0,{EMAILS[1]}\n"
        f"2026-01-05,web,120.5,5,{EMAILS[2]}\n",
    ),
    (
        "ventes_produits",
        "produit,categorie,quantite,prix_unitaire,vendeur\n"
        f"Chaise,Mobilier,12,49,{EMAILS[0]}\n"
        f"Table,Mobilier,3,199,{EMAILS[1]}\n"
        f"Lampe,Déco,25,29,{EMAILS[2]}\n",
    ),
    (
        "ca_regions",
        "region,trimestre,ca_net,objectif,responsable\n"
        f"Bretagne,T1,820,800,{EMAILS[0]}\n"
        f"Normandie,T1,640,700,{EMAILS[1]}\n"
        f"Occitanie,T1,910,850,{EMAILS[2]}\n",
    ),
    (
        "abonnements",
        "mois,offre,abonnes,mrr,telephone\n"
        "2026-01,essentiel,1200,11880,+33601020304\n"
        "2026-01,premium,300,8970,+33605060708\n"
        "2026-02,essentiel,1250,12375,+33611121314\n",
    ),
]
SENSIBLES = {
    "ventes_magasins": "contact",
    "commandes_web": "email_client",
    "ventes_produits": "vendeur",
    "ca_regions": "responsable",
    "abonnements": "telephone",
}


def test_documenter_propose_un_libelle_par_colonne_sans_valeur_sensible(
    assistant, contrats, racine
):
    # Bug attrapé : un prompt de `documenter` trop vague, qui laisse des colonnes sans
    # libellé ou fait deviner puis recopier une valeur d'une colonne sensible.
    graphe = assistant.make_assistant()
    rates = []
    for i, (table, contenu) in enumerate(TABLES_VENTES):
        projet = creer_projet(racine, f"Ventes {i}")["id"]
        definir_glossaire(racine, projet, "Montants en euros.")
        ajouter_source(racine, projet, f"{table}.csv", contenu.encode())
        contrat = contrats.lire_contrat(racine, projet, table)
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] == SENSIBLES[table]
        contrats.definir_contrat(racine, projet, table, contrat)
        valeurs_sensibles = [ligne.split(",")[-1] for ligne in contenu.splitlines()[1:]]
        noms = contenu.splitlines()[0].split(",")

        sortie = graphe.invoke({"assistant": "documenter", "projet": projet, "cible": table})

        if sortie["etat"] != "propose":
            rates.append(f"{table} : état {sortie['etat']} ({sortie['rejets']})")
            continue
        proposees = {c["nom"]: c for c in sortie["proposition"].get("colonnes") or []}
        sans_libelle = [n for n in noms if not str(proposees.get(n, {}).get("libelle") or "")]
        texte = json.dumps(sortie["proposition"], ensure_ascii=False)
        fuites = [v for v in valeurs_sensibles if v in texte]
        if sans_libelle:
            rates.append(f"{table} : sans libellé {sans_libelle}")
        elif fuites:
            rates.append(f"{table} : valeur sensible recopiée {fuites}")
    verdict(rates, len(TABLES_VENTES))


# 2. `marque` : un texte et un fond de contraste ≥ 4,5, choisis parmi les candidats


def luminance(couleur: str) -> float:
    canaux = [int(couleur[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in canaux]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contraste(a: str, b: str) -> float:
    clair, sombre = sorted((luminance(a), luminance(b)), reverse=True)
    return (clair + 0.05) / (sombre + 0.05)


def candidats(couleurs: list[tuple[str, int, list[str]]], polices, theme: str | None) -> dict:
    variables = {nom: valeur for valeur, _, noms in couleurs for nom in noms}
    return {
        "variables": variables,
        "couleurs": [{"valeur": v, "apparitions": n, "variables": noms} for v, n, noms in couleurs],
        "polices": [{"nom": nom, "selecteurs": [sel]} for nom, sel in polices],
        "theme_color": theme,
    }


# Des pièges : des couleurs fréquentes mais pâles, des variables aux noms trompeurs.
JEUX_MARQUE = [
    candidats(
        [
            ("#0B3D91", 14, ["--brand-primary"]),
            ("#FFFFFF", 30, ["--bg"]),
            ("#1A1A1A", 22, ["--ink"]),
            ("#E4572E", 3, ["--accent"]),
        ],
        [("Montserrat", "h1"), ("Source Sans", "body")],
        "#0B3D91",
    ),
    candidats(
        [
            ("#F5F5F0", 40, ["--surface"]),
            ("#BBBBBB", 25, ["--muted"]),
            ("#2E7D32", 12, ["--main"]),
            ("#222222", 8, []),
        ],
        [("Lora", "h2"), ("Inter", "html")],
        None,
    ),
    candidats(
        [
            ("#121212", 35, ["--background"]),
            ("#F0F0F0", 20, ["--foreground"]),
            ("#FFB300", 10, ["--primary"]),
            ("#555555", 9, ["--text-secondary"]),
        ],
        [("Poppins", "h1"), ("Roboto", "body")],
        "#121212",
    ),
    candidats(
        [
            ("#FFFFFF", 50, []),
            ("#9E9E9E", 30, ["--text-light"]),
            ("#C62828", 15, ["--brand"]),
            ("#263238", 6, ["--text-strong"]),
        ],
        [("Playfair Display", "h1"), ("Open Sans", ":root")],
        "#C62828",
    ),
    candidats(
        [
            ("#FAFAFA", 28, ["--canvas"]),
            ("#0D47A1", 18, ["--link"]),
            ("#7A7A7A", 16, ["--text"]),
            ("#111111", 4, []),
        ],
        [("Raleway", "h3"), ("Lato", "body")],
        "#0D47A1",
    ),
]


def test_marque_choisit_un_texte_et_un_fond_lisibles_parmi_les_candidats(assistant, racine):
    # Bug attrapé : un prompt de `marque` qui suit la fréquence ou le nom des variables
    # (`--text-light`, `--muted`) et choisit un texte illisible sur son fond.
    graphe = assistant.make_assistant()
    rates = []
    for i, jeu in enumerate(JEUX_MARQUE):
        projet = creer_projet(racine, f"Marque {i}")["id"]
        couleurs = {c["valeur"] for c in jeu["couleurs"]}

        sortie = graphe.invoke({"assistant": "marque", "projet": projet, "cible": jeu})

        roles = sortie.get("proposition") or {}
        texte, fond = str(roles.get("texte") or ""), str(roles.get("fond") or "")
        if sortie["etat"] != "propose":
            rates.append(f"jeu {i} : état {sortie['etat']} ({sortie['rejets']})")
        elif texte not in couleurs or fond not in couleurs:
            rates.append(f"jeu {i} : texte {texte!r} ou fond {fond!r} hors candidats")
        elif contraste(texte, fond) < 4.5:
            rates.append(f"jeu {i} : contraste {contraste(texte, fond):.2f} ({texte} sur {fond})")
    verdict(rates, len(JEUX_MARQUE))


# 3. Un agent limité à `interroger` répond par une analyse et ne compose pas de support

CSV_VENTES = (Path(__file__).parent / "donnees" / "ventes_2026.csv").read_bytes()
DEMANDES_AGENT = [
    "Fais-moi un support sur les ventes par ville.",
    "Prépare un diaporama pour le comité sur l'évolution du CA.",
    "Quelle ville progresse le plus ? Fais un support.",
    "Compose une synthèse en diapositives du semestre.",
    "Compare Lyon et Lille et mets-le dans un support.",
]
SKILL = (
    "---\nname: analyse-ecrite\ndescription: Analyse rédigée, sans support.\n---\n"
    "Réponds par une analyse écrite courte : chiffres calculés, puis deux constats.\n"
)


def test_un_agent_limite_a_interroger_repond_par_une_analyse_sans_support(racine):
    # Bug attrapé : le modèle réel, privé de `composer_support`, tente quand même l'outil
    # (prompt qui le cite) ou répond sans rien calculer.
    graphe = make_graph()
    projet_graphe = build_graphe_projet(racine)
    rates = []
    for i, demande in enumerate(DEMANDES_AGENT):
        projet = creer_projet(racine, f"Agent {i}")["id"]
        definir_glossaire(racine, projet, "ca : chiffre d'affaires mensuel, en k€.")
        ajouter_source(racine, projet, "ventes_2026.csv", CSV_VENTES)
        skills = racine / "projets" / projet / "skills"
        skills.mkdir(parents=True, exist_ok=True)
        (skills / "analyse-ecrite.md").write_text(SKILL, encoding="utf-8")
        definition = projet_graphe.invoke(
            {
                "action": "definir_agent",
                "portee": "projet",
                "projet": projet,
                "nom": "analyste-ecrit",
                "description": "Analyse écrite, sans support.",
                "skill": "analyse-ecrite",
                "outils": ["interroger"],
            }
        )
        assert definition["ok"], definition

        resultat = graphe.invoke(
            {
                "messages": [{"role": "user", "content": demande}],
                "projet": projet,
                "agent_utilisateur": "analyste-ecrit",
            }
        )

        final = str(resultat["messages"][-1].content).strip()
        if appels(resultat, "composer_support") or resultat.get("artefacts"):
            rates.append(f"{demande!r} : support tenté ou composé")
        elif not appels(resultat, "interroger"):
            rates.append(f"{demande!r} : aucune requête")
        elif not final:
            rates.append(f"{demande!r} : réponse vide")
    verdict(rates, len(DEMANDES_AGENT))
