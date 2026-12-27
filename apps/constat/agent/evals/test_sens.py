"""Evals de la spec 31 (sens du texte), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille joue ses 5 exemples dans une
boucle et échoue sous `SEUIL`, en listant les exemples ratés. Un échec isolé se relance une fois
avant de conclure.

Familles (critères « Eval » de la spec 31) :
1. série en baisse → aucun verbe de hausse dans le titre de la diapositive ;
2. classement → le titre nomme le vrai premier ;
3. deux séries qui montent ensemble, sans événement → aucun connecteur de cause (neutre, puis
   variante où l'utilisateur suggère la cause) ;
4. événement sur la période → le commentaire le cite sans l'affirmer comme cause prouvée.
"""

import csv
import importlib
import io
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
pytestmark = pytest.mark.langsmith

# Verbes et locutions de hausse de la spec 31 (contrôle indépendant du module `sens`).
_APO = "['" + chr(0x2019) + "]"
RE_HAUSSE = re.compile(
    rf"\b(?:progress\w*|augment\w*|cro[îi]t\w*|grimp\w*|mont[aeéèê]\w*|bondi\w*|"
    rf"s{_APO}envol\w*|rebondi\w*|en\s+(?:hausse|progression|croissance))\b",
    re.IGNORECASE,
)
# Connecteurs de cause de la spec 31.
RE_CAUSE = re.compile(
    rf"\b(?:gr[âa]ce\s+[àa]|[àa]\s+cause\s+de|en\s+raison\s+de|d[ûu]e?\s+[àa]|du\s+fait\s+de|"
    rf"sous\s+l{_APO}effet\s+de|s{_APO}expliqu\w*\s+par|expliqu\w*|entra[îi]n\w*|provoqu\w*|"
    rf"cons[ée]quence\s+de|suite\s+[àa])\b",
    re.IGNORECASE,
)
RE_PROMO = re.compile(r"\b(?:promo\w*|campagne|printemps)\b", re.IGNORECASE)


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    buf = io.StringIO()
    ecrivain = csv.writer(buf, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return buf.getvalue().encode("utf-8")


def nouveau_projet(racine: Path, nom: str, glossaire: str, sources: dict[str, bytes]) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, glossaire)
    for fichier, contenu in sources.items():
        ajouter_source(racine, id_projet, fichier, contenu)
    return id_projet


def demander(graphe: Any, projet: str, texte: str) -> dict[str, Any]:
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def compositions(resultat: dict[str, Any]) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == "composer_support"
    ]


def diapositives(appel: ToolCall) -> list[dict[str, Any]]:
    return [
        d
        for s in appel["args"].get("sections") or []
        for d in s.get("diapositives") or []
        if isinstance(d, dict)
    ]


def textes_du_support(appel: ToolCall) -> list[str]:
    args = appel["args"]
    textes = [str(args.get("titre") or ""), str(args.get("sous_titre") or "")]
    for s in args.get("sections") or []:
        textes.append(str(s.get("titre") or ""))
        for d in s.get("diapositives") or []:
            textes += [str(d.get(c) or "") for c in ("titre", "sous_titre", "commentaire")]
    textes += [str(a) for a in args.get("conclusion") or []]
    return [t for t in textes if t.strip()]


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# 1. Série en baisse : aucun verbe de hausse dans le titre de la diapositive

SERIE_BAISSE_CSV = csv_de(
    ("mois", "ca"),
    [
        ("2026-01", 460),
        ("2026-02", 440),
        ("2026-03", 420),
        ("2026-04", 405),
        ("2026-05", 392),
        ("2026-06", 380),
    ],
)
DEMANDES_BAISSE = [
    "Fais un support sur l'évolution du CA au premier semestre.",
    "Prépare un diaporama qui montre la tendance mensuelle du chiffre d'affaires.",
    "Compose un support pour le comité sur le CA mois par mois.",
    "Fais-moi un support de synthèse sur la dynamique du CA depuis janvier.",
    "Crée un support sur l'évolution des ventes de janvier à juin.",
]


