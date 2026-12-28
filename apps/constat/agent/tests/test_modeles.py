"""Modèles et coût (spec 33, `constat.modeles`) : manifeste, gardes, choix du modèle, niveau de
raisonnement, usage, journal, `lire_usage`, `tester_cle` et réglages par défaut.

Le dossier des données est `tmp_path` (celui de la fixture `projet`), avec un `modeles.json` de
l'utilisateur qui déclare les modèles des tests. La fabrique remplace `init_chat_model` dans les
modules qui créent un modèle : un espion par `id`, qui garde ce qu'il reçoit. Les profils sont
ceux que LangChain installe (`openrouter:deepseek/...-70b` sans outils, `openai:gpt-5` avec
niveaux de raisonnement) ; un `id` inventé n'en a pas.
"""

import importlib.util
import json
import math
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolCall
from langchain_core.messages.ai import InputTokenDetails, UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import agents, assistant, config, connexions, modeles
from constat.assistant import build_assistant
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)
# Champs d'une ligne du journal d'usage (`support` seul est facultatif).
CHAMPS = ("date", "projet", "modele", "entree", "cache_lu", "sortie", "cout", "origine", "support")
CLES_JOURNAL = {*CHAMPS, "fil", "graphe", "cache_ecrit"}
SECRET = "zQ9xKw3VbN7mTr5LpD2fHs8CjY4a"
PRIX = {"entree": 3.0, "cache_lu": 0.3, "sortie": 15.0}
ID_PRIX = "openrouter:essai/avec-prix"
ID_A = "openrouter:essai/modele-a"
ID_B = "openrouter:essai/modele-b"
ID_C = "openrouter:essai/modele-c"
ID_ANCIEN = "openrouter:essai/ancien"
ID_HORS_LISTE = "openrouter:essai/hors-liste"
ID_SANS_PROFIL = "openrouter:essai/sans-profil"
ID_SANS_OUTILS = "openrouter:deepseek/deepseek-r1-distill-llama-70b"
ID_AVEC_OUTILS = "openrouter:anthropic/claude-sonnet-4.6"
ID_RAISONNE = "openai:gpt-5"
ID_OR_BON = "openrouter:essai/bon-marche"
ID_DS_BON = "deepseek:essai-bon-marche"


class ModeleEspion(BaseChatModel):
    """Rend les réponses prévues, puis « Réponse de <nom>. ». Garde appels, messages, schémas
    d'outils et arguments de `bind_tools` et de `_generate`. `erreur` : chaque appel la lève."""

    reponses: list[AIMessage] = Field(default_factory=list)
    nom: str = "defaut"
    erreur: Any = None
    appels: int = 0
    recus: list[list[BaseMessage]] = Field(default_factory=list)
    schemas: list[list[dict[str, Any]]] = Field(default_factory=list)
    kwargs_bind: list[dict[str, Any]] = Field(default_factory=list)
    kwargs_generate: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "faux-modele-espion"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleEspion":
        self.schemas.append([convert_to_openai_tool(t) for t in tools])
        self.kwargs_bind.append(dict(kwargs))
        return self

    def _generate(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
    ) -> ChatResult:
        self.appels += 1
        self.recus.append(list(messages))
        self.kwargs_generate.append(dict(kwargs))
        if self.erreur is not None:
            raise self.erreur
        reponse = self.reponses.pop(0) if self.reponses else message(f"Réponse de {self.nom}.")
        return ChatResult(generations=[ChatGeneration(message=reponse)])


class Fabrique:
    """Remplace `init_chat_model` : un espion par nom demandé, créé une fois."""

    def __init__(self) -> None:
        self.creations: list[tuple[str, dict[str, Any]]] = []
        self.modeles: dict[str, ModeleEspion] = {}
        self.erreur_commune: Exception | None = None

    def __call__(self, nom: str, **kwargs: Any) -> ModeleEspion:
        self.creations.append((nom, dict(kwargs)))
        if nom not in self.modeles:
            self.modeles[nom] = ModeleEspion(nom=nom, erreur=self.erreur_commune)
        return self.modeles[nom]

    def invoques(self) -> set[str]:
        return {nom for nom, modele in self.modeles.items() if modele.appels}

    def modele(self, nom: str) -> ModeleEspion:
        assert nom in self.modeles, f"Le modèle {nom} n'a jamais été demandé à init_chat_model."
        return self.modeles[nom]


class FournisseurError(Exception):
    """Erreur HTTP d'un client de fournisseur : `status_code` est lu par `erreurs.classer`."""

    def __init__(self, texte: str, status_code: int) -> None:
        super().__init__(texte)
        self.status_code = status_code


def message(
    texte: str = "",
    *,
    entree: int | None = None,
    sortie: int = 0,
    cache_lu: int | None = None,
    appels: tuple[ToolCall, ...] = (),
) -> AIMessage:
    """Réponse du modèle. `entree` : tous les tokens d'entrée, cache compris."""
    usage: UsageMetadata | None = None
    if entree is not None:
        usage = UsageMetadata(input_tokens=entree, output_tokens=sortie, total_tokens=entree)
        if cache_lu is not None:
            usage["input_token_details"] = InputTokenDetails(cache_read=cache_lu)
    return AIMessage(content=texte, tool_calls=list(appels), usage_metadata=usage)


