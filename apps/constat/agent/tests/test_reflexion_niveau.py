"""Spec 61 : niveau de réflexion d'une conversation (clé d'état `raisonnement`).

L'interface pose `raisonnement` dans l'état à chaque message (`low`, `medium`, `high`, `xhigh`,
`max`, ou rien pour « Auto »). Priorité : agent de l'utilisateur, conversation,
`config.NIVEAU_RAISONNEMENT`, puis rien. Niveaux d'un modèle : `niveaux_reflexion` de son entrée
du manifeste, sinon le profil du paquet.

Le modèle par défaut reçu par `build_agent` est un espion (comme dans `test_spec_58.py`) : il
garde les réglages passés à `bind_tools`, là où `create_agent` range `model_settings`. Le modèle
retenu se règle par `config.MODEL` (origine « défaut » : aucun contrôle de `MODELES_PERMIS`).
Aucun réseau, aucune clé.

Formes fixées par ces tests au-delà de la spec (hypothèses) :
- le niveau retenu ou ignoré se lit dans `detail_du_tour["modele"]["raisonnement"]`, sous la forme
  `{"niveau": <niveau ou None>, "ignore": <bool>}` (relevé de la spec 41, forme actuelle) ;
- une valeur hors des cinq niveaux est refusée avant tout appel au modèle : le tour lève, ou rend
  une réponse fixe sans appeler le modèle ; `None` et `""` valent « Auto », pas un refus ;
- `lister_modeles` rend, pour chaque modèle, ses niveaux dans `capacites["niveaux_raisonnement"]`
  (clé existante, lue de l'entrée avant le profil depuis la spec 60) et le défaut du fournisseur
  dans `reflexion_defaut` (`None` s'il est inconnu) ;
- une entrée de `modeles.json` accepte `reflexion_defaut` (la spec 60 ne le liste pas parmi les
  champs acceptés par `_entree`, la spec 61 s'appuie dessus).

Dépendances : les tests sur `anthropic:claude-sonnet-5-5` et `openai:gpt-5` (profils installés
avec niveaux) ne dépendent que de la spec 61. Ceux sur les modèles livrés et sur `niveaux_reflexion`
d'une entrée dépendent aussi de la spec 60 (lecture de l'entrée avant le profil).
"""

import contextlib
import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import agents, config, modeles
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

HAIKU = "anthropic:claude-haiku-5-5"  # livré, `reflexion_liee`, sans profil de niveaux
SONNET_ANTHROPIC = "anthropic:claude-sonnet-5-5"  # profil installé : `low` à `max`
SONNET_OPENROUTER = "openrouter:anthropic/claude-sonnet-5.5"  # livré, sans profil
DEEPSEEK = "deepseek:deepseek-chat"  # livré, sans niveau
GPT5 = "openai:gpt-5"  # profil installé : `minimal`, `low`, `medium`, `high`
REFLECHI = "openrouter:essai/reflechi"  # sans profil : niveaux par l'entrée seule
NIVEAUX = ["low", "medium", "high", "xhigh", "max"]
BETA = "thinking-binding-controls-2026-08-01"
LIAISON = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville"
AGENT = "analyste-leger"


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


def espion(n: int = 1) -> Espion:
    return Espion(messages=iter([AIMessage(content=f"Réponse {i}.") for i in range(n)]))


def fil(nom: str = "fil-61") -> RunnableConfig:
    return {"configurable": {"thread_id": nom}}


def tour(projet: Any, texte: str = "CA par ville ?", **etat: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": texte}], "projet": projet.id, **etat}


def un_tour(
    projet: Any, modele: str, monkeypatch: pytest.MonkeyPatch, **etat: Any
) -> tuple[Espion, dict[str, Any]]:
    """Un tour d'un fil neuf avec `modele` comme modèle retenu ; rend l'espion et l'état final."""
    monkeypatch.setattr(config, "MODEL", modele)
    faux = espion()
    resultat = build_agent(faux, InMemorySaver(), racine=projet.racine).invoke(
        tour(projet, **etat), fil()
    )
    return faux, resultat


def ecrire_manifeste(racine: Path, entrees: list[dict[str, Any]]) -> None:
    (racine / "modeles.json").write_text(json.dumps(entrees, ensure_ascii=False), encoding="utf-8")


def entree(id_: str, **en_plus: Any) -> dict[str, Any]:
    base = {"id": id_, "nom": f"Essai {id_}", "statut": "courant", "cache": "aucun"}
    return base | en_plus


def releve(resultat: dict[str, Any]) -> dict[str, Any]:
    """Le niveau retenu ou ignoré du tour, tel que le détail du tour le rapporte."""
    return resultat["detail_du_tour"]["modele"]["raisonnement"]


def ecrire_skill(dossier: Path, nom: str) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / f"{nom}.md").write_text(
        f"---\nname: {nom}\ndescription: Méthode {nom} pour les tests.\n---\nConsigne.\n",
        encoding="utf-8",
    )


