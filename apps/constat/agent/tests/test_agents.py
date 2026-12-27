"""Spec 20, partie 2 (agents de l'utilisateur), son durcissement (revue du 2026-11-14) et la
spec 33 (modèle et niveau de raisonnement d'un agent) : `constat.agents`, par les actions du
graphe `projet`, par `modeles.retenu` et par un tour du graphe `agent`.

Formes imposées : actions `definir_agent` (`portee`, `projet`, `nom`, `description`, `skill`,
`outils`, `modele` et `raisonnement` facultatifs), `supprimer_agent`, `lister_agents` (chaque
agent porte sa `portee`) ; le message fixe d'un agent indisponible est un `AIMessage` qui nomme
l'agent ; le modèle d'un agent est créé par `constat.agents.init_chat_model`, remplacé ici.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import agents, config, connexions, modeles
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

CONSIGNE_AGENT = "CONSIGNE-AGENT-QZX : commence par le total du trimestre."
TOUS_LES_OUTILS = ["interroger", "composer_support", "memoriser", "enregistrer"]
ID_A = "openrouter:essai/modele-a"
ID_B = "openrouter:essai/modele-b"
ID_C = "openrouter:essai/modele-c"
# Modèle réel dont le paquet `langchain_openai` installe un profil avec niveaux de raisonnement.
ID_RAISONNE = "openai:gpt-5"
MODELES = [ID_A, ID_B, ID_C, ID_RAISONNE]


# --- Faux modèles -------------------------------------------------------------------------------


class ModeleEspion(BaseChatModel):
    """Rend « Réponse de <nom>. ». Garde le nombre d'appels et les arguments de `bind_tools` et
    de `_generate` (où le niveau de raisonnement peut passer)."""

    nom: str = "defaut"
    appels: int = 0
    recus: list[list[BaseMessage]] = Field(default_factory=list)
    kwargs_bind: list[dict[str, Any]] = Field(default_factory=list)
    kwargs_generate: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "faux-modele-espion"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleEspion":
        self.kwargs_bind.append(dict(kwargs))
        return self

    def _generate(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
    ) -> ChatResult:
        self.appels += 1
        self.recus.append(list(messages))
        self.kwargs_generate.append(dict(kwargs))
        reponse = AIMessage(content=f"Réponse de {self.nom}.")
        return ChatResult(generations=[ChatGeneration(message=reponse)])


class Fabrique:
    """Remplace `init_chat_model` : un faux modèle par nom demandé, créé une fois."""

    def __init__(self) -> None:
        self.creations: list[tuple[str, dict[str, Any]]] = []
        self.modeles: dict[str, ModeleEspion] = {}

    def __call__(self, *args: Any, **kwargs: Any) -> ModeleEspion:
        nom = str(args[0] if args else kwargs.get("model"))
        self.creations.append((nom, dict(kwargs)))
        return self.modeles.setdefault(nom, ModeleEspion(nom=nom))

    def niveau_vu(self, nom: str, niveau: str) -> bool:
        assert nom in self.modeles, f"Le modèle {nom} n'a jamais été demandé à init_chat_model."
        modele = self.modeles[nom]
        creations = [kwargs for demande, kwargs in self.creations if demande == nom]
        return niveau in valeurs([*creations, *modele.kwargs_bind, *modele.kwargs_generate])


def valeurs(objet: Any) -> list[Any]:
    """Toutes les valeurs feuilles d'une structure imbriquée (dicts, listes)."""
    if isinstance(objet, dict):
        return [v for x in objet.values() for v in valeurs(x)]
    if isinstance(objet, list | tuple):
        return [v for x in objet for v in valeurs(x)]
    return [objet]


# --- Outils communs -----------------------------------------------------------------------------


def question(texte: str, projet: str, agent: str | None) -> dict:
    entree: dict = {"messages": [{"role": "user", "content": texte}], "projet": projet}
    if agent is not None:
        entree["agent_utilisateur"] = agent
    return entree


def reussite(sortie: dict) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def echec(sortie: dict) -> str:
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip()
    return sortie["erreur"]


def definition(**surcharges: Any) -> dict:
    valeurs_: dict[str, Any] = {
        "action": "definir_agent",
        "portee": "projet",
        "nom": "analyste-sobre",
        "description": "Analyse sans support.",
        "skill": "methode-ventes",
        "outils": ["interroger"],
    }
    valeurs_.update(surcharges)
    return valeurs_


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def ecrire_skill(dossier: Path, nom: str, consignes: str) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / f"{nom}.md").write_text(
        f"---\nname: {nom}\ndescription: Méthode {nom} pour les tests.\n---\n{consignes}\n",
        encoding="utf-8",
    )


def ecrire_agent(projet, nom: str, texte: str) -> None:
    dossier = projet.dossier / "agents"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / f"{nom}.json").write_text(texte, encoding="utf-8")


def agent_valide(nom: str) -> dict[str, Any]:
    return {
        "nom": nom,
        "description": "Analyse sans support.",
        "skill": "methode-ventes",
        "outils": ["interroger"],
    }