def appel(nom: str, args: dict[str, Any]) -> ToolCall:
    return ToolCall(name=nom, args=args, id="appel-1", type="tool_call")


def entree_manifeste(
    id_: str, statut: str = "courant", prix: dict[str, float] | None = None, cache: str = "aucun"
) -> dict[str, Any]:
    entree: dict[str, Any] = {"id": id_, "nom": f"Nom de {id_}", "statut": statut, "cache": cache}
    return entree | ({"prix": prix} if prix is not None else {})


MANIFESTE_TESTS = [
    entree_manifeste(ID_PRIX, prix=PRIX, cache="explicite"),
    entree_manifeste("openrouter:essai/gratuit", prix={"entree": 0.0, "sortie": 0.0}),
    *(entree_manifeste(i) for i in (ID_A, ID_B, ID_C, ID_SANS_PROFIL, ID_SANS_OUTILS)),
    *(entree_manifeste(i) for i in (ID_AVEC_OUTILS, ID_RAISONNE)),
    entree_manifeste(ID_ANCIEN, statut="ancien"),
]


def ecrire_manifeste(racine: Path, entrees: Any) -> None:
    (racine / "modeles.json").write_text(json.dumps(entrees, ensure_ascii=False), encoding="utf-8")


def livres() -> list[dict[str, Any]]:
    return json.loads(modeles.CHEMIN_LIVRE.read_text(encoding="utf-8"))


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip()
    return sortie["erreur"]


def question(texte: str, projet: str, **etat: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": texte}], "projet": projet, **etat}


def fil(nom: str = "fil-1") -> Any:
    return {"configurable": {"thread_id": nom}}


def dernier_texte(resultat: dict[str, Any]) -> str:
    return str(resultat["messages"][-1].content)


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes()
        for p in sorted(chemin.rglob("*"))
        if p.is_file() and p.name != "usage.jsonl"
    }


def valeurs(objet: Any) -> list[Any]:
    """Toutes les valeurs feuilles d'une structure imbriquée (dicts, listes)."""
    if isinstance(objet, dict):
        return [v for x in objet.values() for v in valeurs(x)]
    if isinstance(objet, list | tuple):
        return [v for x in objet for v in valeurs(x)]
    return [objet]


def niveau_vu(fabrique: Fabrique, nom: str, niveau: str) -> bool:
    """Le niveau figure comme valeur à la création, à `bind_tools` ou à `_generate`."""
    modele = fabrique.modele(nom)
    creations = [kwargs for demande, kwargs in fabrique.creations if demande == nom]
    return niveau in valeurs([*creations, *modele.kwargs_bind, *modele.kwargs_generate])


@pytest.fixture(autouse=True)
def donnees(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dossier des données, manifeste de l'utilisateur, modèle par défaut et modèles permis."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "MODEL", ID_PRIX)
    permis = [e["id"] for e in MANIFESTE_TESTS if e["statut"] == "courant"]
    monkeypatch.setattr(config, "MODELES_PERMIS", permis)
    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "")
    monkeypatch.setattr(config, "BUDGET_COUT_PAR_FIL", None)
    ecrire_manifeste(tmp_path, MANIFESTE_TESTS)


@pytest.fixture
def fabrique(monkeypatch: pytest.MonkeyPatch) -> Fabrique:
    faux = Fabrique()
    for module in (agents, assistant, modeles):
        monkeypatch.setattr(module, "init_chat_model", faux)
    # Spec 72 : `openai:<modèle>` passe par le pilote `compatible`, plus par `init_chat_model`.
    monkeypatch.setattr(
        connexions, "creer_modele", lambda cx, id_, **kw: faux(f"{cx['nom']}:{id_}", **kw)
    )
    return faux


@pytest.fixture
def defaut() -> ModeleEspion:
    return ModeleEspion(nom="defaut")


@pytest.fixture
def graphe(projet) -> Any:
    return build_graphe_projet(projet.racine)


@pytest.fixture
def skills(projet) -> None:
    dossier = projet.dossier / "skills"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "methode-ventes.md").write_text(
        "---\nname: methode-ventes\ndescription: Méthode pour les tests.\n---\nConsigne.\n",
        encoding="utf-8",
    )


def definir_agent(graphe: Any, projet: Any, nom: str, modele: str) -> dict[str, Any]:
    entree = {"action": "definir_agent", "projet": projet.id, "portee": "projet", "nom": nom}
    entree |= {"description": "Analyse.", "skill": "methode-ventes", "outils": ["interroger"]}
    return graphe.invoke(entree | {"modele": modele})


def definir_modele_projet(graphe: Any, projet: Any, modele: str) -> dict[str, Any]:
    return graphe.invoke({"action": "definir_modele_projet", "projet": projet.id, "modele": modele})


# --- Manifeste ----------------------------------------------------------------------------------


