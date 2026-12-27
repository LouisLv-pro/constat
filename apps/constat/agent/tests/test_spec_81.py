"""Spec 81 : plafonds relevés et réglables (amende les specs 07, 54 et 62), sans réseau ni clé.

Interface publique visée :
- `constat.config` : `MAX_TOKENS_SORTIE` (32 000), `MAX_TOKENS_ASSISTANT` (8 000), et les
  nouveaux défauts de `MAX_APPELS_MODELE_PAR_TOUR`, `MAX_APPELS_OUTILS_PAR_TOUR`,
  `BUDGET_TOKENS_PAR_FIL` et `BUDGET_COUT_PAR_FIL` ;
- `constat.reglages_defs.PAR_NOM` (défaut, libellé, bornes), `constat.reglages.lire_reglages`,
  actions `definir_reglages` et `retablir_reglage` du graphe `projet` ;
- création des modèles : `graph.creer_modele()`, `agents.CacheModeles(racine).modele(id)`,
  `assistant.creer_modele_assistant()` ; `cles.a_oublier` (gardiens oubliés).

Hypothèses fixées par ces tests (la spec ne les nomme pas toutes) :
- le `max_tokens` envoyé se lit dans l'argument `max_tokens` passé à `init_chat_model` ou à
  `connexions.creer_modele` (les deux sont remplacés par une fabrique qui le note) ;
- « `sortie_max` de son entrée » est éprouvée par la déclaration d'un modèle de connexion
  (`connexions.json`, spec 34) ; un `sortie_max` dans `modeles.json` relève de la spec 82 ;
- la moitié d'une fenêtre paire est exacte (fenêtres de 8 000 et 200 000 : pas d'arrondi figé) ;
- un refus hors bornes nomme le libellé du tableau et la borne franchie.

Environnement des tests de réglages : les `CONSTAT_<NOM>` retirés, `CONSTAT_DATA_DIR` sur
`tmp_path`, `config` rechargé au début (un « démarrage ») et à la fin.
"""

import asyncio
import importlib
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import agents, assistant, cles, config, connexions, graph, reglages_defs
from constat import reglages as module_reglages
from constat.graph import build_agent
from constat.graphe_projet import ERREUR_GENERIQUE, build_graphe_projet
from constat.middleware import PLAFOND_CONTEXTE

# Tableau de la spec : (libellé, défaut après, min, max).
TABLEAU_81: dict[str, tuple[str, int | float, float, float]] = {
    "MAX_TOKENS_SORTIE": ("Tokens de sortie par appel (maximum)", 32_000, 1_000, 384_000),
    "MAX_TOKENS_ASSISTANT": ("Tokens de sortie d'un assistant (maximum)", 8_000, 500, 64_000),
    "MAX_APPELS_MODELE_PAR_TOUR": ("Appels du modèle par tour (maximum)", 30, 1, 200),
    "MAX_APPELS_OUTILS_PAR_TOUR": ("Appels d'outils par tour (maximum)", 60, 1, 400),
    "BUDGET_TOKENS_PAR_FIL": ("Budget de tokens par fil", 3_000_000, 10_000, 50_000_000),
    "BUDGET_COUT_PAR_FIL": ("Budget de coût par fil (dollars)", 5.0, 0.1, 1000),
}
NOUVEAUX = ("MAX_TOKENS_SORTIE", "MAX_TOKENS_ASSISTANT")
# Les seize réglages de la rubrique Général après la spec.
SEIZE = {
    "MODEL",
    "NIVEAU_RAISONNEMENT",
    "MODELE_DECISION",
    "BUDGET_TOKENS_PAR_FIL",
    "BUDGET_COUT_PAR_FIL",
    "MAX_APPELS_MODELE_PAR_TOUR",
    "MAX_APPELS_OUTILS_PAR_TOUR",
    "DELAI_REQUETE_S",
    "MAX_SOURCE_MO",
    "MAX_MARQUE_KO",
    "MAX_LOGO_KO",
    "MAX_MEMOIRE_CARACTERES",
    "SEUIL_HORS_SUJET",
    "SEUIL_CONFIANCE_POLARITE",
    *NOUVEAUX,
}
VARIABLES = [
    *(f"CONSTAT_{nom}" for nom in SEIZE),
    "CONSTAT_MODELES_PERMIS",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
]
ID_SONNET = "openrouter:anthropic/claude-sonnet-5.5"  # défaut, livré
ID_DS_CHAT = "deepseek:deepseek-chat"  # livré, courant
ID_INCONNU = "openrouter:essai/inconnu-81"  # ni profil ni déclaration
ID_HAIKU_NATIF = "anthropic:claude-haiku-4-5"  # profil installé par `langchain_anthropic`


