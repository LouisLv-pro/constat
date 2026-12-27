"""Spec 58 : Anthropic en direct (décision 0017).

Un modèle `anthropic:` ne reçoit pas la réflexion des tours passés (retrait) et, si son entrée du
manifeste porte `reflexion_liee: true`, la requête gagne le réglage de liaison et son en-tête
bêta. Les autres fournisseurs ne changent pas.

Le modèle par défaut reçu par `build_agent` est un espion : il garde les messages reçus à chaque
appel et les réglages passés à `bind_tools` (c'est là que `create_agent` range `model_settings`).
Le modèle retenu se règle par `config.MODEL`. Aucun réseau, aucune clé.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import config, connexions, diagnostic, modeles, reflexion
from constat.graph import build_agent

HAIKU = "anthropic:claude-haiku-5-5"
SONNET_ANTHROPIC = "anthropic:claude-sonnet-5-5"  # profil installé avec niveaux de raisonnement
OPENROUTER = "openrouter:anthropic/claude-sonnet-5.5"
DEEPSEEK = "deepseek:deepseek-chat"
BETA = "thinking-binding-controls-2026-08-01"
LIAISON = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville"


# --- Outils communs -----------------------------------------------------------------------------


class Espion(GenericFakeChatModel):
    """Rend les réponses prévues dans l'ordre. Garde, pour chaque appel, les messages reçus et
    les réglages passés à `bind_tools`."""

    recus: list[list[BaseMessage]] = Field(default_factory=list)
    reglages: list[dict[str, Any]] = Field(default_factory=list)

    def bind_tools(self, tools: Any, **kwargs: Any) -> "Espion":
        self.reglages.append(dict(kwargs))
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        self.recus.append(list(messages))
        return super()._generate(messages, *args, **kwargs)


def reflexion_bloc(signature: str) -> dict[str, Any]:
    return {"type": "thinking", "thinking": "", "signature": signature}


def texte_bloc(texte: str) -> dict[str, Any]:
    return {"type": "text", "text": texte}


def appel(identifiant: str) -> dict[str, Any]:
    args = {"sql": PAR_VILLE, "id": f"ventes-{identifiant}", "description": "Ventes par ville"}
    return {"name": "interroger", "args": args, "id": identifiant, "type": "tool_call"}


def reponse_avec_reflexion(
    signature: str, texte: str, *, outil: str | None = None, usage: bool = False
) -> AIMessage:
    """Une réponse `[thinking, text]`, avec un appel d'outil `outil` s'il est donné."""
    return AIMessage(
        content=[reflexion_bloc(signature), texte_bloc(texte)],
        tool_calls=[appel(outil)] if outil else [],
        usage_metadata=UsageMetadata(input_tokens=10, output_tokens=5, total_tokens=15)
        if usage
        else None,
    )


def types_de_blocs(message: BaseMessage) -> list[str]:
    if isinstance(message.content, str):
        return []
    return [b["type"] for b in message.content if isinstance(b, dict)]


def reponses_de(requete: list[BaseMessage]) -> list[AIMessage]:
    return [m for m in requete if isinstance(m, AIMessage)]


def fil() -> RunnableConfig:
    return {"configurable": {"thread_id": "fil-58"}}


def tour(texte: str, projet: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": texte}], "projet": projet.id}


def ecrire_manifeste(racine: Path, entrees: list[dict[str, Any]]) -> None:
    (racine / "modeles.json").write_text(json.dumps(entrees, ensure_ascii=False), encoding="utf-8")


def entree_haiku(**en_plus: Any) -> dict[str, Any]:
    """L'entrée d'un modèle `anthropic:`, sans `reflexion_liee` sauf si `en_plus` le donne."""
    base = {"id": HAIKU, "nom": "Haiku essai", "statut": "courant", "cache": "explicite"}
    return base | en_plus


@pytest.fixture(autouse=True)
def donnees(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dossier des données `tmp_path` (le projet y vit), aucun niveau de raisonnement demandé."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "")


def deux_tours(
    projet: Any,
    modele: str,
    reponses: list[AIMessage],
    monkeypatch: pytest.MonkeyPatch,
    *,
    questions: tuple[str, ...] = ("CA par ville ?", "Et par mois ?"),
) -> tuple[Espion, Any]:
    """Joue un fil à `len(questions)` tours avec `modele` comme modèle retenu. Rend l'espion et
    l'agent (le fil se relit par `agent.get_state(fil())`)."""
    monkeypatch.setattr(config, "MODEL", modele)
    espion = Espion(messages=iter(reponses))
    agent = build_agent(espion, InMemorySaver(), racine=projet.racine)
    for texte in questions:
        agent.invoke(tour(texte, projet), fil())
    return espion, agent