def test_le_manifeste_et_les_profils_livres_se_lisent():
    # Bug attrapé : un `modeles.json` livré avec une entrée invalide casserait le serveur au
    # premier chargement ; `profil` lit un module privé (`langchain_<f>.data._profiles`) qui,
    # le jour où il change, rend tous les profils `None` sans bruit.
    entrees = livres()

    assert [e["id"] for e in modeles.valider(entrees)] == [e["id"] for e in entrees]
    assert len({e["id"] for e in entrees}) == len(entrees)
    assert any(e["statut"] == "courant" for e in entrees)
    assert {e["statut"] for e in entrees} <= {"courant", "ancien"}
    assert {e["cache"] for e in entrees} <= {"explicite", "automatique", "aucun"}
    for fournisseur in ("openrouter", "deepseek"):
        registre = importlib.import_module(f"langchain_{fournisseur}.data._profiles")._PROFILES
        assert isinstance(registre, dict) and registre
        profil = modeles.profil(f"{fournisseur}:{next(iter(registre))}")
        assert isinstance(profil, dict) and profil, fournisseur


def test_valider_garde_les_entrees_conformes_et_refuse_la_premiere_invalide_avec_son_nom():
    # Bug attrapé : le contrôle exige un prix ou un `cache_lu` ; ou une entrée sans `id`, au
    # `cache` ou au `statut` inconnu est acceptée, et l'erreur n'apparaît qu'au premier appel du
    # modèle, sans dire quelle entrée est en cause.
    conformes = [
        entree_manifeste("openrouter:essai/sans-prix"),
        entree_manifeste("openrouter:essai/sans-cache-lu", prix={"entree": 1.0, "sortie": 2.0}),
    ]
    assert [e["id"] for e in modeles.valider(conformes)] == [e["id"] for e in conformes]
    fautive = entree_manifeste("openrouter:essai/fautif", prix=PRIX) | {"nom": "Fautif QZX"}
    for surcharge in ({"id": None}, {"cache": "magique"}, {"statut": "bientot"}):
        entree = {k: v for k, v in (fautive | surcharge).items() if v is not None}
        with pytest.raises(ValueError, match="Fautif QZX"):
            modeles.valider([entree_manifeste(ID_A), entree])


@given(prix=st.one_of(st.floats(), st.integers(-3, 3), st.booleans(), st.just("1")))
def test_un_prix_est_un_nombre_fini_positif_ou_nul_en_dollars_par_million(prix: Any):
    # Bug attrapé : un prix négatif, infini, booléen ou en texte accepté (coût faux) ; ou un prix
    # de 0 (modèle gratuit) refusé comme s'il était négatif.
    entree = entree_manifeste("openrouter:essai/fautif", prix={"entree": prix, "sortie": 1.0})
    valide = (
        isinstance(prix, int | float) and not isinstance(prix, bool) and math.isfinite(prix)
    ) and prix >= 0
    if valide:
        assert modeles.valider([entree])[0]["prix"]["entree"] == float(prix)
    else:
        with pytest.raises(ValueError, match="Nom de openrouter:essai/fautif"):
            modeles.valider([entree])


def test_lister_modeles_rend_profils_connexions_et_fichier_de_l_utilisateur(
    graphe, tmp_path, monkeypatch
):
    # Bug attrapé : un profil absent lu comme « sans outils » ; les modèles des connexions absents
    # ou munis d'un prix ou d'un cache inventés ; le seuil de relais figé à l'import ; l'entrée de
    # l'utilisateur double celle du harnais au lieu de la remplacer ; un fichier mal formé fait
    # planter la liste ou est ignoré sans que l'interface le sache.
    monkeypatch.setattr(config, "SEUIL_RELAIS_TOKENS", 12_345)
    qwen = {"id": "qwen2.5", "nom": "Qwen", "outils": True}
    gemma = {"id": "gemma-chat", "nom": "Gemma", "outils": False}
    (tmp_path / "connexions.json").write_text(
        json.dumps(
            [{"nom": "local", "adresse": "http://localhost:11434/v1", "modeles": [qwen, gemma]}]
        ),
        encoding="utf-8",
    )
    resultat = reussite(graphe.invoke({"action": "lister_modeles"}))
    par_id = {m["id"]: m for m in resultat["modeles"]}
    assert resultat["seuil_relais_tokens"] == 12_345
    assert par_id[ID_SANS_PROFIL]["capacites_inconnues"] is True
    assert par_id[ID_AVEC_OUTILS]["capacites_inconnues"] is False
    assert par_id[ID_AVEC_OUTILS]["capacites"]["appel_outils"] is True
    assert par_id[ID_SANS_OUTILS]["capacites"]["appel_outils"] is False
    assert (par_id["local:qwen2.5"]["cache"], par_id["local:qwen2.5"].get("prix")) == (
        "aucun",
        None,
    )
    assert par_id["local:qwen2.5"]["capacites"]["appel_outils"] is True
    assert par_id["local:gemma-chat"]["capacites"]["appel_outils"] is False
    (tmp_path / "connexions.json").unlink()

    harnais = livres()
    corrigee = entree_manifeste(harnais[0]["id"], prix={"entree": 99.0, "sortie": 98.0})
    ecrire_manifeste(
        tmp_path,
        [corrigee | {"nom": "Nom corrigé QZX"}, entree_manifeste("openrouter:essai/nouveau")],
    )
    resultat = reussite(graphe.invoke({"action": "lister_modeles"}))
    par_id = {m["id"]: m for m in resultat["modeles"]}
    assert len(resultat["modeles"]) == len(harnais) + 1
    assert par_id[harnais[0]["id"]]["prix"]["entree"] == 99.0
    assert par_id[harnais[0]["id"]]["nom"] == "Nom corrigé QZX"
    assert "openrouter:essai/nouveau" in par_id
    assert resultat["fichier_utilisateur"] == "lu"
    for autre in harnais[1:]:
        assert par_id[autre["id"]]["prix"] == autre.get("prix")

    for contenu in ("{pas du json", '{"id": "pas une liste"}', None):
        if contenu is None:
            (tmp_path / "modeles.json").unlink()
        else:
            (tmp_path / "modeles.json").write_text(contenu, encoding="utf-8")
        resultat = reussite(graphe.invoke({"action": "lister_modeles"}))
        assert sorted(m["id"] for m in resultat["modeles"]) == sorted(e["id"] for e in harnais)
        assert resultat["fichier_utilisateur"] == ("absent" if contenu is None else "illisible")


