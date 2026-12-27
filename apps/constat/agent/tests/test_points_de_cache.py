"""Issue 134 : avec un modèle d'Anthropic en direct, chaque appel relit en cache le précédent.

`Claude` est le vrai `ChatAnthropic`, sans réseau : il garde le corps de requête que le paquet
aurait envoyé. `CacheAnthropic` applique à ces corps les règles de la doc d'Anthropic (« Prompt
caching », lue le 2026-12-27) : une entrée n'est écrite qu'à un point `cache_control` ; un point
relit la plus longue entrée placée à 20 positions au plus en arrière, lui compris ; une suite de
`tool_use` ou de `tool_result` compte pour une position ; quatre points au plus par requête.
"""

import json
from itertools import pairwise
from typing import Any

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import config, modeles, points_de_cache
from constat.graph import build_agent

HAIKU = "anthropic:claude-haiku-5-5"
OPUS = "anthropic:claude-opus-5-6"
OPENROUTER = "openrouter:anthropic/claude-sonnet-5.5"
DEEPSEEK = "deepseek:deepseek-flash"
PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville"
POINTS_MAX = 4
RECUL_MAX = 20


class Claude(ChatAnthropic):
    """Le vrai pilote, sans réseau : rend les réponses prévues, garde les corps de requête."""

    reponses: list[AIMessage] = Field(default_factory=list)
    corps: list[dict[str, Any]] = Field(default_factory=list)

    def _generate(
        self, messages: list[Any], stop: Any = None, run_manager: Any = None, **kwargs: Any
    ) -> ChatResult:
        # Copie figée : le paquet réemploie certains dictionnaires d'un appel à l'autre.
        self.corps.append(
            json.loads(json.dumps(self._get_request_payload(messages, stop=stop, **kwargs)))
        )
        return ChatResult(generations=[ChatGeneration(message=self.reponses.pop(0))])


class CacheAnthropic:
    """Le cache de l'API, d'après sa doc. `lire` rend `(blocs relus, blocs de la requête)`."""

    def __init__(self) -> None:
        self.entrees: set[str] = set()

    @staticmethod
    def blocs(corps: dict[str, Any]) -> tuple[list[tuple[str, str]], list[int]]:
        """Les blocs dans l'ordre de l'API (outils, système, messages), sans leurs points, et le
        rang de chaque point."""
        bruts: list[tuple[str, dict[str, Any]]] = [("outil", o) for o in corps.get("tools") or []]
        systeme = corps.get("system") or []
        messages = [("system", systeme)] + [(m["role"], m["content"]) for m in corps["messages"]]
        for role, contenu in messages:
            liste = [{"type": "text", "text": contenu}] if isinstance(contenu, str) else contenu
            bruts += [(role, bloc) for bloc in liste]
        points = [i for i, (_, bloc) in enumerate(bruts) if "cache_control" in bloc]
        if "cache_control" in corps:  # point automatique : le dernier bloc
            points.append(len(bruts) - 1)
        nus = [
            (
                f"{role}/{bloc.get('type')}",
                json.dumps(
                    {k: v for k, v in bloc.items() if k != "cache_control"}, ensure_ascii=False
                ),
            )
            for role, bloc in bruts
        ]
        return nus, points

    def lire(self, corps: dict[str, Any]) -> tuple[int, int]:
        blocs, points = self.blocs(corps)
        prefixes = [json.dumps(blocs[: i + 1]) for i in range(len(blocs))]
        relu = 0
        for point in points:
            positions = 0
            for i in range(point, -1, -1):
                suite = i < point and blocs[i][0] == blocs[i + 1][0]
                if not (suite and blocs[i][0].endswith(("/tool_use", "/tool_result"))):
                    positions += 1
                if positions > RECUL_MAX:
                    break
                if prefixes[i] in self.entrees:
                    relu = max(relu, i + 1)
                    break
        self.entrees |= {prefixes[i] for i in points}
        return relu, len(blocs)