# --- Environnement des réglages (repris de la spec 62) ------------------------------------------


def recharge(env: pytest.MonkeyPatch) -> None:
    """Un démarrage : `config` relu (environnement, puis fichier), réglages des tests recoupés."""
    importlib.reload(config)
    env.setattr(config, "POINT_DE_CACHE", "non")
    for decision in ("NATURE", "MEMOIRE", "SKILL", "SENSIBLE", "ROLE", "ADDITIVITE", "COMPOSITION"):
        env.setattr(config, f"JEV_{decision}", "coupe", raising=False)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[pytest.MonkeyPatch]:
    with monkeypatch.context() as m:
        for nom in VARIABLES:
            m.delenv(nom, raising=False)
        for nom in ("OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY"):
            m.setenv(nom, f"sk-essai-{nom.lower()}-qzx")
        m.setenv("CONSTAT_DATA_DIR", str(tmp_path))
        recharge(m)
        try:
            yield m
        finally:
            m.undo()
            importlib.reload(config)


@pytest.fixture
def graphe(env: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    return build_graphe_projet(tmp_path)


def definir(graphe: Any, valeurs: Any) -> dict[str, Any]:
    return asyncio.run(graphe.ainvoke({"action": "definir_reglages", "valeurs": valeurs}))


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    assert sortie["ok"] is False, sortie
    texte = json.dumps(sortie, ensure_ascii=False)
    assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip(), sortie
    assert sortie["erreur"] != ERREUR_GENERIQUE, sortie
    return texte


def porte_la_borne(texte: str, borne: str) -> bool:
    """La borne figure dans le texte (`384 000`, `384000`, `0,1` ou `0.1`), pas comme morceau
    d'un autre nombre."""
    propre = re.sub(r"(?<=\d)\s(?=\d{3}(?!\d))", "", texte)
    propre = re.sub(r"(?<=\d),(?=\d)", ".", propre)
    return re.search(rf"(?<![\d.]){re.escape(borne)}(?!\d|\.\d)", propre) is not None


def ecrire_reglages(racine: Path, contenu: dict[str, Any]) -> None:
    (racine / "reglages.json").write_text(json.dumps(contenu), encoding="utf-8")


def rendus() -> dict[str, dict[str, Any]]:
    return {r["nom"]: r for r in module_reglages.lire_reglages()["reglages"]}


# --- Fabrique qui note le `max_tokens` de chaque modèle créé ------------------------------------


class FauxModeleOutils(BaseChatModel):
    nom: str = "faux"
    appels: int = 0

    @property
    def _llm_type(self) -> str:
        return "faux-modele-81"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FauxModeleOutils":
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.appels += 1
        message = AIMessage(content=f"Réponse de {self.nom}.")
        return ChatResult(generations=[ChatGeneration(message=message)])


class Creations:
    """Remplace `init_chat_model` et `connexions.creer_modele` : chaque création est notée
    `(id, max_tokens)` et rend un modèle neuf (aucun cache ici : celui du code se voit)."""

    def __init__(self) -> None:
        self.notees: list[tuple[str, Any]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> FauxModeleOutils:
        nom = str(args[0] if args else kwargs.get("model"))
        self.notees.append((nom, kwargs.get("max_tokens")))
        return FauxModeleOutils(nom=nom)

    def connexion(self, cx: Any, id_modele: str, *args: Any, **kwargs: Any) -> FauxModeleOutils:
        nom = f"{cx['nom'] if isinstance(cx, dict) else cx}:{id_modele}"
        self.notees.append((nom, kwargs.get("max_tokens")))
        return FauxModeleOutils(nom=nom)

    def plafond(self, nom: str) -> Any:
        """Le `max_tokens` de la dernière création de `nom`."""
        vus = [m for n, m in self.notees if n == nom]
        assert vus, f"{nom} n'a jamais été créé : {self.notees}"
        return vus[-1]


@pytest.fixture
def creations(monkeypatch: pytest.MonkeyPatch) -> Creations:
    faux = Creations()
    for nom in ("agents", "graph", "assistant", "modeles", "middleware", "graphe_projet"):
        module = importlib.import_module(f"constat.{nom}")
        monkeypatch.setattr(module, "init_chat_model", faux, raising=False)
    monkeypatch.setattr("langchain.chat_models.init_chat_model", faux, raising=False)
    monkeypatch.setattr("langchain.chat_models.base.init_chat_model", faux, raising=False)
    monkeypatch.setattr(connexions, "creer_modele", faux.connexion)
    return faux


def declarer(racine: Path, *modeles: dict[str, Any]) -> None:
    """Modèles d'une connexion locale `local` (spec 34) : leur déclaration fait foi."""
    (racine / "connexions.json").write_text(
        json.dumps(
            [{"nom": "local", "adresse": "http://127.0.0.1:11434/v1", "modeles": list(modeles)}]
        ),
        encoding="utf-8",
    )


PETIT = {"id": "petit", "nom": "Petit local", "outils": True, "fenetre": 8000}  # 8 000, sans sortie
BORNE = {"id": "borne", "nom": "Borné", "outils": True, "fenetre": 32_768, "sortie_max": 4096}
NU = {"id": "nu", "nom": "Sans chiffres", "outils": True}  # ni fenêtre ni sortie connues
# Sortie maximale (6 000) plus grande que la moitié de la fenêtre (4 000) : la plus petite gagne.
SERRE = {"id": "serre", "nom": "Serré", "outils": True, "fenetre": 8000, "sortie_max": 6000}


@pytest.fixture
def connexion_locale(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    declarer(tmp_path, PETIT, BORNE, NU, SERRE)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def profil_installe(id_: str) -> tuple[int, int]:
    """`(fenetre, sortie maximale)` du profil installé, lu au moment du test."""
    fournisseur, _, nom = id_.partition(":")
    registre = importlib.import_module(f"langchain_{fournisseur}.data._profiles")._PROFILES
    p = registre[nom]
    return p["max_input_tokens"], p["max_output_tokens"]


# --- 1. Défauts et rubrique Général -------------------------------------------------------------


def test_les_defauts_de_config_valent_ceux_du_tableau(env):
    # Bug attrapé : un défaut oublié dans `config.py` (4000 de sortie gardé, 12 appels) : la
    # coupure à 4000 tokens persiste sans `reglages.json`.
    attendus = {nom: defaut for nom, (_, defaut, _, _) in TABLEAU_81.items()}

    assert {nom: getattr(config, nom, None) for nom in TABLEAU_81} == attendus


@pytest.mark.parametrize("nom", list(TABLEAU_81))
def test_reglages_defs_porte_defaut_libelle_et_bornes_du_tableau(nom):
    # Bug attrapé : `reglages_defs.py` diverge de `config.py` (le bouton « Rétablir » remet
    # l'ancien défaut) ; borne restée à 50 ou 10 000 000 (le relèvement est refusé par le serveur).
    libelle, defaut, minimum, maximum = TABLEAU_81[nom]
    d = reglages_defs.PAR_NOM.get(nom)

    assert d is not None, f"{nom} absent de reglages_defs.DEFS"
    assert (d.libelle, d.defaut, d.type) == (
        libelle,
        defaut,
        "nombre" if isinstance(defaut, float) else "entier",
    )
    assert (d.min, d.max) == (pytest.approx(minimum), pytest.approx(maximum))


def test_la_rubrique_general_rend_seize_reglages_dont_les_deux_plafonds_de_sortie(env):
    # Bug attrapé : les deux plafonds ajoutés à `config` mais pas à la liste blanche : la
    # rubrique Général n'a pas de champ pour les régler.
    reponse = module_reglages.lire_reglages()
    reglages = {r["nom"]: r for r in reponse["reglages"]}

    assert len(reponse["reglages"]) == 16
    assert set(reglages) == SEIZE
    for nom in NOUVEAUX:
        libelle, defaut, minimum, maximum = TABLEAU_81[nom]
        r = reglages[nom]
        assert (r["libelle"], r["valeur"], r["defaut"], r["source"], r["type"]) == (
            libelle,
            defaut,
            defaut,
            "defaut",
            "entier",
        )
        assert (r["min"], r["max"]) == (minimum, maximum)


# --- 2. Lecture, bornes, environnement ----------------------------------------------------------


def test_les_plafonds_de_sortie_se_lisent_dans_reglages_json_au_demarrage(env, tmp_path):
    # Bug attrapé : les deux nouveaux réglages lus par `_entier` seul (variable puis défaut) : la
    # valeur enregistrée dans l'app est perdue au redémarrage.
    ecrire_reglages(tmp_path, {"MAX_TOKENS_SORTIE": 64_000, "MAX_TOKENS_ASSISTANT": 16_000})
    recharge(env)

    reglages = rendus()

    assert (config.MAX_TOKENS_SORTIE, config.MAX_TOKENS_ASSISTANT) == (64_000, 16_000)
    assert reglages["MAX_TOKENS_SORTIE"]["source"] == "utilisateur"
    assert reglages["MAX_TOKENS_ASSISTANT"]["source"] == "utilisateur"


@pytest.mark.parametrize(
    ("nom", "valeur"),
    [
        ("MAX_TOKENS_SORTIE", 1_000),
        ("MAX_TOKENS_SORTIE", 384_000),
        ("MAX_TOKENS_ASSISTANT", 500),
        ("MAX_TOKENS_ASSISTANT", 64_000),
        ("MAX_APPELS_MODELE_PAR_TOUR", 200),
        ("MAX_APPELS_OUTILS_PAR_TOUR", 400),
        ("BUDGET_TOKENS_PAR_FIL", 50_000_000),
        ("BUDGET_COUT_PAR_FIL", 1000),
    ],
)
def test_une_valeur_a_la_borne_est_acceptee_et_posee_sur_config(graphe, tmp_path, nom, valeur):
    # Bug attrapé : borne exclue (`<` au lieu de `<=`) ou restée à l'ancienne valeur (50 appels,
    # 100 outils, 10 000 000 tokens) : le relèvement promis par la spec est refusé.
    reussite(definir(graphe, {nom: valeur}))

    assert getattr(config, nom) == valeur
    assert json.loads((tmp_path / "reglages.json").read_text(encoding="utf-8"))[nom] == valeur


@pytest.mark.parametrize(
    ("nom", "valeur", "borne"),
    [
        ("MAX_TOKENS_SORTIE", 999, "1000"),
        ("MAX_TOKENS_SORTIE", 384_001, "384000"),
        ("MAX_TOKENS_ASSISTANT", 499, "500"),
        ("MAX_TOKENS_ASSISTANT", 64_001, "64000"),
        ("MAX_APPELS_MODELE_PAR_TOUR", 201, "200"),
        ("MAX_APPELS_OUTILS_PAR_TOUR", 401, "400"),
        ("BUDGET_TOKENS_PAR_FIL", 50_000_001, "50000000"),
    ],
)
def test_une_valeur_hors_bornes_est_refusee_avec_le_libelle_et_la_borne(graphe, nom, valeur, borne):
    # Bug attrapé : un plafond de sortie à 0 ou à un million accepté (erreur 400 du fournisseur à
    # chaque appel) ; le refus ne dit ni quel champ ni quelle borne.
    avant = getattr(config, nom, None)

    texte = echec(definir(graphe, {nom: valeur}))

    assert TABLEAU_81[nom][0] in texte, texte
    assert porte_la_borne(texte, borne), texte
    assert getattr(config, nom, None) == avant


@pytest.mark.parametrize("nom", NOUVEAUX)
def test_une_variable_constat_l_emporte_sur_le_fichier_et_verrouille_le_reglage(env, tmp_path, nom):
    # Bug attrapé : le fichier appliqué après la variable, ou l'app qui modifie un plafond que
    # `CONSTAT_<NOM>` fixe (l'environnement reprend la main au redémarrage, sans prévenir).
    ecrire_reglages(tmp_path, {nom: 2_000})
    env.setenv(f"CONSTAT_{nom}", "3000")
    recharge(env)
    graphe = build_graphe_projet(tmp_path)

    assert getattr(config, nom) == 3000
    rendu = rendus().get(nom, {})
    assert (rendu.get("valeur"), rendu.get("source")) == (3000, "environnement")
    echec(definir(graphe, {nom: 4_000}))
    assert getattr(config, nom) == 3000


def test_un_reglages_json_qui_porte_les_anciennes_valeurs_les_garde(env, tmp_path):
    # Bug attrapé : une migration qui réécrit les anciennes valeurs au nouveau défaut, ou qui les
    # ignore au démarrage : le choix de l'utilisateur est perdu sans qu'il le sache.
    anciennes = {
        "MAX_APPELS_MODELE_PAR_TOUR": 12,
        "MAX_APPELS_OUTILS_PAR_TOUR": 20,
        "BUDGET_TOKENS_PAR_FIL": 300_000,
        "BUDGET_COUT_PAR_FIL": 2.0,
    }
    ecrire_reglages(tmp_path, anciennes)
    recharge(env)

    reponse = module_reglages.lire_reglages()
    reglages = {r["nom"]: r for r in reponse["reglages"]}

    assert {nom: getattr(config, nom) for nom in anciennes} == anciennes
    assert {reglages[nom]["source"] for nom in anciennes} == {"utilisateur"}
    assert reponse["ignores"] == []


# --- 3. Plafond effectivement demandé au fournisseur --------------------------------------------


def test_le_max_tokens_d_un_petit_modele_est_borne_par_la_moitie_de_sa_fenetre(
    connexion_locale, creations, monkeypatch
):
    # Bug attrapé : un modèle local de 8 000 tokens de fenêtre reçoit `max_tokens=32000` (le
    # serveur refuse l'appel, ou il ne reste rien pour le contexte).
    monkeypatch.setattr(config, "MODEL", "local:petit", raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 32_000, raising=False)

    graph.creer_modele()

    assert creations.plafond("local:petit") == 4000


def test_le_max_tokens_est_borne_par_la_sortie_maximale_declaree(
    connexion_locale, creations, monkeypatch
):
    # Bug attrapé : `sortie_max` de la déclaration ignorée : le modèle reçoit plus que ce qu'il
    # sait rendre.
    monkeypatch.setattr(config, "MODEL", "local:borne", raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 32_000, raising=False)

    graph.creer_modele()

    assert creations.plafond("local:borne") == 4096


def test_le_max_tokens_d_un_modele_natif_est_borne_par_son_profil(creations, monkeypatch, tmp_path):
    # Bug attrapé : seule la déclaration d'une connexion est lue, pas `max_output_tokens` du profil
    # installé : un réglage relevé à 384 000 part tel quel vers Anthropic (erreur 400).
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    monkeypatch.setattr(config, "MODEL", ID_HAIKU_NATIF, raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 384_000, raising=False)
    fenetre, sortie = profil_installe(ID_HAIKU_NATIF)

    graph.creer_modele()

    assert creations.plafond(ID_HAIKU_NATIF) == min(384_000, sortie, fenetre // 2)


def test_le_max_tokens_est_le_plus_petit_de_la_sortie_maximale_et_de_la_demi_fenetre(
    connexion_locale, creations, monkeypatch
):
    # Bug attrapé : `sortie_max` connue remplace la demi-fenêtre au lieu de s'y ajouter comme
    # borne (`sortie_max or fenetre // 2`) : 6 000 demandés à un modèle de 8 000 de fenêtre.
    monkeypatch.setattr(config, "MODEL", "local:serre", raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 32_000, raising=False)

    graph.creer_modele()

    assert creations.plafond("local:serre") == 4000


def test_un_reglage_plus_petit_que_les_bornes_du_modele_part_tel_quel(
    connexion_locale, creations, monkeypatch
):
    # Bug attrapé : la borne du modèle envoyée à la place du réglage (`max_tokens=4096` toujours) :
    # l'utilisateur ne peut plus baisser le plafond pour limiter le coût.
    monkeypatch.setattr(config, "MODEL", "local:borne", raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 2_000, raising=False)

    graph.creer_modele()

    assert creations.plafond("local:borne") == 2_000


@pytest.mark.parametrize("id_", ["local:nu", ID_INCONNU])
def test_sans_fenetre_ni_sortie_connues_le_reglage_part_tel_quel(
    connexion_locale, creations, monkeypatch, id_
):
    # Bug attrapé : un plafond inventé (0, 4000 ou `None`) pour un modèle dont rien n'est connu,
    # au lieu du réglage de l'utilisateur.
    monkeypatch.setattr(config, "MODEL", id_, raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 32_000, raising=False)

    graph.creer_modele()

    assert creations.plafond(id_) == 32_000


def test_le_modele_d_un_agent_suit_la_meme_borne(connexion_locale, creations, monkeypatch):
    # Bug attrapé : `CacheModeles` passe le réglage brut : un agent sur un petit modèle local
    # reçoit 32 000 alors que la conversation est bornée.
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 32_000, raising=False)

    agents.CacheModeles(connexion_locale).modele("local:petit")
    agents.CacheModeles(connexion_locale).modele("local:borne")

    assert creations.plafond("local:petit") == 4000
    assert creations.plafond("local:borne") == 4096


# --- 4. Plafond du contexte (spec 54) -----------------------------------------------------------


class ModeleProfile(BaseChatModel):
    """Rend « Réponse. » et compte ses appels ; porte un `profile` (fenêtre du modèle)."""

    appels: int = 0
    recus: list[list[BaseMessage]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "faux-modele-profil-81"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleProfile":
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.appels += 1
        self.recus.append(list(messages))
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="Réponse."))])