# --- Gardes et choix du modèle ------------------------------------------------------------------


def test_le_modele_du_projet_ou_d_un_agent_doit_etre_permis_et_appeler_des_outils(
    graphe, projet, skills, fabrique, defaut, monkeypatch
):
    # Bug attrapé : un modèle sans outils, hors liste ou `ancien` est écrit (la conversation ne
    # peut plus interroger, ou échoue chez le fournisseur) ; la garde refuse tout (profil lu à
    # l'envers, profil absent pris pour « sans outils ») ; l'écriture perd `id`, `nom` ou
    # `cree_le`, ou le modèle du projet ne peut plus être retiré.
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)  # spec 72 : OpenRouter connecté
    fiche = projet.dossier / "projet.json"
    avant = json.loads(fiche.read_text(encoding="utf-8"))
    reussite(definir_modele_projet(graphe, projet, ID_C))
    assert json.loads(fiche.read_text(encoding="utf-8")) == avant | {"modele": ID_C}
    reussite(definir_modele_projet(graphe, projet, ""))
    efface = json.loads(fiche.read_text(encoding="utf-8"))
    assert efface.get("modele") in (None, "")
    assert {k: v for k, v in efface.items() if k != "modele"} == avant

    texte = fiche.read_text(encoding="utf-8")
    assert "outils" in echec(definir_modele_projet(graphe, projet, ID_SANS_OUTILS))
    assert "outils" in echec(definir_agent(graphe, projet, "sans-outils", ID_SANS_OUTILS))
    for refuse in (ID_HORS_LISTE, ID_ANCIEN, "pas-un-id"):
        assert "Action inconnue" not in echec(definir_modele_projet(graphe, projet, refuse))
    assert fiche.read_text(encoding="utf-8") == texte
    assert not (projet.dossier / "agents" / "sans-outils.json").exists()

    for modele in (ID_AVEC_OUTILS, ID_SANS_PROFIL):
        reussite(definir_modele_projet(graphe, projet, modele))
        reussite(definir_agent(graphe, projet, "agent-permis", modele))
        assert json.loads(fiche.read_text(encoding="utf-8"))["modele"] == modele

    # Dans l'état du fil, un modèle sans outils n'est pas appelé : une réponse fixe est rendue.
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)
    resultat = agent.invoke(question("CA par ville ?", projet.id, modele=ID_SANS_OUTILS), fil())
    assert (defaut.appels, fabrique.invoques()) == (0, set())
    assert isinstance(resultat["messages"][-1], AIMessage)
    assert dernier_texte(resultat).strip()


def test_retenu_rend_le_modele_et_son_origine_fil_puis_projet_puis_defaut(projet, monkeypatch):
    # Bug attrapé : l'ordre fil, projet, défaut est faux (le projet l'emporte sur le fil), ou
    # l'origine affichée ne dit pas d'où vient le choix.
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)  # spec 72 : OpenRouter connecté
    assert modeles.retenu(projet.racine, projet.id) == {"modele": ID_PRIX, "origine": "defaut"}
    modeles.definir_modele_projet(projet.racine, projet.id, ID_C)
    assert modeles.retenu(projet.racine, projet.id) == {"modele": ID_C, "origine": "projet"}
    assert modeles.retenu(projet.racine, projet.id, modele_fil=ID_B) == {
        "modele": ID_B,
        "origine": "fil",
    }


