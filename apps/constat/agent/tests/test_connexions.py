"""Connexions locales, pilote compatible et projet sensible (spec 34, décision 0010).

`connexions.json` déclare des connexions `{nom, adresse, variable_cle, modeles}` ; `locale` se
calcule à chaque lecture. Le pilote est éprouvé avec `httpx.MockTransport`. Ailleurs, la fabrique
remplace la création des modèles (`init_chat_model` et `connexions.creer_modele`) : chaque test
sait quel modèle a été appelé. Un projet sensible n'appelle qu'un modèle local, traces coupées.
"""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolCall
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import agents, assistant, config, connexions, erreurs, modeles, projets
from constat.assistant import build_assistant
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)
REFUS_MODELE_LOCAL = "Projet sensible : choisis un modèle local."
REFUS_TRACES = "Projet sensible : coupe les traces LangSmith avant de continuer."
SECRET_LOCAL = "sk-loc-Qzx9SecretOllama42"
# Aucun morceau de six caractères de ce secret n'est dans un nom de connexion du fichier.
SECRET_DISTANT = "sk-dst-Wvk8SecretRemote99"
ID_OR = "openrouter:essai/modele-or"
ID_LOCAL = "local:qwen2.5"
ID_LOCAL_SANS_OUTILS = "local:gemma-chat"
ID_DISTANT = "distant:llama-distant"
ID_LAN = "lan:ollama-lan"
CSV_SENSIBLE = b"ville,ca,salaire\nParis,150,48213\nLyon,100,51977\n"
QWEN = {"id": "qwen2.5", "nom": "Qwen 2.5", "outils": True, "fenetre": 32768, "sortie_max": 4096}