def max_agent_octets() -> int:
    return int(getattr(config, "MAX_AGENT_KO", 16)) * 1024


def trop_imbrique() -> str:
    """Sous le plafond de taille (un octet par niveau), mais assez profond pour que
    `json.loads` lève `RecursionError` : seul le rattrapage de cette erreur le rend absent."""
    texte = "[" * (max_agent_octets() - 100)
    assert len(texte.encode()) <= max_agent_octets()
    with pytest.raises(RecursionError):
        json.loads(texte)
    return texte


FICHIERS_HOSTILES: dict[str, Callable[[], str]] = {
    "trop-imbrique": trop_imbrique,
    "trop-gros": lambda: json.dumps(agent_valide("trop-gros")) + " " * (max_agent_octets() + 1),
}


# --- Fixtures -----------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def reglages(projet, monkeypatch):
    """Dossier des données du projet de test, une liste fermée de modèles permis, le skill
    `methode-ventes` du projet et aucun niveau de raisonnement général."""
    monkeypatch.setattr(config, "DATA_DIR", projet.racine, raising=False)
    monkeypatch.setattr(config, "MODELES_PERMIS", list(MODELES), raising=False)
    # Spec 72 : seuls les modèles d'un fournisseur connecté sont permis.
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-essai-agents-qzx")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-oai-essai-agents-qzx")
    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "", raising=False)
    ecrire_skill(projet.dossier / "skills", "methode-ventes", CONSIGNE_AGENT)


@pytest.fixture
def graphe(projet):
    return build_graphe_projet(projet.racine)


@pytest.fixture
def fabrique(monkeypatch: pytest.MonkeyPatch) -> Fabrique:
    faux = Fabrique()
    monkeypatch.setattr(agents, "init_chat_model", faux)
    # Spec 72 : `openai:<modèle>` passe par le pilote `compatible`, plus par `init_chat_model`.
    monkeypatch.setattr(
        connexions, "creer_modele", lambda cx, id_, **kw: faux(f"{cx['nom']}:{id_}", **kw)
    )
    return faux


# --- definir_agent, lister_agents, supprimer_agent ----------------------------------------------


def test_definir_agent_ecrit_l_agent_que_lister_rend_avec_sa_portee_le_projet_l_emportant(
    graphe, projet
):
    # Bug attrapé : l'action est absente ou n'écrit pas l'agent ; sans la portée, l'interface ne
    # sait quoi passer à `supprimer_agent` ; le global est lu après le projet et l'écrase.
    ecrire_skill(projet.racine / "skills", "methode-ventes", CONSIGNE_AGENT)
    reussite(graphe.invoke({"projet": projet.id, **definition(modele=ID_A)}))
    reussite(graphe.invoke({"projet": projet.id, **definition(portee="global", nom="commun")}))
    reussite(
        graphe.invoke(
            {
                "projet": projet.id,
                **definition(portee="global", description="Global.", outils=TOUS_LES_OUTILS),
            }
        )
    )

    liste = reussite(graphe.invoke({"action": "lister_agents", "projet": projet.id}))

    assert {a["nom"]: a["portee"] for a in liste} == {
        "analyste-sobre": "projet",
        "commun": "global",
    }
    (sobre,) = [a for a in liste if a["nom"] == "analyste-sobre"]
    assert (sobre["skill"], sobre["outils"], sobre["modele"]) == (
        "methode-ventes",
        ["interroger"],
        ID_A,
    )
    assert sobre["description"] == "Analyse sans support."
    assert agents.lire(projet.racine, projet.id, "analyste-sobre")["outils"] == ["interroger"]


REFUS: dict[str, dict[str, Any]] = {
    "nom-chemin": {"nom": "../analyste"},
    "skill-inconnu": {"skill": "methode-absente"},
    "outil-inconnu": {"outils": ["interroger", "lire_fichier"]},
    "liste-vide": {"outils": []},
    "modele-hors-liste": {"modele": "openai:modele-hors-liste"},
    "description-201": {"description": "d" * 201},
}


@pytest.mark.parametrize("surcharge", list(REFUS.values()), ids=list(REFUS))
def test_definir_agent_refuse_une_definition_invalide_et_n_ecrit_rien(graphe, projet, surcharge):
    # Bug attrapé : un agent qui ajoute un outil, vise un modèle non permis ou un skill absent
    # est enregistré, puis élargit ou casse la conversation.
    avant = instantane(projet.racine)

    erreur = echec(graphe.invoke({"projet": projet.id, **definition(**surcharge)}))

    assert "Action inconnue" not in erreur
    assert instantane(projet.racine) == avant