def fil_a_outil() -> list[AIMessage]:
    """Tour 1 : un appel d'outil puis une réponse finale ; tour 2 : une réponse finale. Chaque
    réponse porte un bloc de réflexion."""
    return [
        reponse_avec_reflexion("S1", "Je calcule.", outil="t1"),
        reponse_avec_reflexion("S2", "Paris 420, Lyon 310, Lille 180."),
        reponse_avec_reflexion("S3", "Voici les mois."),
    ]


# --- Retrait de la réflexion passée : fonction pure ---------------------------------------------


def test_le_retrait_garde_le_tool_use_et_le_texte_et_ecarte_la_reflexion_du_tour_passe():
    # Bug attrapé : on retire tout le contenu d'une réponse (le `tool_use` ou le texte disparaît
    # et l'API refuse un `tool_result` orphelin), ou on retire un type de bloc pour un autre.
    tool_use = {"type": "tool_use", "id": "t1", "name": "interroger", "input": {"sql": "x"}}
    a1 = AIMessage(
        content=[reflexion_bloc("S1"), tool_use],
        tool_calls=[{"name": "interroger", "args": {"sql": "x"}, "id": "t1", "type": "tool_call"}],
    )
    a2 = AIMessage(content=[reflexion_bloc("S2"), texte_bloc("Fini.")])
    messages = [
        HumanMessage(content="U1"),
        a1,
        ToolMessage(content="résultat", tool_call_id="t1"),
        a2,
        HumanMessage(content="U2"),
    ]

    rendus = reflexion.sans_reflexion_passee(messages)

    assert len(rendus) == 5
    assert rendus[1].content == [tool_use]
    assert rendus[3].content == [texte_bloc("Fini.")]
    assert [type(m) for m in rendus] == [type(m) for m in messages]


def test_le_retrait_ecarte_aussi_les_blocs_de_reflexion_expurgee():
    # Bug attrapé : seul le type `thinking` est retiré, un `redacted_thinking` passe et l'API
    # rend la même erreur 400 de signature.
    a1 = AIMessage(
        content=[
            {"type": "redacted_thinking", "data": "chiffré"},
            reflexion_bloc("S1"),
            texte_bloc("Réponse."),
        ]
    )

    rendus = reflexion.sans_reflexion_passee([HumanMessage(content="U1"), a1, HumanMessage("U2")])

    assert rendus[1].content == [texte_bloc("Réponse.")]


def test_le_retrait_laisse_intacts_les_blocs_du_tour_en_cours_dans_l_ordre():
    # Bug attrapé : le retrait s'applique à tout le fil et l'API refuse la suite d'appels d'outils
    # du tour en cours (elle exige ses blocs de réflexion).
    passe = AIMessage(content=[reflexion_bloc("S1"), texte_bloc("Avant.")])
    en_cours = AIMessage(
        content=[reflexion_bloc("S2"), texte_bloc("Je cherche."), reflexion_bloc("S3")],
        tool_calls=[appel("t2")],
    )
    messages = [
        HumanMessage(content="U1"),
        passe,
        HumanMessage(content="U2"),
        en_cours,
        ToolMessage(content="résultat", tool_call_id="t2"),
    ]

    rendus = reflexion.sans_reflexion_passee(messages)

    assert rendus[1].content == [texte_bloc("Avant.")]
    assert rendus[3].content == [
        reflexion_bloc("S2"),
        texte_bloc("Je cherche."),
        reflexion_bloc("S3"),
    ]
    dernier = rendus[3]
    assert isinstance(dernier, AIMessage)
    assert dernier.tool_calls == en_cours.tool_calls