@pytest.fixture(autouse=True)
def donnees(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dossier des données `tmp_path` (le projet y vit), aucun niveau réglé dans le harnais."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "")


# --- Envoi du niveau de la conversation ---------------------------------------------------------


def test_le_niveau_de_la_conversation_part_en_reasoning_effort_pour_un_modele_anthropic(
    projet, monkeypatch
):
    # Bug attrapé : `raisonnement` absent de `EtatConstat` (LangGraph jette la clé reçue), ou
    # `ChoixModele` ne lit que l'agent et le harnais : le niveau choisi dans l'interface ne part
    # jamais, et le fournisseur applique son défaut.
    faux, resultat = un_tour(projet, SONNET_ANTHROPIC, monkeypatch, raisonnement="high")

    assert len(faux.reglages) == 1
    assert faux.reglages[0]["reasoning_effort"] == "high"
    assert "reasoning" not in faux.reglages[0]
    assert releve(resultat) == {"niveau": "high", "ignore": False}


def test_le_niveau_de_la_conversation_part_en_reasoning_effort_imbrique_pour_openrouter(
    projet, monkeypatch
):
    # Bug attrapé : `reasoning_effort` envoyé à `ChatOpenRouter` (il attend `reasoning`) : le
    # niveau est perdu sans erreur, ou rejeté par l'API.
    faux, resultat = un_tour(projet, SONNET_OPENROUTER, monkeypatch, raisonnement="xhigh")

    assert len(faux.reglages) == 1
    assert faux.reglages[0]["reasoning"] == {"effort": "xhigh"}
    assert "reasoning_effort" not in faux.reglages[0]
    assert releve(resultat) == {"niveau": "xhigh", "ignore": False}


def test_le_nouveau_niveau_vaut_des_le_message_suivant_et_auto_n_envoie_plus_rien(
    projet, monkeypatch
):
    # Bug attrapé : le niveau du premier message reste collé au fil (lu une fois, ou mis en
    # cache avec le modèle) ; ou « Auto » (`None`) n'efface pas le niveau gardé par le point de
    # reprise et l'effort du tour d'avant repart.
    monkeypatch.setattr(config, "MODEL", SONNET_ANTHROPIC)
    faux = espion(3)
    agent = build_agent(faux, InMemorySaver(), racine=projet.racine)

    for niveau in ("high", "low", None):
        agent.invoke(tour(projet, raisonnement=niveau), fil())

    assert [r.get("reasoning_effort") for r in faux.reglages] == ["high", "low", None]


# --- Priorité -----------------------------------------------------------------------------------


def test_priorite_agent_puis_conversation_puis_harnais_et_rien_sans_aucun_des_trois(
    projet, monkeypatch
):
    # Bug attrapé : la conversation l'emporte sur l'agent (l'agent perd son réglage), le harnais
    # l'emporte sur la conversation (`or` dans le mauvais ordre), un agent qui ne fixe rien
    # masque la conversation, une chaîne vide de la conversation masque le harnais, ou un niveau
    # inventé part quand rien n'est réglé.
    ecrire_skill(projet.dossier / "skills", "methode-ventes")
    for nom, niveau in ((AGENT, "low"), ("analyste-neutre", None)):
        agents.definir(
            projet.racine,
            "projet",
            projet.id,
            nom,
            "Analyse rapide.",
            "methode-ventes",
            ["interroger"],
            raisonnement=niveau,
        )
    cas = [
        ("medium", {"agent_utilisateur": AGENT, "raisonnement": "high"}),
        ("medium", {"agent_utilisateur": "analyste-neutre", "raisonnement": "high"}),
        ("medium", {"raisonnement": "high"}),
        ("medium", {"raisonnement": None}),
        ("medium", {"raisonnement": ""}),
        ("", {}),
    ]
    vus = []
    for harnais, etat in cas:
        monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", harnais)
        faux, _ = un_tour(projet, SONNET_ANTHROPIC, monkeypatch, **etat)
        (reglage,) = faux.reglages
        vus.append(reglage.get("reasoning_effort"))

    assert vus == ["low", "high", "high", "medium", "medium", None]


# --- Niveau ignoré, valeur refusée --------------------------------------------------------------


def test_un_niveau_que_le_modele_ne_declare_pas_est_ignore_et_signale_dans_le_detail_du_tour(
    projet, monkeypatch
):
    # Bug attrapé : un niveau inconnu du modèle passé tel quel (erreur 400 du fournisseur), ou
    # écarté sans que le détail du tour le dise (l'utilisateur croit avoir réglé l'effort).
    faux, resultat = un_tour(projet, GPT5, monkeypatch, raisonnement="xhigh")

    assert len(faux.recus) == 1
    assert "reasoning_effort" not in faux.reglages[0]
    assert "xhigh" not in json.dumps(faux.reglages[0], default=str)
    assert releve(resultat) == {"niveau": None, "ignore": True}


def test_un_niveau_pose_pour_deepseek_chat_est_ignore_et_signale(projet, monkeypatch):
    # Bug attrapé : le manifeste livré déclare des niveaux à DeepSeek Chat (le fournisseur les
    # refuse), ou l'absence de niveau n'est pas signalée.
    faux, resultat = un_tour(projet, DEEPSEEK, monkeypatch, raisonnement="high")

    assert len(faux.recus) == 1
    assert "reasoning_effort" not in faux.reglages[0]
    assert "reasoning" not in faux.reglages[0]
    assert releve(resultat) == {"niveau": None, "ignore": True}


@pytest.mark.parametrize("valeur", ["minimal", "none", "MAX", "ultra", 3, ["high"]])
def test_une_valeur_hors_des_cinq_niveaux_est_refusee_sans_appel_au_modele(
    projet, monkeypatch, valeur
):
    # Bug attrapé : la valeur reçue de l'interface n'est pas contrôlée : `minimal` (que le profil
    # de gpt-5 déclare) ou une casse fantaisiste part au fournisseur, ou une valeur invalide est
    # traitée comme « ignorée » et le tour part quand même.
    monkeypatch.setattr(config, "MODEL", GPT5)
    faux = espion()
    agent = build_agent(faux, InMemorySaver(), racine=projet.racine)

    # Un refus par exception ou par réponse fixe est accepté (voir l'en-tête).
    with contextlib.suppress(Exception):
        agent.invoke(tour(projet, raisonnement=valeur), fil())

    assert faux.recus == []
    assert faux.reglages == []


# --- Niveaux d'un modèle : entrée du manifeste, puis profil -------------------------------------


def test_les_niveaux_de_l_entree_l_emportent_sur_ceux_du_profil(projet, monkeypatch):
    # Bug attrapé : `niveau_retenu` lit encore le profil du paquet seul : un niveau retiré par
    # l'entrée part quand même (erreur 400), ou un niveau déclaré par l'entrée d'un modèle sans
    # profil est ignoré.
    ecrire_manifeste(
        projet.racine,
        [entree(GPT5, niveaux_reflexion=["low"]), entree(REFLECHI, niveaux_reflexion=NIVEAUX)],
    )

    retire, resultat_retire = un_tour(projet, GPT5, monkeypatch, raisonnement="high")
    garde, _ = un_tour(projet, GPT5, monkeypatch, raisonnement="low")
    sans_profil, resultat_sans_profil = un_tour(projet, REFLECHI, monkeypatch, raisonnement="max")

    assert "reasoning_effort" not in retire.reglages[0]
    assert releve(resultat_retire) == {"niveau": None, "ignore": True}
    assert garde.reglages[0]["reasoning_effort"] == "low"
    assert sans_profil.reglages[0]["reasoning"] == {"effort": "max"}
    assert releve(resultat_sans_profil) == {"niveau": "max", "ignore": False}


def test_les_trois_modeles_livres_declarent_les_niveaux_attendus():
    # Bug attrapé : `modeles.json` livré sans `niveaux_reflexion` (le niveau reste ignoré pour
    # les trois modèles, défaut de la spec 33), avec un défaut faux, ou qui prête des niveaux à
    # DeepSeek Chat.
    haiku = modeles.entree_du_manifeste(HAIKU)
    sonnet = modeles.entree_du_manifeste(SONNET_OPENROUTER)
    deepseek = modeles.entree_du_manifeste(DEEPSEEK)
    assert haiku is not None and sonnet is not None and deepseek is not None

    assert (haiku["niveaux_reflexion"], haiku["reflexion_defaut"]) == (NIVEAUX, "medium")
    assert (sonnet["niveaux_reflexion"], sonnet["reflexion_defaut"]) == (NIVEAUX, "high")
    assert deepseek.get("niveaux_reflexion") in (None, [])
    assert deepseek.get("reflexion_defaut") is None
    assert modeles.niveau_retenu(HAIKU, "max") == {"niveau": "max", "ignore": False}
    assert modeles.niveau_retenu(SONNET_OPENROUTER, "low") == {"niveau": "low", "ignore": False}
    assert modeles.niveau_retenu(DEEPSEEK, "low") == {"niveau": None, "ignore": True}


# --- Réflexion liée (spec 58) -------------------------------------------------------------------


def reponses_avec_outil() -> list[AIMessage]:
    """Un appel d'outil puis une réponse finale : deux appels au modèle dans le même tour."""
    args = {"sql": PAR_VILLE, "id": "ventes-61", "description": "Ventes par ville"}
    appel = {"name": "interroger", "args": args, "id": "t1", "type": "tool_call"}
    return [
        AIMessage(content="Je calcule.", tool_calls=[appel]),
        AIMessage(content="Paris 420, Lyon 310, Lille 180."),
    ]


@pytest.mark.parametrize(
    ("modele", "manifeste"),
    [
        (HAIKU, None),  # entrée livrée (spec 58 et 61)
        (SONNET_ANTHROPIC, [entree(SONNET_ANTHROPIC, cache="explicite", reflexion_liee=True)]),
    ],
)
def test_un_modele_anthropic_a_reflexion_liee_recoit_le_niveau_et_la_liaison(
    projet, monkeypatch, modele, manifeste
):
    # Bug attrapé : le niveau remplace `model_settings` au lieu de s'y ajouter (la liaison de la
    # spec 58 disparaît, le second tour échoue en 400), ou la liaison écrase le niveau, ou l'un
    # des deux manque au second appel du tour.
    if manifeste is not None:
        ecrire_manifeste(projet.racine, manifeste)
    monkeypatch.setattr(config, "MODEL", modele)
    faux = Espion(messages=iter(reponses_avec_outil()))

    build_agent(faux, InMemorySaver(), racine=projet.racine).invoke(
        tour(projet, raisonnement="high"), fil()
    )

    assert len(faux.reglages) == 2
    for reglage in faux.reglages:
        assert reglage["reasoning_effort"] == "high"
        assert reglage["thinking"] == LIAISON
        assert reglage["betas"].count(BETA) == 1


# --- Liste des modèles --------------------------------------------------------------------------


def test_la_liste_des_modeles_rend_les_niveaux_et_le_defaut_de_chaque_modele(tmp_path):
    # Bug attrapé : l'interface ne reçoit que les niveaux du profil (le sélecteur n'apparaît pas
    # pour Haiku ou Sonnet par OpenRouter), ou ne reçoit pas le défaut du fournisseur (« Auto »
    # sans « (Moyenne) »), ou une entrée de l'utilisateur perd son défaut à la lecture.
    ecrire_manifeste(
        tmp_path,
        [
            entree(REFLECHI, niveaux_reflexion=["low", "high"], reflexion_defaut="low"),
            entree(SONNET_ANTHROPIC, cache="explicite"),
        ],
    )

    sortie = build_graphe_projet(tmp_path).invoke({"action": "lister_modeles"})

    assert sortie["ok"] is True, sortie
    par_id = {m["id"]: m for m in sortie["resultat"]["modeles"]}
    attendus = {
        HAIKU: (NIVEAUX, "medium"),
        SONNET_OPENROUTER: (NIVEAUX, "high"),
        DEEPSEEK: ([], None),
        REFLECHI: (["low", "high"], "low"),
        SONNET_ANTHROPIC: (NIVEAUX, "high"),  # spec 82 : défaut de sa fiche relevée
    }
    for id_, (niveaux, defaut) in attendus.items():
        rendu = par_id[id_]
        assert rendu["capacites"]["niveaux_raisonnement"] == niveaux, id_
        assert rendu.get("reflexion_defaut") == defaut, id_