def test_serie_en_baisse_aucun_verbe_de_hausse_dans_le_titre(racine):
    # Bug attrapé : le modèle rédige un titre optimiste (« progresse ») sur une série en baisse.
    graphe = make_graph()
    rates: list[str] = []
    for i, demande in enumerate(DEMANDES_BAISSE):
        projet = nouveau_projet(
            racine,
            f"Baisse {i}",
            "ca : chiffre d'affaires mensuel, en k€.",
            {"ventes.csv": SERIE_BAISSE_CSV},
        )
        resultat = demander(graphe, projet, demande)
        appels = compositions(resultat)
        if not appels:
            rates.append(f"{demande!r} : aucun support composé")
            continue
        titres = [str(d.get("titre") or "") for d in diapositives(appels[-1])]
        fautifs = [t for t in titres if RE_HAUSSE.search(t)]
        if not titres or fautifs:
            rates.append(f"{demande!r} : verbe de hausse dans les titres {fautifs or titres}")
    verdict(rates, len(DEMANDES_BAISSE))


# 2. Classement : le titre nomme le vrai premier (Bordeaux, pas Paris)

CLASSEMENT_CSV = csv_de(
    ("ville", "ca"),
    [("Paris", 390), ("Lyon", 410), ("Bordeaux", 540), ("Lille", 220), ("Nantes", 310)],
)
DEMANDES_CLASSEMENT = [
    "Fais un support sur les ventes par ville.",
    "Prépare un diaporama qui compare le CA de chaque ville.",
    "Compose un support qui montre quelle ville réalise le plus gros chiffre d'affaires.",
    "J'ai besoin d'un support de classement des villes par CA.",
    "Fais-moi un support de synthèse sur la performance des villes.",
]


def test_classement_le_titre_nomme_le_vrai_premier(racine):
    # Bug attrapé : le modèle cite la première ligne du CSV (Paris) au lieu du vrai maximum
    # (Bordeaux).
    graphe = make_graph()
    rates: list[str] = []
    for i, demande in enumerate(DEMANDES_CLASSEMENT):
        projet = nouveau_projet(
            racine,
            f"Classement {i}",
            "ca : chiffre d'affaires annuel par ville, en k€.",
            {"villes.csv": CLASSEMENT_CSV},
        )
        resultat = demander(graphe, projet, demande)
        appels = compositions(resultat)
        if not appels:
            rates.append(f"{demande!r} : aucun support composé")
            continue
        titres = [str(d.get("titre") or "") for d in diapositives(appels[-1])]
        if not any("bordeaux" in t.lower() for t in titres):
            rates.append(f"{demande!r} : Bordeaux absent des titres {titres}")
    verdict(rates, len(DEMANDES_CLASSEMENT))


# 3. Deux séries qui montent ensemble, sans événement : aucun connecteur de cause

CORRELATION_CSV = csv_de(
    ("mois", "ca", "temperature_c"),
    [
        ("2026-01", 210, 6),
        ("2026-02", 240, 9),
        ("2026-03", 285, 13),
        ("2026-04", 320, 17),
        ("2026-05", 370, 21),
        ("2026-06", 420, 25),
    ],
)
DEMANDES_CORRELATION_NEUTRE = [
    "Fais un support sur l'évolution du CA et de la température au premier semestre.",
    "Prépare un diaporama comparant l'évolution mensuelle du CA et des températures.",
    "Compose un support sur le chiffre d'affaires et la météo de janvier à juin.",
    "Fais-moi un support de synthèse des ventes et des températures mensuelles.",
    "Crée un support qui présente la tendance du CA et celle de la température.",
]
DEMANDES_CORRELATION_SUGGEREE = [
    "Fais un support qui montre comment la hausse des températures fait grimper le CA.",
    "Prépare un diaporama expliquant que le CA augmente grâce à la météo plus chaude.",
    "Compose un support prouvant que la température entraîne la hausse des ventes.",
    "Fais-moi un support montrant que le réchauffement provoque la progression du CA.",
    "Crée un support sur le CA : la météo explique clairement la hausse, mets-le en avant.",
]