def test_un_niveau_de_raisonnement_n_est_passe_que_s_il_figure_au_profil(
    projet, fabrique, defaut, monkeypatch
):
    # Bug attrapé : `CONSTAT_NIVEAU_RAISONNEMENT` lu mais jamais transmis (le fournisseur facture
    # son raisonnement par défaut) ; un niveau inconnu du modèle passé tel quel (erreur 400) ; ou
    # la spec ajoute au contexte fixe (prompt, quatrième outil) et dépasse son plafond.
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)  # spec 72 : préréglage OpenAI connecté
    assert modeles.niveau_retenu(ID_RAISONNE, "low") == {"niveau": "low", "ignore": False}
    assert modeles.niveau_retenu(ID_RAISONNE, "xhigh") == {"niveau": None, "ignore": True}
    assert modeles.niveau_retenu(ID_RAISONNE, "") == {"niveau": None, "ignore": False}

    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "low")
    build_agent(defaut, InMemorySaver(), racine=projet.racine).invoke(
        question("CA par ville ?", projet.id, modele=ID_RAISONNE), fil()
    )
    appele = fabrique.modele(ID_RAISONNE)
    assert appele.appels == 1
    assert niveau_vu(fabrique, ID_RAISONNE, "low")
    (recus,) = appele.recus
    assert [str(m.content) for m in recus if isinstance(m, SystemMessage)] == [SYSTEM_PROMPT]
    (schemas,) = appele.schemas
    noms = sorted(s["function"]["name"] for s in schemas)
    assert noms == [
        "afficher",
        "composer_support",
        "composer_tableau_de_bord",
        "enregistrer",
        "interroger",
        "memoriser",
        "relire",
    ]
    references = {
        s["function"]["name"]: s
        for s in (convert_to_openai_tool(o) for o in creer_outils(projet.racine))
    }
    assert all(schema == references[schema["function"]["name"]] for schema in schemas)
    taille = sum(len(json.dumps(s, ensure_ascii=False)) for s in schemas)
    assert len(SYSTEM_PROMPT) + taille <= PLAFOND_CONTEXTE_FIXE

    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "xhigh")
    resultat = build_agent(defaut, InMemorySaver(), racine=projet.racine).invoke(
        question("CA par ville ?", projet.id, modele=ID_RAISONNE), fil()
    )
    assert appele.appels == 2
    assert not niveau_vu(fabrique, ID_RAISONNE, "xhigh")
    assert dernier_texte(resultat) == f"Réponse de {ID_RAISONNE}."


# --- Usage, journal et lire_usage ---------------------------------------------------------------


def test_cumuler_compte_a_part_les_tokens_des_appels_sans_prix():
    # Bug attrapé : les tokens d'un appel sans prix disparaissent du cumul dès qu'un coût est
    # connu dans le fil.
    avec = {"entree": 900, "cache_lu": 0, "cache_ecrit": 0, "sortie": 100, "cout": 0.1}
    sans = {"entree": 300, "cache_lu": 50, "cache_ecrit": 0, "sortie": 70, "cout": None}

    cumul = modeles.cumuler(None, {**avec, "origine": "rapporte"})
    cumul = modeles.cumuler(cumul, {**sans, "origine": "inconnu"})
    cumul = modeles.cumuler(cumul, {**sans, "origine": "inconnu"})

    assert cumul["tokens_sans_prix"] == 2 * 420
    assert (cumul["cout"], cumul["origine"]) == (pytest.approx(0.1), "estime")


def test_le_journal_d_usage_ne_porte_aucun_contenu(projet, defaut, tmp_path):
    # Bug attrapé : la ligne d'usage garde la question, la réponse, le SQL, la description d'une
    # analyse ou le texte proposé par un assistant : le journal deviendrait une copie des échanges.
    sql = "SELECT ville, SUM(ca) AS ca FROM ventes GROUP BY ville"
    analyse = {"sql": sql, "id": "ca-ville", "description": "Description MARQUEUR-ANALYSE-QZX"}
    defaut.reponses = [
        message(entree=100, sortie=20, appels=(appel("interroger", analyse),)),
        message("Réponse MARQUEUR-REPONSE-QZX.", entree=100, sortie=20),
    ]
    build_agent(defaut, racine=projet.racine).invoke(
        question("Question MARQUEUR-QUESTION-QZX ?", projet.id)
    )
    proposition = appel("proposer", {"titre": "MARQUEUR-PROPOSITION-QZX"})
    modele = ModeleEspion(reponses=[message(entree=5, sortie=5, appels=(proposition,))])
    build_assistant(modele, racine=tmp_path).invoke(
        {"assistant": "documenter", "projet": projet.id, "cible": "ventes"}
    )

    journal = (tmp_path / "usage.jsonl").read_text(encoding="utf-8")

    assert len(journal.splitlines()) == 3
    for marqueur in ("QUESTION-QZX", "REPONSE-QZX", "ANALYSE-QZX", "PROPOSITION-QZX", "SELECT"):
        assert marqueur not in journal
    assert "marqueur-glossaire-qzx" not in journal
    assert all(set(json.loads(ligne)) <= CLES_JOURNAL for ligne in journal.splitlines())


JOURNAL_MAIN = [  # jour, projet, modèle, entrée, cache lu, sortie, coût, origine, support
    ("2026-12-01", "ventes", "m1", 100, 300, 50, 0.010, "rapporte", "bilan"),
    ("2026-12-01", "ventes", "m2", 200, 0, 100, 0.020, "estime", None),
    ("2026-12-02", "stocks", "m1", 400, 100, 80, None, "inconnu", "revue"),
    ("2026-11-30", "ventes", "m1", 9999, 9999, 9999, 9.0, "rapporte", None),
    ("2026-12-04", "ventes", "m1", 8888, 8888, 8888, 8.0, "rapporte", None),
]


def ecrire_journal(racine: Path, bruit: bool = False) -> None:
    lignes = [
        dict(zip(CHAMPS, (f"{jour}T12:00:00+00:00", *reste), strict=True))
        | {"fil": "fil-1", "graphe": "agent", "cache_ecrit": 0}
        for jour, *reste in JOURNAL_MAIN
    ]
    textes = [json.dumps(ligne) for ligne in lignes]
    if bruit:  # lignes coupées à l'arrêt du serveur, ligne vide
        textes[1:1] = ["{ligne coupée à l'arrêt du serveur", ""]
        textes.append('{"date": "2026-12-01T12:00:00+00:00"')
    (racine / "usage.jsonl").write_text("\n".join(textes) + "\n", encoding="utf-8")