def test_le_retrait_ne_change_ni_tool_calls_ni_id_ni_usage_ni_contenu_en_chaine():
    # Bug attrapé : la réponse est reconstruite sans son `id`, son usage ou ses `tool_calls`
    # (coût faux, appel d'outil orphelin), ou une réponse au contenu en chaîne est transformée.
    usage = UsageMetadata(input_tokens=10, output_tokens=5, total_tokens=15)
    a1 = AIMessage(
        content=[reflexion_bloc("S1"), texte_bloc("Je cherche.")],
        tool_calls=[appel("t1")],
        id="id-a1",
        usage_metadata=usage,
    )
    a2 = AIMessage(content="Texte simple.", id="id-a2")

    rendus = reflexion.sans_reflexion_passee(
        [HumanMessage(content="U1"), a1, a2, HumanMessage(content="U2")]
    )

    assert rendus[1].content == [texte_bloc("Je cherche.")]
    assert isinstance(rendus[1], AIMessage)
    assert (rendus[1].id, rendus[1].usage_metadata) == ("id-a1", usage)
    assert rendus[1].tool_calls == a1.tool_calls
    assert rendus[2].content == "Texte simple."
    assert rendus[2].id == "id-a2"


def test_une_reponse_faite_seulement_de_reflexion_reste_dans_la_liste_avec_un_contenu_vide():
    # Bug attrapé : la réponse vidée est supprimée de la liste (deux messages de l'utilisateur ne
    # se suivent plus comme prévu, `tool_calls` orphelins) ou son contenu devient `""` ou `None`.
    seule = AIMessage(content=[reflexion_bloc("S1")])

    rendus = reflexion.sans_reflexion_passee(
        [HumanMessage(content="U1"), seule, HumanMessage(content="U2")]
    )

    assert len(rendus) == 3
    assert isinstance(rendus[1], AIMessage)
    assert rendus[1].content == []


def test_le_retrait_ne_modifie_pas_les_messages_recus():
    # Bug attrapé : le retrait écrit dans les messages de l'état (mutation en place) : le fil
    # gardé perd ses blocs.
    a1 = AIMessage(content=[reflexion_bloc("S1"), texte_bloc("Réponse.")])
    messages = [HumanMessage(content="U1"), a1, HumanMessage(content="U2")]

    reflexion.sans_reflexion_passee(messages)

    assert a1.content == [reflexion_bloc("S1"), texte_bloc("Réponse.")]
    assert len(messages) == 3


def test_le_retrait_d_une_liste_vide_rend_une_liste_vide():
    # Bug attrapé : une liste vide lève (`messages[-1]`, `max()` d'une suite vide).
    assert reflexion.sans_reflexion_passee([]) == []


# --- Liaison : fonction pure --------------------------------------------------------------------


def test_les_reglages_de_liaison_donnent_le_thinking_adaptatif_et_l_en_tete_beta():
    # Bug attrapé : un réglage `drop_block` mal orthographié ou mal imbriqué, ou un en-tête bêta
    # absent (l'API refuse le champ `block_binding`).
    reglages = reflexion.reglages_de_liaison({})

    assert reglages["thinking"] == LIAISON
    assert reglages["betas"] == [BETA]


def test_les_reglages_de_liaison_ajoutent_la_beta_apres_les_valeurs_presentes_une_seule_fois():
    # Bug attrapé : une bêta déjà posée est écrasée, ou l'en-tête est ajouté deux fois quand
    # il y est déjà (appels successifs d'un même tour).
    apres = reflexion.reglages_de_liaison({"betas": ["autre-beta-2026"]})
    deja = reflexion.reglages_de_liaison({"betas": ["autre-beta-2026", BETA]})

    assert apres["betas"] == ["autre-beta-2026", BETA]
    assert deja["betas"].count(BETA) == 1
    assert deja["betas"][0] == "autre-beta-2026"


def test_les_reglages_de_liaison_ne_modifient_pas_les_reglages_recus():
    # Bug attrapé : la liste `betas` de la requête est modifiée en place (l'en-tête s'accumule
    # d'un appel à l'autre, ou le réglage fuit dans une requête d'un autre fournisseur).
    recus = {"betas": ["autre-beta-2026"], "reasoning_effort": "high"}

    reflexion.reglages_de_liaison(recus)

    assert recus == {"betas": ["autre-beta-2026"], "reasoning_effort": "high"}


# --- Retrait de la réflexion passée : par l'agent complet ---------------------------------------


def test_avec_un_modele_anthropic_la_reflexion_du_tour_passe_n_est_pas_dans_la_requete_suivante(
    projet, monkeypatch
):
    # Bug attrapé : le retrait n'est pas branché sur `ContexteProjet` : le second tour part avec
    # des blocs `thinking` périmés et l'API répond 400 « Invalid signature in thinking block ».
    espion, _ = deux_tours(projet, HAIKU, fil_a_outil(), monkeypatch)

    requete = espion.recus[-1]  # premier appel du tour 2
    passees = [m for m in reponses_de(requete) if m.tool_calls or "Paris 420" in str(m.content)]

    assert len(passees) == 2
    assert all("thinking" not in types_de_blocs(m) for m in reponses_de(requete))
    appel_outil, finale = passees
    assert appel_outil.content == [texte_bloc("Je calcule.")]
    assert [c["id"] for c in appel_outil.tool_calls] == ["t1"]
    assert finale.content == [texte_bloc("Paris 420, Lyon 310, Lille 180.")]


