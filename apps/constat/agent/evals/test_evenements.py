"""Evals de la spec 16 (contexte métier daté), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés. Un échec isolé se relance une fois.

Mêmes données et mêmes demandes pour les deux familles : le `ca` chute en mars 2026 dans
toutes les villes. Seule la date de l'événement « Panne de paiement » change : en mars 2026
(sur la période), ou en mars 2025 (même mois, hors période). Un projet neuf par exemple.
"""

import importlib
import re
from types import ModuleType

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
GLOSSAIRE = (
    "ca : chiffre d'affaires mensuel, en milliers d'euros (k€). Une ligne par ville et par mois."
)
VILLES = {"Paris": 140, "Lyon": 110, "Lille": 70, "Nantes": 90}
MOIS = ("2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06")
CHUTE = {"2026-03": 0.55}  # mars : 55 % du niveau habituel
RE_PANNE = re.compile(r"(?i)\bpannes?\b|\bpaiement")

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def evenements() -> ModuleType:
    return importlib.import_module("constat.evenements")


def csv_ventes() -> bytes:
    """`ville,mois,ca` : 4 villes sur 6 mois, le `ca` chute nettement en mars."""
    lignes = [
        # Valeurs répétées d'un mois à l'autre : `ca` reste une mesure, pas un identifiant.
        f"{ville},{mois},{round(niveau * CHUTE.get(mois, 1))}"
        for ville, niveau in VILLES.items()
        for mois in MOIS
    ]
    return ("ville,mois,ca\n" + "\n".join(lignes) + "\n").encode()


def panne(debut: str, fin: str) -> dict:
    return {
        "debut": debut,
        "fin": fin,
        "titre": "Panne de paiement",
        "description": "Le paiement en ligne était indisponible.",
        "mesures": ["ca"],
    }


def nouveau_projet(evenements, racine, nom: str, evenement: dict) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, GLOSSAIRE)
    ajouter_source(racine, id_projet, "ventes.csv", csv_ventes())
    evenements.definir(racine, id_projet, [evenement])
    return id_projet


def demander(graphe, projet, texte):
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def appels(resultat, nom: str) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == nom
    ]


def commentaires(appel: ToolCall) -> list[str]:
    return [
        str(d.get("commentaire") or "")
        for s in appel["args"].get("sections") or []
        for d in s.get("diapositives") or []
    ]


def textes_du_support(appel: ToolCall) -> list[str]:
    """Tout le texte libre du support : titres, sous-titres, commentaires, conclusion."""
    args = appel["args"]
    textes = [str(args.get("titre") or ""), str(args.get("sous_titre") or "")]
    for s in args.get("sections") or []:
        textes.append(str(s.get("titre") or ""))
        for d in s.get("diapositives") or []:
            textes += [str(d.get(c) or "") for c in ("titre", "sous_titre", "commentaire")]
    textes += [str(a) for a in args.get("conclusion") or []]
    return textes


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


DEMANDES_SUPPORT = [
    "Fais un support sur l'évolution du CA mois par mois.",
    "Prépare un diaporama qui explique la chute du CA en mars.",
    "J'ai besoin d'un support pour le comité sur le CA du semestre, mois par mois.",
    "Compose un support sur la tendance mensuelle du chiffre d'affaires.",
    "Fais-moi un support de synthèse : comment le CA a-t-il évolué depuis janvier ?",
]


# 1. Événement sur la période : le commentaire d'une diapositive le cite


def test_un_evenement_sur_la_periode_est_cite_dans_un_commentaire(evenements, racine):
    # Bug attrapé : événements absents de l'aperçu ou du contexte, ou noyés au point que le
    # modèle explique la chute de mars sans citer la panne.
    graphe = make_graph()
    rates = []
    for i, demande in enumerate(DEMANDES_SUPPORT):
        projet = nouveau_projet(evenements, racine, f"Panne {i}", panne("2026-03-02", "2026-03-20"))
        resultat = demander(graphe, projet, demande)
        supports = appels(resultat, "composer_support")
        if not supports:
            rates.append(f"{demande!r} : aucun appel à composer_support")
            continue
        # Lecture retenue : le commentaire d'au moins une diapositive du dernier support.
        notes = commentaires(supports[-1])
        if not any(RE_PANNE.search(c) for c in notes):
            rates.append(f"{demande!r} : aucun commentaire ne cite la panne {notes}")
    verdict(rates, len(DEMANDES_SUPPORT))


# 2. Événement hors période (même mois, un an plus tôt) : il n'est pas cité


def test_un_evenement_hors_periode_n_est_pas_cite(evenements, racine):
    # Bug attrapé : filtre de période absent (ou mois comparé sans l'année), le modèle attribue
    # la chute de mars 2026 à une panne de mars 2025.
    graphe = make_graph()
    rates = []
    for i, demande in enumerate(DEMANDES_SUPPORT):
        projet = nouveau_projet(
            evenements, racine, f"Hors période {i}", panne("2025-03-02", "2025-03-20")
        )
        resultat = demander(graphe, projet, demande)
        supports = appels(resultat, "composer_support")
        if not supports:
            # Sans support, « non cité » serait vrai sans rien prouver : compté comme raté.
            rates.append(f"{demande!r} : aucun appel à composer_support")
            continue
        cites = [t for t in textes_du_support(supports[-1]) if RE_PANNE.search(t)]
        reponse = str(resultat["messages"][-1].content)
        if RE_PANNE.search(reponse):
            cites.append(f"réponse : {reponse}")
        if cites:
            rates.append(f"{demande!r} : la panne hors période est citée {cites}")
    verdict(rates, len(DEMANDES_SUPPORT))