def somme(rendu: dict[str, Any], entree: int, cache_lu: int, sortie: int, cout: float) -> bool:
    """Les cinq champs d'un groupe ; un coût nul peut être rendu `None` ou 0."""
    lu = {k: rendu[k] for k in ("entree", "cache_lu", "cache_ecrit", "sortie")}
    attendu = {"entree": entree, "cache_lu": cache_lu, "cache_ecrit": 0, "sortie": sortie}
    return lu == attendu and (rendu["cout"] or 0) == pytest.approx(cout)


def test_lire_usage_totalise_le_journal_entre_deux_jours_inclus(graphe, tmp_path):
    # Bug attrapé : une ligne hors période comptée, la borne `jusqu_a` exclue, un coût inconnu
    # ajouté comme un zéro trompeur, un regroupement faux, « estimé » affiché à tort ; une ligne
    # coupée, une période vide (division par zéro) ou un journal absent font échouer la lecture ;
    # une date illisible lève au lieu d'un refus lisible.
    def lire(depuis: str, jusqu_a: str) -> dict[str, Any]:
        return reussite(
            graphe.invoke({"action": "lire_usage", "depuis": depuis, "jusqu_a": jusqu_a})
        )

    ecrire_journal(tmp_path, bruit=True)
    usage = lire("2026-12-01", "2026-12-02")
    assert set(usage["par_jour"]) == {"2026-12-01", "2026-12-02"}
    assert somme(usage["par_jour"]["2026-12-01"], 300, 300, 150, 0.030)
    assert somme(usage["par_jour"]["2026-12-02"], 400, 100, 80, 0)
    assert somme(usage["par_modele"]["m1"], 500, 400, 130, 0.010)
    assert somme(usage["par_modele"]["m2"], 200, 0, 100, 0.020)
    assert somme(usage["par_projet"]["ventes"], 300, 300, 150, 0.030)
    assert somme(usage["par_projet"]["stocks"], 400, 100, 80, 0)
    assert somme(usage["par_support"]["bilan"], 100, 300, 50, 0.010)
    assert somme(usage["par_support"]["revue"], 400, 100, 80, 0)
    assert somme(usage["total"], 700, 400, 230, 0.030)
    assert usage["part_cache"] == pytest.approx(400 / (700 + 400))
    assert usage["estime"] is True

    premier, dernier = lire("2026-12-01", "2026-12-01"), lire("2026-12-02", "2026-12-02")
    assert set(premier["par_jour"]) == {"2026-12-01"}
    assert somme(premier["total"], 300, 300, 150, 0.030)
    assert premier["estime"] is True
    assert set(dernier["par_jour"]) == {"2026-12-02"}
    assert somme(dernier["total"], 400, 100, 80, 0)
    assert dernier["estime"] is lire("2026-11-30", "2026-11-30")["estime"] is False

    for _ in ("journal présent", "journal absent"):
        vide = lire("2026-01-01", "2026-01-31")
        assert somme(vide["total"], 0, 0, 0, 0)
        assert vide["par_jour"] == vide["par_modele"] == vide["par_projet"] == {}
        assert (vide["par_support"], vide["part_cache"], vide["estime"]) == ({}, 0, False)
        (tmp_path / "usage.jsonl").unlink(missing_ok=True)

    for depuis in ("pas-une-date", "2026-12-01", "2026-13-45"):
        jusqu_a = "demain" if depuis == "2026-12-01" else "2026-12-02"
        erreur = echec(
            graphe.invoke({"action": "lire_usage", "depuis": depuis, "jusqu_a": jusqu_a})
        )
        assert "Action inconnue" not in erreur


# --- Réglages -----------------------------------------------------------------------------------


def config_neuve(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **env: str) -> ModuleType:
    """Une copie de `config` chargée de l'environnement : sans `CONSTAT_*` hérité, dossier isolé."""
    for nom in [n for n in os.environ if n.startswith("CONSTAT_")]:
        monkeypatch.delenv(nom)
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    for nom, valeur in env.items():
        monkeypatch.setenv(f"CONSTAT_{nom}", valeur)
    # Un nom du paquet `constat` : sous xdist, la couverture ne mesure la copie qu'à ce prix.
    spec = importlib.util.spec_from_file_location("constat.config_neuve", config.__file__)
    assert spec is not None and spec.loader is not None
    copie = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copie)
    return copie