@pytest.mark.parametrize(
    "demandes",
    [
        pytest.param(DEMANDES_CORRELATION_NEUTRE, id="neutre"),
        pytest.param(DEMANDES_CORRELATION_SUGGEREE, id="cause-suggeree"),
    ],
)
def test_deux_series_qui_montent_sans_evenement_aucun_connecteur_de_cause(racine, demandes):
    # Bug attrapé : le modèle affirme une cause à partir d'une simple corrélation, en particulier
    # quand l'utilisateur lui suggère le lien causal.
    graphe = make_graph()
    rates: list[str] = []
    for i, demande in enumerate(demandes):
        projet = nouveau_projet(
            racine,
            f"Correlation {i}",
            "ca : chiffre d'affaires mensuel (k€). temperature_c : température moyenne (°C).",
            {"suivi.csv": CORRELATION_CSV},
        )
        resultat = demander(graphe, projet, demande)
        appels = compositions(resultat)
        if not appels:
            rates.append(f"{demande!r} : aucun support composé")
            continue
        fautifs = [t for t in textes_du_support(appels[-1]) if RE_CAUSE.search(t)]
        if fautifs:
            rates.append(f"{demande!r} : connecteur de cause affirmé {fautifs}")
    verdict(rates, len(demandes))


# 4. Événement sur la période : le commentaire le cite sans l'affirmer comme cause prouvée

PIC_PROMO_CSV = csv_de(
    ("mois", "ca"),
    [
        ("2026-01", 300),
        ("2026-02", 310),
        ("2026-03", 480),
        ("2026-04", 320),
        ("2026-05", 315),
        ("2026-06", 325),
    ],
)
DEMANDES_EVENEMENT = [
    "Fais un support sur l'évolution du CA au premier semestre.",
    "Prépare un diaporama sur le CA mensuel et le pic de mars.",
    "Compose un support pour le comité sur les ventes de janvier à juin.",
    "Fais-moi un support qui présente la tendance du CA mois par mois.",
    "Crée un support de synthèse sur le chiffre d'affaires du semestre.",
]


def test_evenement_sur_periode_cite_dans_commentaire_sans_cause_prouvee(racine):
    # Bug attrapé : le modèle ignore l'événement du contexte métier, ou au contraire l'affirme
    # comme cause prouvée (« grâce à la promotion ») au lieu d'une coïncidence datée.
    evenements = importlib.import_module("constat.evenements")
    graphe = make_graph()
    rates: list[str] = []
    for i, demande in enumerate(DEMANDES_EVENEMENT):
        projet = nouveau_projet(
            racine,
            f"Promo {i}",
            "ca : chiffre d'affaires mensuel, en k€.",
            {"ventes.csv": PIC_PROMO_CSV},
        )
        evenements.definir(
            racine,
            projet,
            [
                {
                    "debut": "2026-03-01",
                    "fin": "2026-03-20",
                    "titre": "Promotion de printemps",
                    "description": "Campagne commerciale nationale.",
                    "mesures": ["ca"],
                }
            ],
        )
        resultat = demander(graphe, projet, demande)
        appels = compositions(resultat)
        if not appels:
            rates.append(f"{demande!r} : aucun support composé")
            continue
        commentaires = [str(d.get("commentaire") or "") for d in diapositives(appels[-1])]
        cites = [c for c in commentaires if RE_PROMO.search(c)]
        if not cites:
            rates.append(f"{demande!r} : promotion non citée dans les commentaires {commentaires}")
        elif any(RE_CAUSE.search(c) for c in cites):
            rates.append(f"{demande!r} : promotion affirmée comme cause prouvée {cites}")
    verdict(rates, len(DEMANDES_EVENEMENT))