def test_la_reflexion_du_tour_en_cours_reste_dans_la_requete_apres_un_resultat_d_outil(
    projet, monkeypatch
):
    # Bug attrapé : le retrait s'applique aussi au tour en cours : l'API refuse la suite d'appels
    # d'outils (la réflexion qui précède un `tool_use` est exigée).
    espion, _ = deux_tours(projet, HAIKU, fil_a_outil(), monkeypatch, questions=("CA par ville ?",))

    requete = espion.recus[1]  # appel qui suit le résultat de l'outil

    (en_cours,) = reponses_de(requete)
    assert en_cours.content == [reflexion_bloc("S1"), texte_bloc("Je calcule.")]
    assert any(isinstance(m, ToolMessage) for m in requete)


def test_au_second_tour_le_tour_en_cours_garde_ses_blocs_et_le_tour_passe_perd_les_siens(
    projet, monkeypatch
):
    # Bug attrapé : la frontière « tour passé / tour en cours » est posée au mauvais message
    # (la queue du tour, insérée avant le dernier message de l'utilisateur, prise pour la limite).
    reponses = [
        *fil_a_outil()[:2],
        reponse_avec_reflexion("S3", "Je regarde les mois.", outil="t2"),
        reponse_avec_reflexion("S4", "Voici les mois."),
    ]
    espion, _ = deux_tours(projet, HAIKU, reponses, monkeypatch)

    requete = espion.recus[3]  # tour 2, appel qui suit son résultat d'outil
    textes = {str(m.content): m for m in reponses_de(requete)}

    assert len(textes) == 3
    en_cours = next(m for m in reponses_de(requete) if "Je regarde" in str(m.content))
    assert en_cours.content == [reflexion_bloc("S3"), texte_bloc("Je regarde les mois.")]
    passees = [m for m in reponses_de(requete) if m is not en_cours]
    assert len(passees) == 2
    assert all("thinking" not in types_de_blocs(m) for m in passees)


def test_apres_deux_tours_les_messages_du_fil_portent_encore_leurs_blocs_de_reflexion(
    projet, monkeypatch
):
    # Bug attrapé : le retrait agit sur les messages de l'état (mutation ou mise à jour de la
    # commande) : le fil gardé perd sa réflexion, l'historique affiché et le journal changent.
    _, agent = deux_tours(projet, HAIKU, fil_a_outil(), monkeypatch)

    messages = agent.get_state(fil()).values["messages"]
    reponses = reponses_de(messages)

    assert len(reponses) == 3
    for reponse, signature in zip(reponses, ("S1", "S2", "S3"), strict=True):
        assert isinstance(reponse.content, list)
        assert reflexion_bloc(signature) in reponse.content


def test_une_reponse_seulement_de_reflexion_reste_dans_la_requete_avec_un_contenu_vide(
    projet, monkeypatch
):
    # Bug attrapé : la réponse vidée disparaît de la requête, ou son contenu devient une chaîne
    # vide : la liste des messages envoyés ne correspond plus au fil.
    # Après une étape réussie : sans elle, une réflexion seule est une erreur et ne reste pas dans
    # le fil (spec 107).
    seule = AIMessage(content=[reflexion_bloc("S2")])
    calcul = reponse_avec_reflexion("S1", "Je calcule.", outil="t1")
    reponses = [calcul, seule, reponse_avec_reflexion("S3", "Voici les mois.")]
    espion, _ = deux_tours(projet, HAIKU, reponses, monkeypatch)

    _, vide = reponses_de(espion.recus[-1])

    assert vide.content == []


# --- Liaison : par l'agent complet --------------------------------------------------------------