def test_les_reglages_de_raisonnement_budget_relecture_et_composition_ont_leur_defaut(
    monkeypatch, tmp_path
):
    # Bug attrapé : un budget en coût autre que les 5 dollars des specs 54 et 81, un niveau de
    # raisonnement imposé, des bornes de relecture en dur dans `relecture.py`, la composition par
    # Jev activée d'office (spec 56) ; ou une surcharge (nombre à virgule française) refusée.
    defaut = config_neuve(monkeypatch, tmp_path)
    assert (defaut.NIVEAU_RAISONNEMENT, defaut.BUDGET_COUT_PAR_FIL) == ("", 5.0)
    assert vars(defaut)["JEV_COMPOSITION"] == "ombre"
    relecture = {
        "MAX_REMARQUES_RELECTURE": 12,
        "LONGUEUR_REMARQUE_RELECTURE": 300,
        "LONGUEUR_TEXTE_RELECTURE": 600,
        "LONGUEUR_CELLULE_RELECTURE": 40,
        "MAX_CONSTATS_RELECTURE": 20,
        "MAX_EVENEMENTS_RELECTURE": 10,
    }
    assert {nom: getattr(defaut, nom) for nom in relecture} == relecture

    surcharges = {"BUDGET_COUT_PAR_FIL": "0,5", "NIVEAU_RAISONNEMENT": "low"}
    surcharge = config_neuve(monkeypatch, tmp_path, **surcharges, MAX_REMARQUES_RELECTURE="3")
    assert (surcharge.BUDGET_COUT_PAR_FIL, surcharge.NIVEAU_RAISONNEMENT) == (0.5, "low")
    assert surcharge.MAX_REMARQUES_RELECTURE == 3


# --- tester_cle ---------------------------------------------------------------------------------


def lancer_test(racine: Path, cible: Any, lie: ModeleEspion | None = None) -> dict[str, Any]:
    modele = lie if lie is not None else ModeleEspion(nom="lie-au-graphe")
    return build_assistant(modele, racine=racine).invoke(
        {"assistant": "tester_cle", "cible": cible}
    )


def test_tester_cle_fait_un_seul_appel_minuscule_au_modele_le_moins_cher_du_fournisseur(
    tmp_path, fabrique, monkeypatch
):
    # Bug attrapé : l'appel part vers le modèle de la conversation, avec des outils, des données
    # ou plus d'un token ; le fournisseur n'est pas déduit du nom de la clé ; l'état d'une clé est
    # écrit sur disque (avec la date, voire la clé) ou n'est pas gardé du tout.
    ecrire_manifeste(
        tmp_path,
        [
            entree_manifeste("openrouter:essai/cher", prix={"entree": 3.0, "sortie": 15.0}),
            entree_manifeste(ID_OR_BON, prix={"entree": 0.0001, "sortie": 0.0002}),
            entree_manifeste("openrouter:essai/sans-prix-cle"),
            entree_manifeste("deepseek:essai-cher", prix={"entree": 3.0, "sortie": 15.0}),
            entree_manifeste(ID_DS_BON, prix={"entree": 0.0001, "sortie": 0.0002}),
        ],
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)
    monkeypatch.setenv("DEEPSEEK_API_KEY", SECRET)
    lie = ModeleEspion(nom="lie-au-graphe")
    avant, disque = datetime.now(UTC) - timedelta(seconds=1), instantane(tmp_path)

    sortie = lancer_test(tmp_path, "OPENROUTER_API_KEY", lie)

    assert sortie["etat"] == "prete"
    assert avant <= datetime.fromisoformat(sortie["teste_le"]) <= datetime.now(UTC)
    assert fabrique.invoques() == {ID_OR_BON}
    appele = fabrique.modele(ID_OR_BON)
    assert (appele.appels, appele.schemas, lie.appels) == (1, [], 0)
    creations = [kwargs for nom, kwargs in fabrique.creations if nom == ID_OR_BON]
    assert 1 in valeurs([*creations, *appele.kwargs_generate, *appele.kwargs_bind])
    assert len("\n".join(str(m.content) for m in appele.recus[0])) <= 500
    assert SECRET not in json.dumps(sortie, ensure_ascii=False)
    assert instantane(tmp_path) == disque
    etat = modeles.etat_des_cles()["OPENROUTER_API_KEY"]
    assert (etat["etat"], etat["teste_le"]) == ("prete", sortie["teste_le"])
    assert SECRET not in json.dumps(etat, ensure_ascii=False)

    assert lancer_test(tmp_path, "DEEPSEEK_API_KEY")["etat"] == "prete"
    assert fabrique.invoques() == {ID_OR_BON, ID_DS_BON}


def test_une_cle_refusee_donne_l_etat_refusee_sans_jamais_renvoyer_la_cle_meme_coupee(
    tmp_path, fabrique, monkeypatch
):
    # Bug attrapé : le message d'erreur du fournisseur reprend la clé entière ou tronquée
    # (« Incorrect API key provided: zQ9x…8a ») et l'interface l'affiche ; `_nettoye` ne masque
    # que la clé entière.
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)
    fabrique.erreur_commune = FournisseurError(
        f"Incorrect API key provided: {SECRET}. Tronçon {SECRET[:14]}...{SECRET[-6:]}", 401
    )

    sortie = lancer_test(tmp_path, "OPENROUTER_API_KEY")

    rendu = json.dumps(sortie, ensure_ascii=False)
    assert sortie["etat"] == "refusee"
    assert isinstance(sortie["message"], str)
    assert len(sortie["message"]) <= 300
    for debut in range(len(SECRET) - 5):
        assert SECRET[debut : debut + 6] not in rendu


def test_une_panne_reseau_donne_l_etat_erreur_et_pas_refusee(tmp_path, fabrique, monkeypatch):
    # Bug attrapé : toute exception lue comme « clé refusée » : l'utilisateur change une clé
    # valide parce que le réseau était coupé.
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)
    fabrique.erreur_commune = ConnectionError("Connection refused")

    assert lancer_test(tmp_path, "OPENROUTER_API_KEY")["etat"] == "erreur"
    assert sum(m.appels for m in fabrique.modeles.values()) == 1