def test_creer_un_agent_refuse_un_nom_pris_dans_la_meme_portee_seulement(graphe, projet):
    # Bug attrapé : « Nouvel agent » remplace le fichier d'un agent du même nom ; ou un projet ne
    # peut plus avoir son agent du même nom qu'un agent global.
    ecrire_skill(projet.racine / "skills", "methode-ventes", CONSIGNE_AGENT)
    reussite(graphe.invoke({"projet": projet.id, **definition(portee="global")}))
    avant = instantane(projet.racine)

    pris = definition(portee="global", description="Un autre.", creation=True)
    assert "déjà pris" in echec(graphe.invoke({"projet": projet.id, **pris}))
    assert instantane(projet.racine) == avant

    reussite(graphe.invoke({"projet": projet.id, **definition(creation=True)}))
    # Sans l'argument : une modification, comme avant.
    reussite(graphe.invoke({"projet": projet.id, **definition(description="Modifié.")}))
    lu = agents.lire(projet.racine, projet.id, "analyste-sobre")
    assert (lu["portee"], lu["description"]) == ("projet", "Modifié.")


# --- Agent indisponible -------------------------------------------------------------------------


def test_un_agent_supprime_repond_un_message_fixe_sans_appel_au_modele(graphe, projet, faux_modele):
    # Bug attrapé : un agent supprimé retombe en silence sur l'analyste par défaut (avec tous
    # les outils), ou le tour plante.
    reussite(graphe.invoke({"projet": projet.id, **definition()}))
    reussite(
        graphe.invoke(
            {
                "action": "supprimer_agent",
                "portee": "projet",
                "projet": projet.id,
                "nom": "analyste-sobre",
            }
        )
    )
    faux = faux_modele("Ne devrait pas répondre.")

    resultat = build_agent(faux, racine=projet.racine).invoke(
        question("CA par ville ?", projet.id, "analyste-sobre")
    )

    assert faux.appels == 0
    dernier = resultat["messages"][-1]
    assert isinstance(dernier, AIMessage)
    assert "analyste-sobre" in str(dernier.content)


@pytest.mark.parametrize("nom", list(FICHIERS_HOSTILES), ids=list(FICHIERS_HOSTILES))
def test_un_fichier_d_agent_trop_imbrique_ou_trop_gros_vaut_absent_a_la_liste_et_au_tour(
    projet, faux_modele, nom
):
    # Bug attrapé : `json.loads` sur un fichier imbriqué lève `RecursionError` (la liste entière
    # plante, ou une trace de pile part vers l'interface), ou un fichier hors plafond est lu en
    # mémoire, accepté et le modèle appelé.
    ecrire_agent(projet, nom, FICHIERS_HOSTILES[nom]())
    ecrire_agent(projet, "agent-sain", json.dumps(agent_valide("agent-sain")))
    faux = faux_modele("Ne devrait pas répondre.")

    liste = agents.lister(projet.racine, projet.id)
    resultat = build_agent(faux, racine=projet.racine).invoke(question("CA ?", projet.id, nom))

    assert [a["nom"] for a in liste] == ["agent-sain"]
    assert faux.appels == 0
    dernier = resultat["messages"][-1]
    assert isinstance(dernier, AIMessage)
    assert nom in str(dernier.content)
    assert "Traceback" not in str(dernier.content)


# --- Modèle et niveau de raisonnement de l'agent (spec 33) --------------------------------------


def test_le_niveau_de_l_agent_l_emporte_sur_le_reglage_et_lister_agents_le_rend(
    graphe, projet, fabrique, monkeypatch
):
    # Bug attrapé : `raisonnement` de l'agent est refusé, perdu à l'écriture, ou écrasé par le
    # réglage général.
    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "low", raising=False)
    reussite(
        graphe.invoke({"projet": projet.id, **definition(modele=ID_RAISONNE, raisonnement="high")})
    )

    liste = reussite(graphe.invoke({"action": "lister_agents", "projet": projet.id}))
    defaut = ModeleEspion(nom="defaut")
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)
    agent.invoke(
        question("CA ?", projet.id, "analyste-sobre"), {"configurable": {"thread_id": "fil-1"}}
    )

    assert [a["raisonnement"] for a in liste] == ["high"]
    assert defaut.appels == 0
    assert fabrique.modeles[ID_RAISONNE].appels == 1
    assert fabrique.niveau_vu(ID_RAISONNE, "high")
    assert not fabrique.niveau_vu(ID_RAISONNE, "low")


def test_le_modele_d_un_agent_l_emporte_sur_le_fil_et_un_agent_sans_modele_laisse_le_fil(
    graphe, projet
):
    # Bug attrapé : l'ordre agent, fil, projet est faux, ou un agent sans `modele` impose le
    # défaut ou saute le fil pour prendre le modèle du projet.
    reussite(
        graphe.invoke({"action": "definir_modele_projet", "projet": projet.id, "modele": ID_C})
    )
    reussite(graphe.invoke({"projet": projet.id, **definition(modele=ID_A)}))

    avec = modeles.retenu(
        projet.racine, projet.id, modele_fil=ID_B, agent_utilisateur="analyste-sobre"
    )
    reussite(graphe.invoke({"projet": projet.id, **definition()}))
    sans = modeles.retenu(
        projet.racine, projet.id, modele_fil=ID_B, agent_utilisateur="analyste-sobre"
    )

    assert avec == {"modele": ID_A, "origine": "agent"}
    assert sans == {"modele": ID_B, "origine": "fil"}