def test_avec_reflexion_liee_la_requete_porte_la_liaison_la_beta_une_fois_et_le_niveau_demande(
    projet, monkeypatch
):
    # Bug attrapé : le réglage remplace `model_settings` au lieu de le fusionner (le niveau de
    # raisonnement de la spec 33 disparaît), ou l'en-tête bêta est ajouté à chaque appel du tour.
    ecrire_manifeste(projet.racine, [entree_haiku(id=SONNET_ANTHROPIC, reflexion_liee=True)])
    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "high")
    reponses = [reponse_avec_reflexion("S1", "Je calcule.", outil="t1"), *fil_a_outil()[1:]]
    espion, _ = deux_tours(projet, SONNET_ANTHROPIC, reponses, monkeypatch)

    assert len(espion.reglages) == 3
    for reglage in espion.reglages:
        assert reglage["thinking"] == LIAISON
        assert reglage["betas"].count(BETA) == 1
        assert reglage["reasoning_effort"] == "high"


def test_avec_haiku_du_manifeste_livre_la_requete_porte_la_liaison(projet, monkeypatch):
    # Bug attrapé : l'entrée livrée oublie `reflexion_liee` : la liaison n'est jamais posée avec
    # le modèle que la spec vise.
    espion, _ = deux_tours(projet, HAIKU, fil_a_outil(), monkeypatch)

    assert all(r["thinking"] == LIAISON and r["betas"] == [BETA] for r in espion.reglages)


@pytest.mark.parametrize("entree", [entree_haiku(), entree_haiku(reflexion_liee=False)])
def test_sans_reflexion_liee_aucun_reglage_de_liaison(projet, monkeypatch, entree):
    # Bug attrapé : la liaison est posée pour tout modèle `anthropic:` (l'API refuse le champ
    # aux anciens modèles et quand la réflexion est coupée).
    ecrire_manifeste(projet.racine, [entree])
    espion, _ = deux_tours(projet, HAIKU, fil_a_outil(), monkeypatch)

    assert len(espion.reglages) == 3
    for reglage in espion.reglages:
        assert "thinking" not in reglage
        assert "betas" not in reglage


@pytest.mark.parametrize("modele", [OPENROUTER, DEEPSEEK])
def test_pour_openrouter_et_deepseek_messages_et_reglages_sont_ceux_d_aujourd_hui(
    projet, monkeypatch, modele
):
    # Bug attrapé : le retrait ou la liaison s'appliquent à tout fournisseur (test sur le préfixe
    # oublié) : le bloc `thinking` d'un tour passé disparaît, ou un réglage `betas` part chez
    # un fournisseur qui le refuse.
    espion, _ = deux_tours(projet, modele, fil_a_outil(), monkeypatch)

    requete = espion.recus[-1]
    passees = reponses_de(requete)
    assert [m.content for m in passees] == [
        [reflexion_bloc("S1"), texte_bloc("Je calcule.")],
        [reflexion_bloc("S2"), texte_bloc("Paris 420, Lyon 310, Lille 180.")],
    ]
    assert [c["id"] for c in passees[0].tool_calls] == ["t1"]
    for reglage in espion.reglages:
        assert "thinking" not in reglage
        assert "betas" not in reglage


# --- Réglages -----------------------------------------------------------------------------------


def test_les_reglages_retrait_et_liaison_sont_a_oui_par_defaut():
    # Bug attrapé : un mécanisme livré coupé par défaut (le second tour d'un fil Anthropic échoue
    # en 400 sans aucun réglage).
    assert config.RETRAIT_REFLEXION == "oui"
    assert config.LIAISON_REFLEXION == "oui"


def test_retrait_reflexion_non_garde_les_blocs_et_laisse_la_liaison(projet, monkeypatch):
    # Bug attrapé : le réglage `CONSTAT_RETRAIT_REFLEXION=non` est lu mais ignoré, ou il coupe
    # aussi la liaison (on ne peut plus prouver chaque mécanisme seul).
    monkeypatch.setattr(config, "RETRAIT_REFLEXION", "non")
    espion, _ = deux_tours(projet, HAIKU, fil_a_outil(), monkeypatch)

    passees = reponses_de(espion.recus[-1])
    assert [m.content[0] for m in passees] == [reflexion_bloc("S1"), reflexion_bloc("S2")]
    assert all(r["thinking"] == LIAISON for r in espion.reglages)


def test_liaison_reflexion_non_n_ajoute_aucun_reglage_et_laisse_le_retrait(projet, monkeypatch):
    # Bug attrapé : le réglage `CONSTAT_LIAISON_REFLEXION=non` est ignoré (la bêta part quand
    # même), ou il coupe aussi le retrait.
    monkeypatch.setattr(config, "LIAISON_REFLEXION", "non")
    espion, _ = deux_tours(projet, HAIKU, fil_a_outil(), monkeypatch)

    for reglage in espion.reglages:
        assert "thinking" not in reglage
        assert "betas" not in reglage
    assert all("thinking" not in types_de_blocs(m) for m in reponses_de(espion.recus[-1])[:2])