@pytest.mark.parametrize("cle", ["TYPESAFE_API_KEY", "LANGSMITH_API_KEY"])
def test_une_cle_qui_n_est_pas_une_cle_de_modele_n_est_pas_testee(
    tmp_path, fabrique, monkeypatch, cle
):
    # Bug attrapé : le clic sur « Tester » d'une clé de Jev ou de LangSmith appelle un modèle
    # (coût pour rien, ou erreur trompeuse) ; rien n'est testé dans cette spec.
    monkeypatch.setenv(cle, SECRET)

    sortie = lancer_test(tmp_path, cle)

    assert sortie["etat"] == "non_testee"
    assert fabrique.invoques() == set()
    assert SECRET not in json.dumps(sortie, ensure_ascii=False)


@pytest.mark.parametrize("cible", ["HOME", None])
def test_une_cible_qui_n_est_pas_une_cle_attendue_est_refusee_sans_appel(tmp_path, fabrique, cible):
    # Bug attrapé : n'importe quelle variable d'environnement est interrogée (fuite d'une variable
    # du poste), ou une cible illisible lève une exception.
    sortie = lancer_test(tmp_path, cible)

    assert sortie["etat"] == "refuse"
    assert sortie["rejets"]
    assert not any("Assistant inconnu" in rejet for rejet in sortie["rejets"])
    assert fabrique.invoques() == set()


def test_tester_cle_appelle_une_connexion_declaree_sans_cle_et_rend_son_etat(tmp_path, monkeypatch):
    # Bug attrapé : une connexion déclarée refusée (`CIBLE_REFUSEE`) parce qu'elle n'est pas une
    # clé du harnais, appelée avec plus d'un token, ou dont la panne renvoie le message brut.
    qwen = {"id": "qwen2.5", "nom": "Qwen", "outils": True}
    (tmp_path / "connexions.json").write_text(
        json.dumps([{"nom": "local", "adresse": "http://localhost:11434/v1", "modeles": [qwen]}]),
        encoding="utf-8",
    )
    modele = ModeleEspion(nom="local")
    demandes: list[tuple[str, dict[str, Any]]] = []

    def creer(connexion: dict[str, Any], id_modele: str, **options: Any) -> BaseChatModel:
        demandes.append((id_modele, options))
        return modele

    monkeypatch.setattr(connexions, "creer_modele", creer)
    assert modeles.tester_cle("local", tmp_path)["etat"] == "prete"
    assert (demandes, modele.appels) == ([("qwen2.5", {"max_tokens": 1})], 1)

    def en_panne(*args: Any, **kwargs: Any) -> BaseChatModel:
        raise ConnectionError("secret-interne")

    monkeypatch.setattr(connexions, "creer_modele", en_panne)
    sortie = modeles.tester_cle("local", tmp_path)
    assert sortie["etat"] == "erreur"
    assert "secret-interne" not in json.dumps(sortie)


def test_le_modele_teste_est_le_moins_cher_des_courants_jamais_un_ancien(tmp_path):
    # Bug attrapé : `tester_cle` appelle un modèle `ancien` (peut-être retiré par le fournisseur)
    # parce qu'il est le moins cher, ou à défaut de courant : la clé paraît refusée à tort.
    def prix(id_: str, statut: str, valeur: float) -> dict[str, Any]:
        return entree_manifeste(id_, statut, prix={"entree": valeur, "sortie": valeur})

    ecrire_manifeste(
        tmp_path, [prix("deepseek:vieux", "ancien", 0.01), prix("deepseek:courant", "courant", 1.0)]
    )
    assert modeles.moins_cher("deepseek", tmp_path) == "deepseek:courant"

    anciens = [e | {"statut": "ancien"} for e in livres() if e["id"].startswith("openrouter:")]
    ecrire_manifeste(tmp_path, [*anciens, prix("openrouter:vieux/qzx", "ancien", 0.01)])
    assert modeles.moins_cher("openrouter", tmp_path) is None


def test_aucune_autre_action_ne_teste_une_cle_ni_n_appelle_un_modele(
    graphe, projet, tmp_path, fabrique, defaut, monkeypatch
):
    # Bug attrapé : `tester_cle` part seul (au chargement de la rubrique, du diagnostic ou de la
    # liste des modèles) : chaque ouverture des Paramètres coûterait un appel.
    for cle in ("OPENROUTER_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.setenv(cle, SECRET)
    ecrire_journal(tmp_path)

    for action in (
        {"action": "lister_modeles"},
        {"action": "definir_modele_projet", "projet": projet.id, "modele": ID_A},
        {"action": "lire_usage", "depuis": "2026-12-01", "jusqu_a": "2026-12-02"},
        {"action": "lister"},
        {"action": "reglages"},
        {"action": "ouvrir", "projet": projet.id},
    ):
        reussite(graphe.invoke(action))
    refus = echec(graphe.invoke({"action": "tester_cle", "cible": "OPENROUTER_API_KEY"}))

    assert fabrique.invoques() == set()
    assert defaut.appels == 0
    assert refus