GRAND_LOCAL = {"id": "grand", "nom": "Grand local", "outils": True, "fenetre": 200_000}


@pytest.fixture
def grand_modele_local(projet, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Modèle de fenêtre 200 000 sans sortie connue, réglage brut à 300 000 : plafond effectif
    100 000 (moitié de la fenêtre), plafond du contexte 200 000 - 100 000 = 100 000."""
    declarer(projet.racine, GRAND_LOCAL)
    monkeypatch.setattr(config, "DATA_DIR", projet.racine, raising=False)
    monkeypatch.setattr(config, "MODEL", "local:grand", raising=False)
    monkeypatch.setattr(config, "MODELES_PERMIS", ["local:grand"], raising=False)
    monkeypatch.setattr(config, "MAX_CONTEXTE_APPEL_TOKENS", 1_000_000, raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 300_000, raising=False)
    monkeypatch.setattr(config, "BUDGET_TOKENS_PAR_FIL", 50_000_000, raising=False)
    return projet


def envoyer(projet: Any, texte: str, modele: ModeleProfile) -> AIMessage:
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    fil: RunnableConfig = {"configurable": {"thread_id": "fil-81"}}
    sortie = agent.invoke(
        {"messages": [{"role": "user", "content": texte}], "projet": projet.id}, fil
    )
    dernier = sortie["messages"][-1]
    assert isinstance(dernier, AIMessage)
    return dernier


def test_le_plafond_du_contexte_se_calcule_avec_le_max_tokens_effectif(grand_modele_local):
    # Bug attrapé : le plafond du contexte garde `fenetre - MAX_TOKENS_SORTIE` brut : un réglage
    # relevé au-delà de la fenêtre bloque tout appel (« conversation trop longue » dès le 1er).
    modele = ModeleProfile(profile={"tool_calling": True, "max_input_tokens": 200_000})

    dernier = envoyer(grand_modele_local, "CA par ville ?", modele)

    assert modele.appels == 1
    assert str(dernier.content) == "Réponse."
    assert str(dernier.content) != PLAFOND_CONTEXTE


def test_un_contexte_au_dela_du_plafond_effectif_n_est_pas_envoye(grand_modele_local):
    # Bug attrapé : le plafond du contexte ne tient plus compte de la sortie réservée : 150 000
    # tokens partent vers une fenêtre de 200 000 avec 100 000 de sortie demandés.
    modele = ModeleProfile(profile={"tool_calling": True, "max_input_tokens": 200_000})
    texte = "Analyse : " + ("trimestre " * 60_000)  # environ 150 000 tokens estimés

    dernier = envoyer(grand_modele_local, texte, modele)

    assert modele.appels == 0
    assert str(dernier.content) == PLAFOND_CONTEXTE


# --- 5. Changement sans redémarrage -------------------------------------------------------------


def test_enregistrer_max_tokens_sortie_recree_le_modele_de_la_conversation(
    env, graphe, projet, creations
):
    # Bug attrapé : le modèle par défaut, créé au premier message, garde son ancien plafond
    # jusqu'au redémarrage du serveur : relever le réglage ne sert à rien tout de suite.
    agent = build_agent(graph.creer_modele, InMemorySaver(), racine=projet.racine)
    fil: RunnableConfig = {"configurable": {"thread_id": "fil-81-sortie"}}
    message = {"messages": [{"role": "user", "content": "CA par ville ?"}], "projet": projet.id}
    agent.invoke(message, fil)

    reussite(definir(graphe, {"MAX_TOKENS_SORTIE": 8_000}))
    second = agent.invoke(message, fil)

    assert [n for n, _ in creations.notees] == [ID_SONNET, ID_SONNET]
    assert creations.notees[-1] == (ID_SONNET, 8_000)
    assert str(second["messages"][-1].content) == f"Réponse de {ID_SONNET}."


def test_enregistrer_max_tokens_sortie_recree_le_modele_d_un_agent(
    env, graphe, tmp_path, creations
):
    # Bug attrapé : `CacheModeles` garde le modèle d'un agent créé avant le changement : l'agent
    # reste coupé à l'ancien plafond.
    cache = agents.CacheModeles(tmp_path)
    cache.modele(ID_DS_CHAT)

    reussite(definir(graphe, {"MAX_TOKENS_SORTIE": 8_000}))
    cache.modele(ID_DS_CHAT)

    assert [n for n, _ in creations.notees] == [ID_DS_CHAT, ID_DS_CHAT]
    assert creations.notees[-1] == (ID_DS_CHAT, 8_000)


class Gardien:
    """Un objet qui garde des modèles (comme `_ModeleGarde` des assistants) : compte ses oublis."""

    def __init__(self) -> None:
        self.oublis = 0

    def oublier(self) -> None:
        self.oublis += 1


@pytest.mark.parametrize(
    ("nom", "valeur"), [("MAX_TOKENS_SORTIE", 8_000), ("MAX_TOKENS_ASSISTANT", 4_000)]
)
def test_enregistrer_un_plafond_de_sortie_fait_oublier_les_modeles_crees(graphe, nom, valeur):
    # Bug attrapé : seul `MODEL` déclenche l'oubli (spec 62) : le modèle d'un assistant garde
    # l'ancien `MAX_TOKENS_ASSISTANT` jusqu'au redémarrage.
    gardien = Gardien()
    cles.a_oublier(gardien)

    reussite(definir(graphe, {nom: valeur}))

    assert gardien.oublis >= 1


def retablir(graphe: Any, nom: str) -> dict[str, Any]:
    return asyncio.run(graphe.ainvoke({"action": "retablir_reglage", "nom": nom}))


def test_retablir_max_tokens_sortie_recree_le_modele_d_un_agent_au_defaut(
    env, graphe, tmp_path, creations
):
    # Bug attrapé (relecture) : seul l'enregistrement fait oublier les modèles : après
    # « Rétablir », un agent garde le plafond enregistré (8 000) au lieu du défaut (32 000).
    reussite(definir(graphe, {"MAX_TOKENS_SORTIE": 8_000}))
    cache = agents.CacheModeles(tmp_path)
    cache.modele(ID_DS_CHAT)

    reussite(retablir(graphe, "MAX_TOKENS_SORTIE"))
    cache.modele(ID_DS_CHAT)

    assert creations.notees == [(ID_DS_CHAT, 8_000), (ID_DS_CHAT, 32_000)]


def test_un_plafond_donne_par_une_fonction_suit_le_reglage_au_modele_suivant(
    env, graphe, tmp_path, creations
):
    # Bug attrapé (relecture) : la fonction passée à `CacheModeles` (modèles des projets sensibles
    # des assistants) lue une seule fois, à la construction : le modèle recréé après l'oubli garde
    # l'ancien `MAX_TOKENS_ASSISTANT` jusqu'au redémarrage.
    cache = agents.CacheModeles(tmp_path, lambda: config.MAX_TOKENS_ASSISTANT)
    cache.modele(ID_DS_CHAT)

    reussite(definir(graphe, {"MAX_TOKENS_ASSISTANT": 4_000}))
    cache.modele(ID_DS_CHAT)

    assert creations.notees == [(ID_DS_CHAT, 8_000), (ID_DS_CHAT, 4_000)]


# --- 6. Assistants ------------------------------------------------------------------------------


def test_un_assistant_recoit_max_tokens_assistant(creations, monkeypatch, tmp_path):
    # Bug attrapé : l'assistant reçoit `MAX_TOKENS_SORTIE` (32 000) ou un plafond codé en dur.
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    monkeypatch.setattr(config, "MODEL", ID_INCONNU, raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 32_000, raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_ASSISTANT", 8_000, raising=False)

    assistant.creer_modele_assistant()

    assert creations.plafond(ID_INCONNU) == 8_000


@pytest.mark.parametrize(("id_", "attendu"), [("local:petit", 4000), ("local:borne", 4096)])
def test_le_max_tokens_d_un_assistant_est_borne_par_le_modele(
    connexion_locale, creations, monkeypatch, id_, attendu
):
    # Bug attrapé : la borne par la fenêtre et la sortie maximale appliquée à la conversation
    # seulement : l'assistant demande 8 000 tokens à un modèle de 8 000 de fenêtre.
    monkeypatch.setattr(config, "MODEL", id_, raising=False)
    monkeypatch.setattr(config, "MAX_TOKENS_ASSISTANT", 64_000, raising=False)

    assistant.creer_modele_assistant()

    assert creations.plafond(id_) == attendu


def test_le_modele_d_un_projet_sensible_suit_max_tokens_assistant_borne(
    connexion_locale, creations
):
    # Bug attrapé : `CacheModeles(racine, max_tokens)` des assistants passe sa valeur brute sans
    # la borner par la fenêtre du modèle local.
    agents.CacheModeles(connexion_locale, 8_000).modele("local:petit")
    agents.CacheModeles(connexion_locale, 8_000).modele("local:nu")

    assert creations.plafond("local:petit") == 4000
    assert creations.plafond("local:nu") == 8_000