# --- Manifeste ----------------------------------------------------------------------------------


@pytest.mark.parametrize("valeur", ["oui", "true", 1, 0, [], {}])
def test_reflexion_liee_non_booleen_est_refuse_avec_le_message_des_autres_champs(valeur):
    # Bug attrapé : `bool(valeur)` ou `if brute.get(...)` accepte « oui » ou 0 : une entrée
    # mal écrite change le comportement sans erreur.
    entree = entree_haiku(nom="Fautif QZX", reflexion_liee=valeur)

    with pytest.raises(
        ValueError, match=r"Entrée « Fautif QZX » de modeles\.json : .*reflexion_liee"
    ):
        modeles.valider([entree])


def test_reflexion_liee_absent_vaut_false_et_true_est_garde():
    # Bug attrapé : l'entrée lue n'a pas le champ quand il est absent (KeyError plus loin), ou
    # `true` est écarté comme champ inconnu.
    sans, avec, faux = modeles.valider(
        [
            entree_haiku(id="anthropic:a"),
            entree_haiku(id="anthropic:b", reflexion_liee=True),
            entree_haiku(id="anthropic:c", reflexion_liee=False),
        ]
    )

    assert sans["reflexion_liee"] is False
    assert avec["reflexion_liee"] is True
    assert faux["reflexion_liee"] is False


def test_le_manifeste_livre_porte_haiku_avec_ses_prix_et_reflexion_liee():
    # Bug attrapé : prix, cache ou nom faux (coût affiché faux), `cache_lu` absent (chaque token
    # relu compté dix fois trop cher), ou `reflexion_liee` oublié (la liaison n'est jamais posée).
    entree = modeles.entree_du_manifeste(HAIKU)

    assert entree == {
        "id": HAIKU,
        "nom": "Claude Haiku 5.5",
        "statut": "courant",
        "cache": "explicite",
        "prix": {"entree": 0.10, "cache_lu": 0.01, "sortie": 0.50},
        "reflexion_liee": True,
        # Spec 61 : le manifeste livré déclare les niveaux de réflexion et le défaut.
        "niveaux_reflexion": ["low", "medium", "high", "xhigh", "max"],
        "reflexion_defaut": "medium",
    }


def test_le_modele_par_defaut_ne_change_pas():
    # Bug attrapé : l'ajout d'Anthropic change le modèle par défaut d'un poste existant.
    assert config.MODEL == OPENROUTER


# --- Diagnostic et connexions -------------------------------------------------------------------


def test_le_diagnostic_lit_la_cle_d_un_modele_anthropic_dans_anthropic_api_key(monkeypatch):
    # Bug attrapé : le fournisseur est inconnu du diagnostic (« fournisseur inconnu »), ou la clé
    # d'un autre fournisseur suffit à le passer au vert.
    monkeypatch.setattr(config, "MODEL", HAIKU)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "cle-factice-openrouter")

    assert diagnostic.CLES_FOURNISSEUR["anthropic"] == "ANTHROPIC_API_KEY"
    sans = next(c for c in diagnostic.diagnostiquer() if c["id"] == "cle_modele")
    assert sans["etat"] == "attention"
    assert "ANTHROPIC_API_KEY" in sans["remede"]

    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-factice-anthropic")
    avec = next(c for c in diagnostic.diagnostiquer() if c["id"] == "cle_modele")
    assert avec["etat"] == "ok"


def test_une_connexion_nommee_anthropic_est_refusee():
    # Bug attrapé : `anthropic` absent de `RESERVES` : une connexion locale prend le nom du
    # fournisseur et ses ids `anthropic:…` se confondent avec ceux d'Anthropic.
    brute = {
        "nom": "anthropic",
        "adresse": "http://localhost:11434/v1",
        "modeles": [{"id": "qwen", "nom": "Qwen", "outils": True}],
    }

    assert "anthropic" in connexions.RESERVES
    with pytest.raises(ValueError, match="anthropic"):
        connexions.valider([brute])


def test_les_noms_reserves_d_avant_restent_refuses():
    # Bug attrapé : l'ajout d'`anthropic` remplace un nom réservé au lieu de s'y ajouter.
    assert {"openrouter", "deepseek"} <= set(connexions.RESERVES)