def reponse(signature: str, texte: str = "", outil: str | None = None) -> AIMessage:
    """Une réponse de Claude : réflexion, texte s'il y en a, appel d'outil s'il est nommé."""
    contenu: list[Any] = [{"type": "thinking", "thinking": "", "signature": signature}]
    if texte:
        contenu.append({"type": "text", "text": texte})
    args = {"sql": PAR_VILLE, "id": f"ventes-{outil}", "description": "Ventes par ville"}
    appels: list[Any] = (
        [{"name": "interroger", "args": args, "id": outil, "type": "tool_call"}] if outil else []
    )
    return AIMessage(content=contenu, tool_calls=appels)


def tour(numero: int, outils: int) -> list[AIMessage]:
    """Les réponses d'un tour : `outils` appels d'outil l'un après l'autre, puis la réponse."""
    appels = [reponse(f"S{numero}-{i}", outil=f"t{numero}-{i}") for i in range(outils)]
    return [*appels, reponse(f"S{numero}-fin", f"Réponse du tour {numero}.")]


@pytest.fixture
def jouer(projet: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch):
    """Joue un fil : un nombre d'appels d'outil par tour. Rend les corps envoyés, un par appel
    au modèle, rangés par tour, et l'état final du fil."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "")
    monkeypatch.setattr(config, "POINT_DE_CACHE", "auto")

    def _jouer(modele: str, *outils: int) -> tuple[list[list[dict[str, Any]]], list[AnyMessage]]:
        monkeypatch.setattr(config, "MODEL", modele)
        claude = Claude(
            model_name="claude-haiku-5-5",
            anthropic_api_key="cle-d-essai",  # type: ignore[arg-type]
            reponses=[r for n, k in enumerate(outils, 1) for r in tour(n, k)],
        )
        agent = build_agent(claude, InMemorySaver(), racine=projet.racine)
        fil: RunnableConfig = {"configurable": {"thread_id": "fil-134"}}
        tours: list[list[dict[str, Any]]] = []
        for n in range(1, len(outils) + 1):
            avant = len(claude.corps)
            demande = {"messages": [HumanMessage(f"Demande {n} ?")], "projet": projet.id}
            agent.invoke(demande, fil)  # type: ignore[arg-type]
            tours.append(claude.corps[avant:])
        return tours, agent.get_state(fil).values["messages"]

    return _jouer


# --- Ce que l'API relit --------------------------------------------------------------------------


@pytest.mark.parametrize("modele", [HAIKU, OPUS])
def test_dans_un_tour_chaque_appel_relit_en_cache_tout_l_appel_precedent(jouer, modele):
    # Bug attrapé (issue 134) : un seul point, en fin de tête. L'historique et les résultats
    # d'outils repartent au prix fort à chaque appel.
    tours, _ = jouer(modele, 3, 2)

    cache = CacheAnthropic()
    for appels in tours:
        mesures = [cache.lire(corps) for corps in appels]
        for (_, envoye), (relu, _) in pairwise(mesures):
            assert relu == envoye


@pytest.mark.parametrize("outils", [1, 12], ids=["tour-court", "tour-de-plus-de-20-blocs"])
def test_d_un_tour_a_l_autre_l_historique_d_avant_la_queue_est_relu(jouer, outils):
    # Bugs attrapés : la queue du tour, déplacée à chaque demande, fait retomber la lecture sur la
    # tête seule ; ou un tour de plus de 20 blocs éloigne trop l'entrée écrite au tour d'avant.
    tours, _ = jouer(HAIKU, 2, outils, 0)

    cache = CacheAnthropic()
    relus = [[cache.lire(corps)[0] for corps in appels] for appels in tours]
    blocs, _ = CacheAnthropic.blocs(tours[2][0])
    fin_du_tour_1 = next(i for i, (_, b) in enumerate(blocs) if "Réponse du tour 1." in b) + 1

    assert relus[2][0] >= fin_du_tour_1


def test_une_requete_ne_porte_jamais_plus_de_quatre_points(jouer):
    # Bug attrapé : un point par tour passé. Au cinquième, l'API refuse la requête (400).
    tours, _ = jouer(HAIKU, 1, 1, 1, 1, 1)

    for corps in (c for appels in tours for c in appels):
        assert len(CacheAnthropic.blocs(corps)[1]) <= POINTS_MAX


def test_le_fil_garde_n_a_aucun_point(jouer):
    # Bug attrapé : le point écrit dans les messages de l'état. Ils s'accumulent d'un tour à
    # l'autre, et partent chez un autre fournisseur si le modèle change.
    _, messages = jouer(HAIKU, 1, 1)

    assert not any("cache_control" in json.dumps(m.content) for m in messages)


@pytest.mark.parametrize("modele", [DEEPSEEK, OPENROUTER])
def test_un_autre_fournisseur_ne_recoit_ni_point_automatique_ni_point_d_historique(jouer, modele):
    # Bug attrapé : `cache_control` envoyé à un fournisseur qui refuse un champ inconnu.
    tours, _ = jouer(modele, 1, 1)

    for corps in (c for appels in tours for c in appels):
        assert "cache_control" not in corps
        marques = [b for m in corps["messages"] for b in m["content"] if "cache_control" in b]
        assert all("<contexte_projet>" in str(b) for b in marques)  # la tête, spec 23


def test_le_reglage_non_coupe_tous_les_points(jouer, monkeypatch):
    # Bug attrapé : `CONSTAT_POINT_DE_CACHE=non` ne retire que le point de la tête.
    monkeypatch.setattr(config, "POINT_DE_CACHE", "non")
    tours, _ = jouer(HAIKU, 1, 1)

    assert all(CacheAnthropic.blocs(c)[1] == [] for appels in tours for c in appels)


# --- Marquage de l'historique --------------------------------------------------------------------


def test_un_message_sans_texte_laisse_le_point_a_celui_d_avant():
    # Bug attrapé : un point posé sur un texte vide ou un `tool_use`, que le paquet n'envoie pas :
    # la fin de l'historique n'a plus de point.
    vide = AIMessage(content=[{"type": "text", "text": "  "}])
    messages = [
        HumanMessage("U1"),
        AIMessage("Réponse."),
        HumanMessage("U2"),
        AIMessage("Je cherche.", tool_calls=[{"name": "x", "args": {}, "id": "t"}]),
        ToolMessage("résultat", tool_call_id="t"),
        vide,
        HumanMessage("U3"),
    ]

    rendus = points_de_cache.marquer_l_historique(messages, 6)

    marques = [i for i, m in enumerate(rendus) if "cache_control" in json.dumps(m.content)]
    assert marques == [1, 3]
    assert messages[1].content == "Réponse."  # les messages reçus ne changent pas


# --- Compter ce qui est écrit --------------------------------------------------------------------


def _reponse_mesuree(**details: int) -> AIMessage:
    usage = UsageMetadata(input_tokens=10_000, output_tokens=0, total_tokens=10_000)
    usage["input_token_details"] = details  # type: ignore[typeddict-item]
    return AIMessage(content="Voici.", usage_metadata=usage)


@pytest.mark.parametrize(
    "ecriture",
    [
        {"cache_creation": 0, "ephemeral_5m_input_tokens": 3000, "ephemeral_1h_input_tokens": 0},
        {"cache_creation": 3000},
        {"cache_creation": 3000, "ephemeral_5m_input_tokens": 3000},
    ],
    ids=["langchain-anthropic", "total-seul", "total-et-detail"],
)
def test_une_ecriture_de_cache_a_sa_case_quel_que_soit_le_champ_du_fournisseur(ecriture):
    # Bug attrapé (issue 134) : `langchain-anthropic` range l'écriture par durée de vie et met
    # `cache_creation` à 0. Le journal affichait 0 écriture et 3 000 tokens d'entrée de trop.
    cases = modeles.cases(_reponse_mesuree(cache_read=5000, **ecriture))

    assert cases == {"entree": 2000, "cache_lu": 5000, "cache_ecrit": 3000, "sortie": 0}


def test_une_ecriture_de_cache_coute_un_quart_de_plus_chez_anthropic_en_direct(tmp_path):
    # Bug attrapé : l'écriture comptée au prix de l'entrée, un coût affiché trop bas.
    cases = {"entree": 0, "cache_lu": 0, "cache_ecrit": 1_000_000, "sortie": 0}

    assert modeles.cout_estime(OPUS, cases, tmp_path) == pytest.approx(5.0)
    assert modeles.cout_estime(DEEPSEEK, cases, tmp_path) == pytest.approx(0.30)