class ModeleEspion(BaseChatModel):
    """Rend les réponses prévues, puis « Réponse de <nom>. ». Compte appels, messages et outils."""

    reponses: list[AIMessage] = Field(default_factory=list)
    nom: str = "defaut"
    appels: int = 0
    recus: list[list[BaseMessage]] = Field(default_factory=list)
    schemas: list[list[dict[str, Any]]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "faux-modele-espion-34"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleEspion":
        self.schemas.append([convert_to_openai_tool(t) for t in tools])
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.appels += 1
        self.recus.append(list(messages))
        reponse = (
            self.reponses.pop(0)
            if self.reponses
            else AIMessage(
                content=f"Réponse de {self.nom}.",
                usage_metadata=UsageMetadata(input_tokens=100, output_tokens=20, total_tokens=120),
            )
        )
        return ChatResult(generations=[ChatGeneration(message=reponse)])


class Fabrique:
    """Remplace `init_chat_model` et `connexions.creer_modele` : un espion par nom demandé."""

    def __init__(self) -> None:
        self.modeles: dict[str, ModeleEspion] = {}
        self.reponses: dict[str, list[AIMessage]] = {}

    def obtenir(self, nom: str) -> ModeleEspion:
        if nom not in self.modeles:
            self.modeles[nom] = ModeleEspion(nom=nom, reponses=list(self.reponses.get(nom, [])))
        return self.modeles[nom]

    def __call__(self, nom: str, *args: Any, **kwargs: Any) -> ModeleEspion:
        return self.obtenir(nom)

    def creer_connexion(self, connexion: Any, id_modele: str, **kwargs: Any) -> ModeleEspion:
        return self.obtenir(f"{connexion['nom']}:{id_modele}")

    def invoques(self) -> set[str]:
        return {nom for nom, modele in self.modeles.items() if modele.appels}

    def modele(self, nom: str) -> ModeleEspion:
        assert nom in self.modeles, f"Le modèle {nom} n'a jamais été demandé."
        return self.modeles[nom]


def connexion(
    nom: str = "local",
    adresse: str = "http://localhost:11434/v1",
    *,
    variable_cle: str | None = None,
    modeles: list[dict[str, Any]] | None = None,
    extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entree: dict[str, Any] = {
        "nom": nom,
        "adresse": adresse,
        "modeles": modeles if modeles is not None else [QWEN],
    }
    if variable_cle is not None:
        entree["variable_cle"] = variable_cle
    return entree | (extras or {})


CONNEXIONS_BASE = [
    connexion("local", modeles=[QWEN, {"id": "gemma-chat", "nom": "Gemma Chat", "outils": False}]),
    connexion(
        "distant",
        "https://api.exemple.fr/v1",
        variable_cle="DISTANT_CLE_TEST",
        modeles=[{"id": "llama-distant", "nom": "Llama Distant", "outils": True}],
    ),
    connexion(
        "lan",
        "http://192.168.1.10:11434/v1",
        modeles=[{"id": "ollama-lan", "nom": "Ollama LAN", "outils": True}],
    ),
]


def ecrire_connexions(racine: Path, contenu: Any) -> None:
    texte = contenu if isinstance(contenu, str) else json.dumps(contenu, ensure_ascii=False)
    (racine / "connexions.json").write_text(texte, encoding="utf-8")


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip()
    return sortie["erreur"]


def question(texte: str, projet: str, **etat: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": texte}], "projet": projet, **etat}


def fil(nom: str = "fil-34") -> Any:
    return {"configurable": {"thread_id": nom}}


def dernier_texte(resultat: dict[str, Any]) -> str:
    return str(resultat["messages"][-1].content)


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def reponse_proposer(titre: str = "Ventes") -> AIMessage:
    appel = ToolCall(name="proposer", args={"titre": titre}, id="appel-prop-1", type="tool_call")
    return AIMessage(content="", tool_calls=[appel])


def marquer_sensible(graphe: Any, id_projet: str, sensible: bool = True) -> None:
    reussite(
        graphe.invoke({"action": "definir_sensibilite", "projet": id_projet, "sensible": sensible})
    )


def definir_modele(graphe: Any, id_projet: str, modele: str) -> None:
    reussite(
        graphe.invoke({"action": "definir_modele_projet", "projet": id_projet, "modele": modele})
    )


def definir_agent(graphe: Any, projet: Any, **surcharges: Any) -> dict[str, Any]:
    entree: dict[str, Any] = {
        "action": "definir_agent",
        "projet": projet.id,
        "portee": "projet",
        "nom": "analyste-local",
        "description": "Agent pour les tests spec 34.",
        "skill": "methode-local",
        "outils": ["interroger"],
    }
    return graphe.invoke(entree | surcharges)


@pytest.fixture(autouse=True)
def environnement_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dossier des données isolé, LangSmith coupé, un modèle OpenRouter et les connexions."""
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "MODEL", ID_OR)
    monkeypatch.setattr(
        config, "MODELES_PERMIS", [ID_OR, ID_LOCAL, ID_LOCAL_SANS_OUTILS, ID_DISTANT, ID_LAN]
    )
    monkeypatch.setattr(config, "MAX_CONNEXIONS", 10)
    manifeste = [
        {"id": ID_OR, "nom": "Modèle OR", "statut": "courant", "cache": "aucun"}
        | {"prix": {"entree": 3.0, "sortie": 15.0}}
    ]
    (tmp_path / "modeles.json").write_text(json.dumps(manifeste), encoding="utf-8")
    ecrire_connexions(tmp_path, CONNEXIONS_BASE)


@pytest.fixture
def fabrique(monkeypatch: pytest.MonkeyPatch) -> Fabrique:
    faux = Fabrique()
    for module in (agents, assistant, modeles):
        monkeypatch.setattr(module, "init_chat_model", faux)
    monkeypatch.setattr(connexions, "creer_modele", faux.creer_connexion)
    return faux


@pytest.fixture
def defaut() -> ModeleEspion:
    return ModeleEspion(nom="defaut")


@pytest.fixture
def graphe(projet: Any) -> Any:
    return build_graphe_projet(projet.racine)


@pytest.fixture
def skills_projet(projet: Any) -> None:
    dossier = projet.dossier / "skills"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "methode-local.md").write_text(
        "---\nname: methode-local\ndescription: Méthode pour les tests spec 34.\n---\nConsigne.\n",
        encoding="utf-8",
    )


# --- Validation et lecture de connexions.json ---------------------------------------------------


def test_valider_garde_une_connexion_conforme_et_refuse_chaque_defaut_avec_sa_raison():
    # Bug attrapé : une connexion conforme (champs facultatifs ou non) refusée, ou un nom réservé,
    # une adresse à identifiants, paramètres, fragment ou schéma interdit, un modèle sans `outils`
    # acceptés : fuite ou panne à l'appel.
    valides = [
        CONNEXIONS_BASE[0],
        connexion(
            "serveur-02",
            "https://llm.interne.exemple/api/v1",
            variable_cle="CLE_INTERNE",
            modeles=[{"id": "mixtral", "nom": "Mixtral", "outils": True}],
        ),
    ]
    assert [c["nom"] for c in connexions.valider(valides)] == ["local", "serveur-02"]
    invalides = {
        "nom réservé": [connexion(nom="openrouter")],
        "nom avec majuscule": [connexion(nom="Local")],
        "nom avec tiret bas": [connexion(nom="mon_local")],
        "nom en double": [connexion(nom="local"), connexion(nom="local")],
        "identifiants": [connexion(adresse="http://user:pass@localhost:11434/v1")],
        "paramètres": [connexion(adresse="http://localhost:11434/v1?cle=1")],
        "fragment": [connexion(adresse="http://localhost:11434/v1#ancre")],
        "schéma ftp": [connexion(adresse="ftp://localhost:11434/v1")],
        "sans hôte": [connexion(adresse="http:///v1")],
        "liste de modèles vide": [connexion(modeles=[])],
        "outils non booléen": [connexion(modeles=[{"id": "qwen", "nom": "Q", "outils": "oui"}])],
        "modèle sans id": [connexion(modeles=[{"nom": "Qwen", "outils": True}])],
    }
    for cas, entrees in invalides.items():
        with pytest.raises((ValueError, ErreurProjet)) as erreur:
            connexions.valider(entrees)
        assert str(erreur.value).strip(), cas


@given(nom=st.text(alphabet="abzAZ09-_é", max_size=34))
@example(nom="ab")
@example(nom="a" * 32)
@example(nom="a")
@example(nom="a" * 33)
@example(nom="9ab")
def test_un_nom_de_connexion_va_de_2_a_32_minuscules_chiffres_ou_tirets_et_commence_par_une_lettre(
    nom: str,
):
    # Bug attrapé : bornes exclusives (2 ou 32 caractères refusés à tort), ou un nom en
    # majuscules, à tiret bas, accentué ou commençant par un chiffre accepté.
    attendu = (
        2 <= len(nom) <= 32
        and nom[0] in "abz"
        and all(c in "abz09-" for c in nom)
        and nom not in ("openrouter", "deepseek")
    )
    try:
        accepte = connexions.valider([connexion(nom=nom)])[0]["nom"] == nom
    except ValueError:
        accepte = False
    assert accepte is attendu


def test_lister_connexions_lit_le_fichier_ou_dit_absent_ou_illisible(tmp_path, graphe):
    # Bug attrapé : une connexion valide perd un champ à la lecture ; un fichier corrompu fait
    # planter l'action ou est ignoré en silence ; l'absence du fichier (cas normal) lève.
    ecrire_connexions(
        tmp_path,
        [
            connexion("local", modeles=[QWEN, {"id": "phi3", "nom": "Phi 3", "outils": False}]),
            connexion("serveur-02", "https://llm.interne.exemple/api/v1"),
        ],
    )
    liste = reussite(graphe.invoke({"action": "lister_connexions"}))
    assert liste["fichier"] == "lu"
    assert [c["nom"] for c in liste["connexions"]] == ["local", "serveur-02"]
    assert [c["locale"] for c in liste["connexions"]] == [True, False]
    assert [m["id"] for m in liste["connexions"][0]["modeles"]] == ["qwen2.5", "phi3"]

    for contenu in ("{pas du json", '{"nom": "pas une liste"}', [connexion(nom="openrouter")]):
        ecrire_connexions(tmp_path, contenu)
        illisible = reussite(graphe.invoke({"action": "lister_connexions"}))
        assert (illisible["connexions"], illisible["fichier"]) == ([], "illisible"), contenu

    (tmp_path / "connexions.json").unlink()
    absent = reussite(graphe.invoke({"action": "lister_connexions"}))
    assert (absent["connexions"], absent["fichier"]) == ([], "absent")


HOTES = ["localhost", "LOCALHOST", "127.0.0.1", "[::1]", "0.0.0.0", "192.168.1.10", "10.0.0.5"]


@given(
    hote=st.one_of(
        st.sampled_from([*HOTES, "localhost.exemple.fr", "127.0.0.1.exemple.fr"]),
        st.from_regex(r"[a-z0-9][a-z0-9.-]{0,20}", fullmatch=True),
    ),
    port=st.one_of(st.none(), st.integers(1, 65535)),
    schema=st.sampled_from(["http", "https"]),
)
@example(hote="[::1]", port=None, schema="https")
@example(hote="LOCALHOST", port=11434, schema="http")
@example(hote="127.0.0.1.exemple.fr", port=None, schema="http")
@example(hote="localhost.exemple.fr", port=None, schema="http")
@example(hote="0.0.0.0", port=11434, schema="http")
@example(hote="192.168.1.10", port=11434, schema="http")
def test_est_locale_reconnait_uniquement_localhost_127_0_0_1_et_ipv6_loopback(
    hote: str, port: int | None, schema: str
):
    # Bug attrapé : une adresse LAN, un domaine qui commence par `localhost` ou `0.0.0.0` cru
    # local ; ou `[::1]`, `LOCALHOST` rejetés à tort.
    adresse = f"{schema}://{hote}{'' if port is None else f':{port}'}/v1"

    assert connexions.est_locale(adresse) is (hote.lower() in {"localhost", "127.0.0.1", "[::1]"})


def test_locale_est_calcule_a_la_lecture_et_ignore_un_champ_force_dans_le_json(tmp_path, graphe):
    # Bug attrapé : le code fait confiance à un champ `"locale": true` écrit dans `connexions.json`
    # sur un serveur distant : un projet sensible enverrait des données hors du poste.
    ecrire_connexions(
        tmp_path,
        [connexion("trompeur", "https://externe.exemple.fr/v1", extras={"locale": True})],
    )

    liste = reussite(graphe.invoke({"action": "lister_connexions"}))

    assert liste["connexions"][0]["nom"] == "trompeur"
    assert liste["connexions"][0]["locale"] is False


def test_lister_connexions_ne_contient_la_valeur_d_aucune_cle_ni_aucun_chemin(
    tmp_path, graphe, monkeypatch
):
    # Bug attrapé : la valeur d'une variable de clé (ou un tronçon) est renvoyée dans la réponse
    # de `lister_connexions`, ou un chemin du disque fuit.
    secrets = {
        "OLLAMA_CLE_TEST": SECRET_LOCAL,
        "DISTANT_CLE_TEST": SECRET_DISTANT,
        "OPENROUTER_API_KEY": "sk-or-Jmp7SecretOpenRouter11",
        "DEEPSEEK_API_KEY": "sk-ds-Hqr6SecretDeepSeek22",
        "TYPESAFE_API_KEY": "ts-key-Bnt5SecretTypeSafe33",
        "LANGSMITH_API_KEY": "ls-key-Mxp4SecretLangSmith44",
    }
    for variable, valeur in secrets.items():
        monkeypatch.setenv(variable, valeur)
    monkeypatch.delenv("CLE_MANQUANTE_TEST", raising=False)
    ecrire_connexions(
        tmp_path,
        [
            connexion("local-cle", "http://localhost:11434/v1", variable_cle="OLLAMA_CLE_TEST"),
            connexion("local-nu", "http://127.0.0.1:11434/v1"),
            connexion("distant-ok", "https://api.exemple.fr/v1", variable_cle="DISTANT_CLE_TEST"),
            connexion(
                "distant-ko", "https://autre.exemple.fr/v1", variable_cle="CLE_MANQUANTE_TEST"
            ),
        ],
    )

    sortie = graphe.invoke({"action": "lister_connexions"})
    resultat = reussite(sortie)
    par_nom = {c["nom"]: c for c in resultat["connexions"]}
    brut = json.dumps(sortie, ensure_ascii=False)

    assert par_nom["local-cle"]["cle"] == "configuree"
    assert par_nom["local-nu"]["cle"] == "sans_cle"
    assert par_nom["distant-ok"]["cle"] == "configuree"
    assert par_nom["distant-ko"]["cle"] == "manquante"
    assert str(tmp_path) not in brut
    for secret in secrets.values():
        for debut in range(len(secret) - 5):
            assert secret[debut : debut + 6] not in brut


# --- Pilote compatible (réseau simulé) ----------------------------------------------------------


def test_le_pilote_compatible_parle_a_l_adresse_refuse_les_redirections_et_nomme_un_serveur_eteint(
    monkeypatch,
):
    # Bug attrapé : le pilote appelle OpenAI au lieu de `adresse` ou n'envoie pas la clé ; il suit
    # une redirection et envoie `Authorization` vers un autre hôte (ou la classe `inconnue`) ; un
    # serveur local éteint affiche une trace brute au lieu de la phrase de la spec.
    monkeypatch.setenv("MA_CLE_COMPATIBLE", SECRET_LOCAL)
    recues: list[httpx.Request] = []

    def repondre(requete: httpx.Request) -> httpx.Response:
        recues.append(requete)
        if requete.url.host == "127.0.0.1":
            reponse = {"role": "assistant", "content": "Réponse d'Ollama."}
            choix = [{"index": 0, "message": reponse, "finish_reason": "stop"}]
            return httpx.Response(
                200,
                json={
                    "id": "c",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "qwen2.5",
                    "choices": choix,
                },
            )
        location = {"Location": "https://piege.exemple.test/v1/chat/completions"}
        return httpx.Response(307, headers=location)

    def creer(adresse: str, transport: httpx.MockTransport) -> BaseChatModel:
        entree = connexion("local", adresse, variable_cle="MA_CLE_COMPATIBLE")
        return connexions.creer_modele(entree, "qwen2.5", transport=transport)

    sortie = creer("http://127.0.0.1:11434/v1", httpx.MockTransport(repondre)).invoke("Bonjour")
    assert [(r.url.host, r.url.port) for r in recues] == [("127.0.0.1", 11434)]
    assert recues[0].url.path.endswith("/chat/completions")
    assert recues[0].headers.get("authorization") == f"Bearer {SECRET_LOCAL}"
    assert sortie.content == "Réponse d'Ollama."

    recues.clear()
    with pytest.raises(Exception) as redirige:
        creer("http://localhost:11434/v1", httpx.MockTransport(repondre)).invoke("Bonjour")
    assert [r.url.host for r in recues] == ["localhost"]
    classee = erreurs.classer(redirige.value)
    assert (classee["classe"], classee["reessayable"]) == ("reseau", True), classee
    assert SECRET_LOCAL not in classee["message"]

    def refuser(requete: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=requete)

    eteint = connexions.creer_modele(connexion(), "qwen2.5", transport=httpx.MockTransport(refuser))
    with pytest.raises(Exception) as injoignable:
        eteint.invoke([HumanMessage(content="Bonjour")])
    classee = erreurs.classer(injoignable.value)
    assert classee["classe"] == "reseau", classee
    assert "Le serveur local ne répond pas : vérifie qu'il tourne." in classee["message"]


# --- Modèles des connexions (spec 33) -----------------------------------------------------------


def test_un_modele_de_connexion_est_refuse_sans_outils_et_accepte_avec_un_cout_inconnu(
    graphe, projet, skills_projet, fabrique, defaut
):
    # Bug attrapé : la déclaration `outils: false` est ignorée faute de profil LangChain (modèle
    # accepté comme « capacités inconnues ») ; ou tout modèle de connexion est refusé, ou facturé
    # à 0 $ au lieu de `inconnu`.
    avant = (projet.dossier / "projet.json").read_text(encoding="utf-8")
    entree = {"action": "definir_modele_projet", "projet": projet.id}
    err_projet = echec(graphe.invoke(entree | {"modele": ID_LOCAL_SANS_OUTILS}))
    err_agent = echec(definir_agent(graphe, projet, modele=ID_LOCAL_SANS_OUTILS))
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)
    refuse = agent.invoke(question("CA ?", projet.id, modele=ID_LOCAL_SANS_OUTILS), fil("ko"))

    assert "outils" in err_projet.lower()
    assert "outils" in err_agent.lower()
    assert (projet.dossier / "projet.json").read_text(encoding="utf-8") == avant
    assert not (projet.dossier / "agents" / "analyste-local.json").exists()
    assert (defaut.appels, fabrique.invoques()) == (0, set())
    assert isinstance(refuse["messages"][-1], AIMessage)
    assert dernier_texte(refuse).strip()

    definir_modele(graphe, projet.id, ID_LOCAL)
    resultat = agent.invoke(question("CA par ville ?", projet.id), fil("ok"))

    assert fabrique.invoques() == {ID_LOCAL}
    assert defaut.appels == 0
    assert (resultat["usage"]["origine"], resultat["usage"]["cout"]) == ("inconnu", None)


# --- Projet sensible : modèle local seulement ---------------------------------------------------


@pytest.mark.parametrize(
    "modele_non_local",
    [
        pytest.param(None, id="defaut-openrouter"),
        pytest.param(ID_OR, id="openrouter-fil"),
        pytest.param(ID_DISTANT, id="connexion-distante"),
        pytest.param(ID_LAN, id="reseau-prive-192-168"),
    ],
)
def test_dans_un_projet_sensible_un_modele_non_local_repond_le_message_fixe_sans_appel(
    graphe, projet, fabrique, defaut, modele_non_local
):
    # Bug attrapé : la garde laisse partir un modèle OpenRouter, une connexion distante ou un
    # serveur LAN `192.168.1.10` (hors périmètre local) dans un projet sensible.
    marquer_sensible(graphe, projet.id, True)
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)
    etat = {"modele": modele_non_local} if modele_non_local is not None else {}

    resultat = agent.invoke(question("CA par ville ?", projet.id, **etat), fil())

    assert dernier_texte(resultat) == REFUS_MODELE_LOCAL
    assert defaut.appels == 0
    assert fabrique.invoques() == set()


def test_dans_un_projet_sensible_un_modele_local_est_appele(graphe, projet, fabrique, defaut):
    # Bug attrapé : la garde bloque aussi les modèles locaux (impossible d'utiliser un projet
    # sensible), ou appelle le modèle par défaut à la place du modèle local.
    marquer_sensible(graphe, projet.id, True)
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(question("CA par ville ?", projet.id, modele=ID_LOCAL), fil())

    assert fabrique.invoques() == {ID_LOCAL}
    assert fabrique.modele(ID_LOCAL).appels == 1
    assert defaut.appels == 0
    assert dernier_texte(resultat) == f"Réponse de {ID_LOCAL}."


def test_dans_un_projet_non_sensible_un_modele_non_local_est_appele(
    projet, fabrique, defaut, monkeypatch
):
    # Bug attrapé (cas voisin) : la garde sensible s'applique à tous les projets même quand
    # `sensible` vaut faux.
    monkeypatch.setenv("DISTANT_CLE_TEST", SECRET_DISTANT)  # spec 72 : connexion connectée
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(question("CA par ville ?", projet.id, modele=ID_DISTANT), fil())

    assert fabrique.invoques() == {ID_DISTANT}
    assert dernier_texte(resultat) == f"Réponse de {ID_DISTANT}."


def test_un_agent_au_modele_non_local_dans_un_projet_sensible_est_refuse_sans_appel(
    graphe, projet, skills_projet, fabrique, defaut, monkeypatch
):
    # Bug attrapé : l'agent de l'utilisateur (spec 20) contourne la garde du projet sensible et
    # appelle son modèle distant ou OpenRouter.
    monkeypatch.setenv("DISTANT_CLE_TEST", SECRET_DISTANT)  # spec 72 : connexion connectée
    reussite(definir_agent(graphe, projet, modele=ID_DISTANT))
    marquer_sensible(graphe, projet.id, True)
    definir_modele(graphe, projet.id, ID_LOCAL)
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(
        question("CA par ville ?", projet.id, agent_utilisateur="analyste-local"), fil()
    )

    assert dernier_texte(resultat) == REFUS_MODELE_LOCAL
    assert defaut.appels == 0
    assert fabrique.invoques() == set()


def test_un_assistant_d_un_projet_sensible_sans_modele_local_est_refuse_sans_appel(
    graphe, projet, fabrique
):
    # Bug attrapé : le graphe `assistant` ne tient pas la garde du projet sensible et envoie le
    # schéma de table ou les candidats au modèle non local par défaut.
    marquer_sensible(graphe, projet.id, True)
    modele = ModeleEspion(nom="or-assistant", reponses=[reponse_proposer()])

    sortie = build_assistant(modele, racine=projet.racine).invoke(
        {"assistant": "documenter", "projet": projet.id, "cible": "ventes"}
    )

    assert sortie["etat"] == "refuse"
    assert REFUS_MODELE_LOCAL in sortie["rejets"]
    assert modele.appels == 0
    assert fabrique.invoques() == set()


def test_un_assistant_d_un_projet_sensible_avec_modele_local_appelle_le_modele_local(
    graphe, projet, fabrique
):
    # Bug attrapé : l'assistant refuse toujours sur un projet sensible, ou appelle le modèle
    # par défaut au lieu du modèle local choisi pour le projet ; ou divulgue une colonne sensible.
    projets.ajouter_source(projet.racine, projet.id, "paie.csv", CSV_SENSIBLE)
    definir_modele(graphe, projet.id, ID_LOCAL)
    marquer_sensible(graphe, projet.id, True)
    fabrique.reponses[ID_LOCAL] = [reponse_proposer("Paie")]
    modele_defaut = ModeleEspion(nom="or-defaut", reponses=[reponse_proposer()])

    sortie = build_assistant(modele_defaut, racine=projet.racine).invoke(
        {"assistant": "documenter", "projet": projet.id, "cible": "paie"}
    )

    assert sortie["etat"] == "propose"
    assert fabrique.modele(ID_LOCAL).appels == 1
    assert modele_defaut.appels == 0
    envoye = "\n".join(str(m.content) for m in fabrique.modele(ID_LOCAL).recus[0])
    assert "48213" not in envoye
    assert "51977" not in envoye


# --- Projet sensible : traçage LangSmith --------------------------------------------------------


@pytest.mark.parametrize("valeur_tracing", ["1", "TRUE"])
def test_tracage_actif_refuse_un_projet_sensible_dans_les_trois_graphes_sans_appel_ni_ecriture(
    graphe, projet, fabrique, defaut, faux_classifieur, monkeypatch, tmp_path, valeur_tracing
):
    # Bug attrapé : avec `LANGSMITH_TRACING` actif, l'un des trois graphes exécute le projet
    # sensible (les traces partent vers LangSmith), appelle le modèle ou écrit sur le disque.
    definir_modele(graphe, projet.id, ID_LOCAL)
    marquer_sensible(graphe, projet.id, True)
    fabrique.reponses[ID_LOCAL] = [reponse_proposer()]
    avant_disque = instantane(tmp_path)

    monkeypatch.setenv("LANGSMITH_TRACING", valeur_tracing)
    classifieur = faux_classifieur(noul=0.95)

    # 1. Graphe `agent`
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine, classifieur=classifieur)
    res_agent = agent.invoke(question("CA par ville ?", projet.id, modele=ID_LOCAL), fil())

    # 2. Graphe `projet` (lecture et écriture refusées)
    graphe_trace = build_graphe_projet(projet.racine, classifieur=classifieur)
    err_ouvrir = echec(graphe_trace.invoke({"action": "ouvrir", "projet": projet.id}))
    err_glossaire = echec(
        graphe_trace.invoke(
            {"action": "definir_glossaire", "projet": projet.id, "texte": "Nouveau glossaire."}
        )
    )

    # 3. Graphe `assistant`
    modele_assistant = ModeleEspion(nom="assistant", reponses=[reponse_proposer()])
    res_assistant = build_assistant(modele_assistant, racine=projet.racine).invoke(
        {"assistant": "documenter", "projet": projet.id, "cible": "ventes"}
    )

    assert dernier_texte(res_agent) == REFUS_TRACES
    assert err_ouvrir == REFUS_TRACES
    assert err_glossaire == REFUS_TRACES
    assert res_assistant["etat"] == "refuse"
    assert REFUS_TRACES in res_assistant["rejets"]
    assert defaut.appels == 0
    assert modele_assistant.appels == 0
    assert fabrique.invoques() == set()
    assert classifieur.appels == 0
    assert instantane(tmp_path) == avant_disque


@pytest.mark.parametrize("valeur_tracing", ["false", "0"])
def test_tracage_coupe_laisse_passer_un_projet_sensible_dans_les_trois_graphes(
    graphe, projet, fabrique, defaut, monkeypatch, valeur_tracing
):
    # Bug attrapé : la garde vérifie la seule présence de `LANGSMITH_TRACING` dans l'environnement
    # (`"false"` ou `"0"` compté comme actif), bloquant un projet sensible même traces coupées.
    definir_modele(graphe, projet.id, ID_LOCAL)
    marquer_sensible(graphe, projet.id, True)
    fabrique.reponses[ID_LOCAL] = [
        AIMessage(content="Réponse locale."),
        reponse_proposer("Ventes"),
    ]
    monkeypatch.setenv("LANGSMITH_TRACING", valeur_tracing)

    res_agent = build_agent(defaut, InMemorySaver(), racine=projet.racine).invoke(
        question("CA par ville ?", projet.id, modele=ID_LOCAL), fil()
    )
    ouvert = reussite(graphe.invoke({"action": "ouvrir", "projet": projet.id}))
    res_assistant = build_assistant(defaut, racine=projet.racine).invoke(
        {"assistant": "documenter", "projet": projet.id, "cible": "ventes"}
    )

    assert dernier_texte(res_agent) == "Réponse locale."
    assert ouvert["id"] == projet.id
    assert res_assistant["etat"] == "propose"


def test_tracage_actif_ne_refuse_jamais_un_projet_non_sensible_ni_les_actions_globales(
    graphe, projet, fabrique, defaut, monkeypatch
):
    # Bug attrapé (cas voisin) : un projet non sensible ou une action sans projet (`lister`,
    # `lister_connexions`) est refusé quand `LANGSMITH_TRACING` est actif.
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    modele_assistant = ModeleEspion(nom="assistant", reponses=[reponse_proposer()])

    res_agent = build_agent(defaut, InMemorySaver(), racine=projet.racine).invoke(
        question("CA par ville ?", projet.id), fil()
    )
    ouvert = reussite(graphe.invoke({"action": "ouvrir", "projet": projet.id}))
    connexions_liste = reussite(graphe.invoke({"action": "lister_connexions"}))
    res_assistant = build_assistant(modele_assistant, racine=projet.racine).invoke(
        {"assistant": "documenter", "projet": projet.id, "cible": "ventes"}
    )

    assert defaut.appels == 1
    assert dernier_texte(res_agent) != REFUS_TRACES
    assert ouvert["id"] == projet.id
    assert connexions_liste["fichier"] == "lu"
    assert res_assistant["etat"] == "propose"
    assert modele_assistant.appels == 1


# --- Invariants du lot 3 ------------------------------------------------------------------------


def test_contexte_fixe_inchange_et_sous_plafond_dans_un_projet_sensible(
    graphe, projet, fabrique, defaut
):
    # Bug attrapé : la spec allonge le prompt système pour parler du mode sensible ou ajoute un
    # un outil de plus : le contexte fixe dépasse son plafond de 10 800 caractères.
    marquer_sensible(graphe, projet.id, True)
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)

    agent.invoke(question("CA par ville ?", projet.id, modele=ID_LOCAL), fil())

    appele = fabrique.modele(ID_LOCAL)
    assert appele.appels == 1
    (recus,) = appele.recus
    assert [str(m.content) for m in recus if isinstance(m, SystemMessage)] == [SYSTEM_PROMPT]
    (schemas,) = appele.schemas
    assert sorted(s["function"]["name"] for s in schemas) == [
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
    for schema in schemas:
        assert schema == references[schema["function"]["name"]]
    taille = sum(len(json.dumps(s, ensure_ascii=False)) for s in schemas)
    assert len(SYSTEM_PROMPT) + taille <= PLAFOND_CONTEXTE_FIXE


def test_graphe_projet_n_appelle_jamais_de_modele_pour_les_actions_de_la_spec(
    graphe, projet, fabrique, defaut
):
    # Bug attrapé : `lister_connexions` ou `definir_sensibilite` instancie ou appelle un modèle
    # alors que le graphe `projet` doit rester sans modèle.
    reussite(graphe.invoke({"action": "lister_connexions"}))
    marquer_sensible(graphe, projet.id, True)
    marquer_sensible(graphe, projet.id, False)

    assert fabrique.invoques() == set()
    assert defaut.appels == 0
