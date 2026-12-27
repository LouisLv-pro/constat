"""Spec 62 : réglages du harnais modifiables depuis l'app (décision 0019).

Seize réglages en liste blanche (`reglages.py`). Ordre des sources : variable
`CONSTAT_<NOM>`, puis fichier de l'utilisateur `$CONSTAT_DATA_DIR/reglages.json`, puis défaut de
`config.py`. Actions `definir_reglages` (`valeurs`) et `retablir_reglage` (`nom`) du graphe
`projet` ; la valeur enregistrée est posée sur le module `config`, sans le recharger.

Environnement de chaque test : les seize `CONSTAT_<NOM>`, `CONSTAT_MODELES_PERMIS` et les clés
retirés, `CONSTAT_DATA_DIR` posé sur `tmp_path` (jamais le dossier de l'utilisateur), `config`
rechargé au début (un « démarrage ») et à la fin, l'environnement rétabli. Les actions passent par
`asyncio.run(graphe.ainvoke(...))`, le chemin du serveur. Aucun réseau, aucune clé.

Formes fixées par ces tests au-delà de la spec (hypothèses) :
- chaque réglage de `lire_reglages()` porte, en plus de `nom`, `libelle`, `valeur`, `defaut` et
  `source` : `type` (`liste`, `entier`, `nombre` ou `texte`), `min` et `max` (bornes d'un nombre,
  longueur d'un texte ; `None` pour une liste) et `choix` (liste des valeurs permises pour une
  liste, `None` sinon). `surcharge` et `variable` peuvent rester ;
- `choix` de `NIVEAU_RAISONNEMENT` : `""` (« Auto »), puis les cinq niveaux de `low` à `max` ;
  `choix` de `MODEL` : les modèles permis et actifs (`modeles.permis()`), lus à l'appel ;
- `ignores` (racine de `lire_reglages()`) : une liste dont chaque entrée est le nom du réglage
  ignoré, ou un objet qui le porte dans `nom` ; un fichier illisible y laisse au moins une entrée ;
- un refus de `definir_reglages` rend `ok: False` ; le nom (ou le libellé) de chaque réglage
  refusé et la borne franchie figurent dans la sortie (`erreur`, ou un détail dans `resultat`) ;
- une valeur du mauvais type n'est pas convertie : `"5"` ou `True` pour un entier sont refusés ;
  un entier vaut pour un réglage `nombre`.
"""

import asyncio
import importlib
import json
import os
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

from constat import agents, assistant, config, graph, modeles
from constat import reglages as module_reglages
from constat.graph import build_agent
from constat.graphe_projet import ERREUR_GENERIQUE, build_graphe_projet

# Tableau de la spec : (libellé, type, min, max). Les bornes d'un texte sont sa longueur.
TABLEAU: dict[str, tuple[str, str, float | None, float | None]] = {
    "MODEL": ("Modèle par défaut", "liste", None, None),
    "NIVEAU_RAISONNEMENT": ("Réflexion par défaut", "liste", None, None),
    "MODELE_DECISION": ("Modèle de décision", "texte", 1, 100),
    "BUDGET_TOKENS_PAR_FIL": ("Budget de tokens par fil", "entier", 10_000, 50_000_000),
    "BUDGET_COUT_PAR_FIL": ("Budget de coût par fil (dollars)", "nombre", 0.1, 1000),
    "MAX_APPELS_MODELE_PAR_TOUR": ("Appels du modèle par tour (maximum)", "entier", 1, 200),
    "MAX_APPELS_OUTILS_PAR_TOUR": ("Appels d'outils par tour (maximum)", "entier", 1, 400),
    "MAX_TOKENS_SORTIE": ("Tokens de sortie par appel (maximum)", "entier", 1000, 384_000),
    "MAX_TOKENS_ASSISTANT": ("Tokens de sortie d'un assistant (maximum)", "entier", 500, 64_000),
    "DELAI_REQUETE_S": ("Délai d'une requête (secondes)", "entier", 1, 300),
    "MAX_SOURCE_MO": ("Taille maximale d'une source (Mo)", "entier", 1, 500),
    "MAX_MARQUE_KO": ("Taille maximale de la marque (Ko)", "entier", 16, 4096),
    "MAX_LOGO_KO": ("Taille maximale du logo (Ko)", "entier", 16, 8192),
    "MAX_MEMOIRE_CARACTERES": ("Taille maximale de la mémoire (caractères)", "entier", 500, 20_000),
    "SEUIL_HORS_SUJET": ("Seuil hors sujet (Jev)", "nombre", 0, 1),
    "SEUIL_CONFIANCE_POLARITE": ("Seuil de confiance de la polarité (Jev)", "nombre", 0, 1),
}
DEFAUTS: dict[str, Any] = {
    "MODEL": "openrouter:anthropic/claude-sonnet-5.5",
    "NIVEAU_RAISONNEMENT": "",
    "MODELE_DECISION": "jev-1.13.0",
    "BUDGET_TOKENS_PAR_FIL": 3_000_000,
    "BUDGET_COUT_PAR_FIL": 5.0,
    "MAX_APPELS_MODELE_PAR_TOUR": 30,
    "MAX_APPELS_OUTILS_PAR_TOUR": 60,
    "MAX_TOKENS_SORTIE": 32_000,
    "MAX_TOKENS_ASSISTANT": 8000,
    "DELAI_REQUETE_S": 10,
    "MAX_SOURCE_MO": 20,
    "MAX_MARQUE_KO": 512,
    "MAX_LOGO_KO": 1024,
    "MAX_MEMOIRE_CARACTERES": 4000,
    "SEUIL_HORS_SUJET": 0.15,
    "SEUIL_CONFIANCE_POLARITE": 0.6,
}
NIVEAUX = ["", "low", "medium", "high", "xhigh", "max"]
SOURCES = {"environnement", "utilisateur", "defaut"}

ID_SONNET = "openrouter:anthropic/claude-sonnet-5.5"  # défaut, livré
ID_DS_CHAT = "deepseek:deepseek-chat"  # livré, courant
ID_HAIKU = "anthropic:claude-haiku-5-5"  # livré, courant
ID_ANCIEN = "openrouter:essai/ancien-qzx"
ID_INCONNU = "openrouter:inconnu/modele-qzx"
LIVRES = {e["id"]: e for e in json.loads(modeles.CHEMIN_LIVRE.read_text(encoding="utf-8"))}

# Réglage de contrôle (une écriture valide avant chaque refus) et réglage frère (valide, envoyé
# avec la valeur refusée) : ni l'un ni l'autre ne figure parmi les refus éprouvés.
CONTROLE = ("SEUIL_CONFIANCE_POLARITE", 0.5)
FRERE = ("MAX_SOURCE_MO", 42)

PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ville"
VARIABLES = [
    *(f"CONSTAT_{nom}" for nom in TABLEAU),
    "CONSTAT_MODELES_PERMIS",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
]


# --- Environnement et aides ---------------------------------------------------------------------


def recharge(env: pytest.MonkeyPatch) -> None:
    """Un démarrage : `config` relu (environnement, puis fichier). Le rechargement rend leurs
    défauts aux réglages que `conftest` coupe pour tous les tests : ils sont coupés de nouveau."""
    importlib.reload(config)
    env.setattr(config, "POINT_DE_CACHE", "non")
    for decision in ("NATURE", "MEMOIRE", "SKILL", "SENSIBLE", "ROLE", "ADDITIVITE", "COMPOSITION"):
        env.setattr(config, f"JEV_{decision}", "coupe", raising=False)


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[pytest.MonkeyPatch]:
    with monkeypatch.context() as m:
        for nom in VARIABLES:
            m.delenv(nom, raising=False)
        # Spec 72 : seuls les modèles d'un fournisseur connecté sont permis. Valeurs factices.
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
def graphe(tmp_path: Path) -> Any:
    return build_graphe_projet(tmp_path)


def agir(graphe: Any, **entree: Any) -> dict[str, Any]:
    return asyncio.run(graphe.ainvoke(entree))


def definir(graphe: Any, valeurs: Any) -> dict[str, Any]:
    return agir(graphe, action="definir_reglages", valeurs=valeurs)


def retablir(graphe: Any, nom: Any) -> dict[str, Any]:
    return agir(graphe, action="retablir_reglage", nom=nom)


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    """Un refus de l'action elle-même : ni « action inconnue », ni l'erreur générique d'une
    exception imprévue (`KeyError`, `ValueError`). Rend le texte de la sortie."""
    assert sortie["ok"] is False, sortie
    texte = json.dumps(sortie, ensure_ascii=False)
    assert "Action inconnue" not in texte and "Argument manquant" not in texte, texte
    assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip(), sortie
    assert sortie["erreur"] != ERREUR_GENERIQUE, sortie
    return texte


def nomme(texte: str, nom: str) -> bool:
    return nom in texte or TABLEAU[nom][0] in texte


def porte_la_borne(texte: str, borne: str) -> bool:
    """La borne figure dans le texte, écrite `10 000`, `10000`, `0,1` ou `0.1`, et pas comme
    morceau d'un autre nombre (`50` n'est pas dans `501`, `1` n'est pas dans `1,5`)."""
    # `\s` couvre aussi l'espace insécable et l'espace fine insécable des milliers.
    propre = re.sub(r"(?<=\d)\s(?=\d{3}(?!\d))", "", texte)
    propre = re.sub(r"(?<=\d),(?=\d)", ".", propre)
    return re.search(rf"(?<![\d.]){re.escape(borne)}(?!\d|\.\d)", propre) is not None


def fichier(racine: Path) -> Path:
    return racine / "reglages.json"


def lu(racine: Path) -> dict[str, Any]:
    return json.loads(fichier(racine).read_text(encoding="utf-8"))


def octets(racine: Path) -> bytes | None:
    chemin = fichier(racine)
    return chemin.read_bytes() if chemin.exists() else None


def ecrire(racine: Path, contenu: Any) -> None:
    brut = contenu if isinstance(contenu, bytes) else json.dumps(contenu).encode()
    fichier(racine).write_bytes(brut)


def rendus() -> dict[str, dict[str, Any]]:
    return {r["nom"]: r for r in module_reglages.lire_reglages()["reglages"]}


def noms_ignores(reponse: dict[str, Any]) -> set[str]:
    ignores = reponse["ignores"]
    assert isinstance(ignores, list), ignores
    return {e if isinstance(e, str) else e.get("nom") for e in ignores}


def controle(graphe: Any, racine: Path) -> bytes:
    """Une écriture valide, preuve que l'action existe et écrit ; rend le fichier écrit."""
    nom, valeur = CONTROLE
    reussite(definir(graphe, {nom: valeur}))
    assert getattr(config, nom) == valeur
    contenu = octets(racine)
    assert contenu is not None and json.loads(contenu) == {nom: valeur}
    return contenu


def question(projet: str) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": "CA par ville ?"}], "projet": projet}


# --- lire_reglages ------------------------------------------------------------------------------


def test_lire_reglages_rend_les_seize_reglages_avec_valeur_defaut_source_et_bornes(graphe):
    # Bug attrapé : `NIVEAU_RAISONNEMENT` ou `BUDGET_COUT_PAR_FIL` absents de la liste blanche ;
    # un libellé qui diverge de la spec ; un défaut qui ne suit pas `config.py` ; `source` absente
    # ou fausse sans variable ni fichier ; une borne fausse ou manquante (l'interface validerait
    # contre rien) ; `ignores` absent ; l'action `reglages` qui ne rend pas les mêmes champs.
    reponse = module_reglages.lire_reglages()

    reglages = {r["nom"]: r for r in reponse["reglages"]}
    assert sorted(reglages) == sorted(TABLEAU)
    assert len(reponse["reglages"]) == 16
    for nom, (libelle, type_, minimum, maximum) in TABLEAU.items():
        r = reglages[nom]
        assert r["libelle"] == libelle, nom
        assert r["valeur"] == r["defaut"] == DEFAUTS[nom] == getattr(config, nom), nom
        assert r["source"] == "defaut", nom
        assert r["type"] == type_, nom
        if minimum is None:
            assert (r["min"], r["max"]) == (None, None), nom
            assert isinstance(r["choix"], list) and r["choix"], nom
        else:
            assert r["min"] == pytest.approx(minimum), nom
            assert r["max"] == pytest.approx(maximum), nom
            assert r["choix"] is None, nom
    assert reponse["ignores"] == []

    par_action = reussite(agir(graphe, action="reglages"))
    assert {r["nom"] for r in par_action["reglages"]} == set(TABLEAU)
    assert par_action["ignores"] == []
    assert {r["source"] for r in par_action["reglages"]} == {"defaut"}


def test_les_choix_de_model_sont_les_modeles_actifs_et_ceux_de_la_reflexion_auto_et_cinq_niveaux(
    tmp_path,
):
    # Bug attrapé : `MODEL` sans choix, ou ses choix figés à l'import (un modèle désactivé dans la
    # rubrique Modèles reste proposé) ; la réflexion sans « Auto » (`""`) ou avec un niveau de
    # trop (`minimal`, `none`), ou dans le désordre.
    assert ID_HAIKU in rendus()["MODEL"]["choix"]
    desactive = LIVRES[ID_HAIKU] | {"actif": False}
    (tmp_path / "modeles.json").write_text(json.dumps([desactive]), encoding="utf-8")
    assert ID_HAIKU not in modeles.permis()

    reglages = rendus()

    choix = reglages["MODEL"]["choix"]
    assert sorted(choix) == sorted(modeles.permis())
    assert ID_SONNET in choix and ID_DS_CHAT in choix
    assert ID_HAIKU not in choix
    assert reglages["NIVEAU_RAISONNEMENT"]["choix"] == NIVEAUX


# --- Ordre des sources --------------------------------------------------------------------------


def test_l_environnement_l_emporte_sur_le_fichier_et_le_fichier_sur_le_defaut(env, tmp_path):
    # Bug attrapé : le fichier appliqué après l'environnement (`CONSTAT_MODEL=… pnpm evals` ne
    # testerait plus le modèle demandé) ; le fichier jamais lu au démarrage ; `source` qui dit
    # `defaut` pour une valeur du fichier ; `defaut` remplacé par la valeur du fichier.
    ecrire(tmp_path, {"MAX_SOURCE_MO": 7, "MAX_LOGO_KO": 64, "MODEL": ID_DS_CHAT})
    env.setenv("CONSTAT_MAX_SOURCE_MO", "5")
    recharge(env)

    reglages = rendus()

    assert config.MAX_SOURCE_MO == 5
    source = reglages["MAX_SOURCE_MO"]
    assert (source["valeur"], source["source"]) == (5, "environnement")
    assert config.MAX_LOGO_KO == 64
    logo = reglages["MAX_LOGO_KO"]
    assert (logo["valeur"], logo["defaut"], logo["source"]) == (64, 1024, "utilisateur")
    assert config.MODEL == ID_DS_CHAT
    assert (reglages["MODEL"]["source"], reglages["MODEL"]["defaut"]) == ("utilisateur", ID_SONNET)
    marque = reglages["MAX_MARQUE_KO"]
    assert (marque["valeur"], marque["source"]) == (512, "defaut")
    assert {r["source"] for r in reglages.values()} <= SOURCES


def test_une_variable_vide_ne_fixe_pas_le_reglage_et_laisse_le_fichier_s_appliquer(
    env, graphe, tmp_path
):
    # Bug attrapé : `CONSTAT_MAX_LOGO_KO=""` (variable posée mais vide) pris pour une valeur de
    # l'environnement : le fichier est ignoré et le réglage verrouillé à tort.
    ecrire(tmp_path, {"MAX_LOGO_KO": 64})
    env.setenv("CONSTAT_MAX_LOGO_KO", "  ")
    recharge(env)

    assert config.MAX_LOGO_KO == 64
    assert rendus()["MAX_LOGO_KO"]["source"] == "utilisateur"
    reussite(definir(graphe, {"MAX_LOGO_KO": 128}))
    assert config.MAX_LOGO_KO == 128


# --- Enregistrer --------------------------------------------------------------------------------


def test_enregistrer_ecrit_reglages_json_et_le_tour_suivant_s_arrete_apres_un_appel(
    env, graphe, tmp_path, projet, faux_modele, appels_sans_fin
):
    # Bug attrapé : la valeur écrite dans le fichier mais pas posée sur `config` (elle ne vaut
    # qu'au redémarrage) ; `config` rechargé en entier (toute autre valeur posée en cours de route
    # est perdue) ; l'entier écrit comme texte ; `source` restée `defaut` ; le plafond d'appels
    # au modèle lu ailleurs que dans `config`.
    env.setattr(config, "MAX_COLONNES", 7)  # posé à la main : un rechargement le perdrait

    reussite(definir(graphe, {"MAX_APPELS_MODELE_PAR_TOUR": 1}))

    assert lu(tmp_path) == {"MAX_APPELS_MODELE_PAR_TOUR": 1}
    assert isinstance(lu(tmp_path)["MAX_APPELS_MODELE_PAR_TOUR"], int)
    assert config.MAX_APPELS_MODELE_PAR_TOUR == 1
    assert config.MAX_COLONNES == 7
    rendu = rendus()["MAX_APPELS_MODELE_PAR_TOUR"]
    assert (rendu["valeur"], rendu["defaut"], rendu["source"]) == (1, 30, "utilisateur")

    # Le serveur appelle la fabrique du graphe à chaque run : l'agent est construit après coup.
    modele = faux_modele(
        appels_sans_fin("interroger", {"sql": PAR_VILLE, "id": "boucle", "description": "CA"})
    )
    agent = build_agent(modele, racine=projet.racine)
    agent.invoke(question(projet.id))

    assert modele.appels == 1


def test_un_second_enregistrement_garde_les_valeurs_du_premier(graphe, tmp_path):
    # Bug attrapé : le fichier réécrit avec les seules valeurs du dernier enregistrement (le
    # réglage du premier revient à son défaut au redémarrage) ; un nombre écrit comme texte.
    reussite(definir(graphe, {"MAX_APPELS_MODELE_PAR_TOUR": 3}))
    reussite(definir(graphe, {"MAX_LOGO_KO": 64, "SEUIL_HORS_SUJET": 0.3}))

    attendu = {"MAX_APPELS_MODELE_PAR_TOUR": 3, "MAX_LOGO_KO": 64, "SEUIL_HORS_SUJET": 0.3}
    assert lu(tmp_path) == attendu
    assert (config.MAX_APPELS_MODELE_PAR_TOUR, config.MAX_LOGO_KO) == (3, 64)
    assert config.SEUIL_HORS_SUJET == 0.3


@pytest.mark.parametrize(
    ("nom", "valeur"),
    [
        ("MAX_APPELS_MODELE_PAR_TOUR", 1),
        ("MAX_APPELS_MODELE_PAR_TOUR", 200),
        ("MAX_APPELS_OUTILS_PAR_TOUR", 400),
        ("DELAI_REQUETE_S", 300),
        ("BUDGET_TOKENS_PAR_FIL", 10_000),
        ("BUDGET_TOKENS_PAR_FIL", 50_000_000),
        ("BUDGET_COUT_PAR_FIL", 0.1),
        ("BUDGET_COUT_PAR_FIL", 1000),
        ("BUDGET_COUT_PAR_FIL", 5),
        ("MAX_MARQUE_KO", 16),
        ("MAX_LOGO_KO", 8192),
        ("MAX_MEMOIRE_CARACTERES", 500),
        ("MAX_MEMOIRE_CARACTERES", 20_000),
        ("SEUIL_HORS_SUJET", 0),
        ("SEUIL_HORS_SUJET", 1),
        ("MODELE_DECISION", "jev-1.14.0"),
        ("MODELE_DECISION", "j" * 100),
        ("NIVEAU_RAISONNEMENT", "medium"),
        ("NIVEAU_RAISONNEMENT", "max"),
        ("MODEL", ID_DS_CHAT),
    ],
)
def test_une_valeur_permise_ou_a_la_borne_est_acceptee_et_posee_sur_config(
    graphe, tmp_path, nom, valeur
):
    # Bug attrapé : une borne exclue (`< 50` au lieu de `<= 50`) ; un entier refusé pour un
    # réglage `nombre` (5 dollars de la spec) ; une longueur de 100 caractères refusée ; un
    # niveau ou un modèle permis refusé.
    reussite(definir(graphe, {nom: valeur}))

    assert getattr(config, nom) == valeur
    assert lu(tmp_path) == {nom: valeur}
    assert rendus()[nom]["source"] == "utilisateur"


def test_choisir_auto_pour_la_reflexion_par_defaut_est_accepte(graphe, tmp_path):
    # Bug attrapé : « Auto » (valeur vide) refusé comme un niveau inconnu : impossible de revenir
    # au défaut du fournisseur après avoir choisi un niveau.
    reussite(definir(graphe, {"NIVEAU_RAISONNEMENT": "high"}))
    reussite(definir(graphe, {"NIVEAU_RAISONNEMENT": ""}))

    assert config.NIVEAU_RAISONNEMENT == ""
    assert rendus()["NIVEAU_RAISONNEMENT"]["valeur"] == ""


# --- Refus : bornes, type, ensemble annulé ------------------------------------------------------


@pytest.mark.parametrize(
    ("nom", "valeur", "borne"),
    [
        ("MAX_APPELS_MODELE_PAR_TOUR", 0, "1"),
        ("MAX_APPELS_MODELE_PAR_TOUR", 201, "200"),
        ("MAX_APPELS_OUTILS_PAR_TOUR", 401, "400"),
        ("DELAI_REQUETE_S", 301, "300"),
        ("MAX_MARQUE_KO", 15, "16"),
        ("MAX_LOGO_KO", 8193, "8192"),
        ("MAX_MEMOIRE_CARACTERES", 499, "500"),
        ("BUDGET_TOKENS_PAR_FIL", 9_999, "10000"),
        ("BUDGET_COUT_PAR_FIL", 0.05, "0.1"),
        ("BUDGET_COUT_PAR_FIL", 0, "0.1"),
        ("BUDGET_COUT_PAR_FIL", 1000.5, "1000"),
        ("SEUIL_HORS_SUJET", 1.5, "1"),
        ("SEUIL_HORS_SUJET", -0.1, "0"),
        ("MODELE_DECISION", "j" * 101, "100"),
    ],
)
def test_une_valeur_hors_bornes_est_refusee_avec_sa_borne_et_rien_n_est_ecrit(
    graphe, tmp_path, nom, valeur, borne
):
    # Bug attrapé : une borne non contrôlée (plafond d'appels à 0 : plus aucun tour ne répond) ;
    # un message sans la borne ; les valeurs valides du même envoi écrites quand même (ensemble
    # non annulé) ; la valeur refusée posée sur `config` avant le contrôle.
    avant = controle(graphe, tmp_path)
    frere, valeur_frere = FRERE

    texte = echec(definir(graphe, {frere: valeur_frere, nom: valeur}))

    assert nomme(texte, nom), texte
    assert porte_la_borne(texte, borne), texte
    assert octets(tmp_path) == avant
    assert getattr(config, nom) == DEFAUTS[nom]
    assert getattr(config, frere) == DEFAUTS[frere]


@pytest.mark.parametrize(
    ("nom", "valeur"),
    [
        ("MAX_APPELS_MODELE_PAR_TOUR", True),
        ("MAX_APPELS_MODELE_PAR_TOUR", "5"),
        ("MAX_APPELS_MODELE_PAR_TOUR", 1.5),
        ("MAX_APPELS_MODELE_PAR_TOUR", "douze"),
        ("DELAI_REQUETE_S", [10]),
        ("BUDGET_COUT_PAR_FIL", "5"),
        ("SEUIL_HORS_SUJET", False),
        ("MODELE_DECISION", 42),
        ("MODELE_DECISION", ""),
        ("MODELE_DECISION", "jev 1.14.0"),
        ("MODELE_DECISION", "jev-1.14.0\n"),
        ("NIVEAU_RAISONNEMENT", "minimal"),
        ("NIVEAU_RAISONNEMENT", "Moyenne"),
        ("NIVEAU_RAISONNEMENT", 3),
    ],
)
def test_une_valeur_du_mauvais_type_est_refusee_et_annule_l_ensemble(graphe, tmp_path, nom, valeur):
    # Bug attrapé : `True` accepté comme l'entier 1 (`bool` est un `int` en Python) ; un texte
    # converti en nombre sans le dire ; un entier coupé (`1.5` devient 1) ; un modèle de décision
    # vide ou avec un blanc (identifiant invalide pour Jev) ; un niveau de réflexion inconnu ou
    # son libellé français envoyé à la place de la valeur ; le frère valide écrit quand même.
    avant = controle(graphe, tmp_path)
    frere, valeur_frere = FRERE

    texte = echec(definir(graphe, {frere: valeur_frere, nom: valeur}))

    assert nomme(texte, nom), texte
    assert octets(tmp_path) == avant
    assert getattr(config, nom) == DEFAUTS[nom]
    assert getattr(config, frere) == DEFAUTS[frere]


def test_plusieurs_refus_sont_rendus_chacun_avec_sa_borne(graphe, tmp_path):
    # Bug attrapé : seul le premier refus est rendu (l'utilisateur corrige un champ, renvoie, et
    # découvre le suivant) ; un refus rendu sans le réglage qu'il concerne.
    avant = controle(graphe, tmp_path)
    valeurs = {"MAX_APPELS_MODELE_PAR_TOUR": 201, "DELAI_REQUETE_S": 301, "MAX_MARQUE_KO": 600}

    texte = echec(definir(graphe, valeurs))

    assert nomme(texte, "MAX_APPELS_MODELE_PAR_TOUR") and porte_la_borne(texte, "200"), texte
    assert nomme(texte, "DELAI_REQUETE_S") and porte_la_borne(texte, "300"), texte
    assert octets(tmp_path) == avant
    assert config.MAX_MARQUE_KO == 512


# --- Refus : environnement, hors liste ----------------------------------------------------------


@pytest.mark.parametrize(
    ("nom", "brut", "fixe", "nouvelle"),
    [
        ("MAX_SOURCE_MO", "5", 5, 6),
        ("MODEL", ID_DS_CHAT, ID_DS_CHAT, ID_SONNET),
        ("NIVEAU_RAISONNEMENT", "high", "high", "low"),
    ],
)
def test_un_reglage_fixe_par_l_environnement_est_refuse_a_la_modification(
    env, graphe, tmp_path, nom, brut, fixe, nouvelle
):
    # Bug attrapé : le serveur accepte de modifier un réglage que `CONSTAT_<NOM>` fixe (la valeur
    # change jusqu'au redémarrage, puis l'environnement reprend la main sans prévenir) ; rétablir
    # le défaut écrase la valeur de l'environnement ; les autres valeurs de l'envoi écrites.
    env.setenv(f"CONSTAT_{nom}", brut)
    recharge(env)
    assert rendus()[nom]["source"] == "environnement"
    avant = controle(graphe, tmp_path)

    texte = echec(definir(graphe, {"MAX_MARQUE_KO": 256, nom: nouvelle}))

    assert nomme(texte, nom), texte
    assert getattr(config, nom) == fixe
    assert config.MAX_MARQUE_KO == 512
    assert octets(tmp_path) == avant
    retablir(graphe, nom)
    assert getattr(config, nom) == fixe
    assert rendus()[nom]["source"] == "environnement"


@pytest.mark.parametrize(
    ("nom", "valeur"),
    [
        ("MAX_COLONNES", 7),
        ("DATA_DIR", "/tmp/ailleurs-qzx"),
        ("MODELES_PERMIS", [ID_INCONNU]),
        ("CONTROLE_CONVERSATION", False),
        ("max_source_mo", 5),
        ("__dict__", {}),
        ("", 5),
    ],
)
def test_un_nom_hors_liste_blanche_est_refuse_sans_rien_ecrire(graphe, tmp_path, nom, valeur):
    # Bug attrapé : `definir_reglages` pose n'importe quel attribut de `config` (le dossier des
    # données, les modèles permis ou un garde-fou coupés depuis l'interface) ; la casse ignorée ;
    # le nom écrit dans `reglages.json` ; le frère valide écrit quand même.
    avant_attribut = getattr(config, nom, "<absent>") if nom else "<absent>"
    avant = controle(graphe, tmp_path)
    frere, valeur_frere = FRERE

    texte = echec(definir(graphe, {frere: valeur_frere, nom: valeur}))

    assert octets(tmp_path) == avant
    if nom:
        assert nom in texte, texte
        assert getattr(config, nom, "<absent>") == avant_attribut
    assert getattr(config, frere) == DEFAUTS[frere]


def test_retablir_un_nom_hors_liste_blanche_est_refuse(graphe, tmp_path):
    # Bug attrapé : `retablir_reglage` retire ou remet à zéro un attribut de `config` hors liste.
    controle(graphe, tmp_path)

    echec(retablir(graphe, "MAX_COLONNES"))
    echec(retablir(graphe, "DATA_DIR"))

    assert config.MAX_COLONNES == 200
    assert Path(config.DATA_DIR) == tmp_path


@pytest.mark.parametrize("valeurs", ["MAX_SOURCE_MO=5", [["MAX_SOURCE_MO", 5]], 5])
def test_des_valeurs_qui_ne_sont_pas_un_objet_sont_refusees(graphe, tmp_path, valeurs):
    # Bug attrapé : une liste de paires ou un texte lu comme un objet, ou une exception non
    # rendue (erreur générique au lieu d'un refus clair).
    avant = controle(graphe, tmp_path)

    echec(definir(graphe, valeurs))

    assert octets(tmp_path) == avant
    assert config.MAX_SOURCE_MO == 20


# --- MODEL --------------------------------------------------------------------------------------


@pytest.mark.parametrize("modele", [ID_HAIKU, ID_ANCIEN, ID_INCONNU, "", "  ", 42], ids=repr)
def test_model_n_accepte_qu_un_modele_actif_et_permis(graphe, tmp_path, modele):
    # Bug attrapé : `MODEL` accepte un modèle désactivé dans la rubrique Modèles, un modèle
    # `ancien` ou un `id` inventé (le message suivant part vers un modèle refusé ou inexistant) ;
    # le contrôle se fait contre la liste figée à l'import.
    entrees = [
        LIVRES[ID_HAIKU] | {"actif": False},
        {"id": ID_ANCIEN, "nom": "Ancien", "statut": "ancien", "cache": "aucun"},
    ]
    (tmp_path / "modeles.json").write_text(json.dumps(entrees), encoding="utf-8")
    permis = modeles.permis()
    assert ID_HAIKU not in permis and ID_ANCIEN not in permis, permis
    assert ID_SONNET in permis and ID_DS_CHAT in permis, permis
    avant = controle(graphe, tmp_path)

    texte = echec(definir(graphe, {"MODEL": modele}))

    assert nomme(texte, "MODEL"), texte
    assert config.MODEL == ID_SONNET
    assert octets(tmp_path) == avant
    reussite(definir(graphe, {"MODEL": ID_DS_CHAT}))
    assert config.MODEL == ID_DS_CHAT


def test_model_hors_de_constat_modeles_permis_est_refuse(env, graphe, tmp_path):
    # Bug attrapé : la liste imposée par `CONSTAT_MODELES_PERMIS` ignorée au profit du manifeste.
    env.setenv("CONSTAT_MODELES_PERMIS", f"{ID_SONNET},{ID_HAIKU}")
    recharge(env)
    assert sorted(modeles.permis()) == sorted([ID_SONNET, ID_HAIKU])
    avant = controle(graphe, tmp_path)

    echec(definir(graphe, {"MODEL": ID_DS_CHAT}))

    assert config.MODEL == ID_SONNET
    assert octets(tmp_path) == avant
    reussite(definir(graphe, {"MODEL": ID_HAIKU}))
    assert config.MODEL == ID_HAIKU


class FauxModeleOutils(BaseChatModel):
    """Répond « Réponse de <nom>. » à chaque appel et compte ses appels."""

    nom: str = "faux"
    appels: int = 0
    recus: list[list[BaseMessage]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "faux-modele-reglages"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FauxModeleOutils":
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.appels += 1
        self.recus.append(list(messages))
        message = AIMessage(content=f"Réponse de {self.nom}.")
        return ChatResult(generations=[ChatGeneration(message=message)])


class Fabrique:
    """Remplace `init_chat_model` : un faux par `id` demandé, créé une fois."""

    def __init__(self) -> None:
        self.modeles: dict[str, FauxModeleOutils] = {}

    def __call__(self, nom: str, **kwargs: Any) -> FauxModeleOutils:
        return self.modeles.setdefault(nom, FauxModeleOutils(nom=nom))


def test_apres_le_changement_de_model_le_modele_par_defaut_est_recree_avec_le_nouvel_id(
    env, graphe, projet
):
    # Bug attrapé : `config.MODEL` change mais le modèle par défaut déjà créé (gardé par
    # `ModeleDiffere`) reste celui d'avant : le message suivant part avec l'ancien modèle
    # jusqu'au redémarrage du serveur.
    fabrique = Fabrique()
    for module in (agents, assistant, graph, modeles):
        env.setattr(module, "init_chat_model", fabrique)
    agent = build_agent(graph.creer_modele, InMemorySaver(), racine=projet.racine)
    fil: RunnableConfig = {"configurable": {"thread_id": "fil-reglages"}}

    premier = agent.invoke(question(projet.id), fil)
    assert str(premier["messages"][-1].content) == f"Réponse de {ID_SONNET}."

    reussite(definir(graphe, {"MODEL": ID_DS_CHAT}))
    second = agent.invoke(question(projet.id), fil)

    assert str(second["messages"][-1].content) == f"Réponse de {ID_DS_CHAT}."
    assert fabrique.modeles[ID_DS_CHAT].appels == 1
    assert fabrique.modeles[ID_SONNET].appels == 1


# --- Rétablir -----------------------------------------------------------------------------------


def test_retablir_retire_la_cle_du_fichier_et_rend_la_valeur_par_defaut(env, graphe, tmp_path):
    # Bug attrapé : rétablir écrit le défaut dans le fichier (la source reste `utilisateur`, et un
    # défaut changé plus tard dans `config.py` ne s'appliquerait pas) ; `config` garde l'ancienne
    # valeur jusqu'au redémarrage ; tout le fichier effacé ; la clé revient au démarrage suivant.
    reussite(definir(graphe, {"MAX_APPELS_MODELE_PAR_TOUR": 3, "MAX_LOGO_KO": 64}))
    reussite(definir(graphe, {"MODEL": ID_DS_CHAT}))

    reussite(retablir(graphe, "MAX_APPELS_MODELE_PAR_TOUR"))
    reussite(retablir(graphe, "MODEL"))

    assert lu(tmp_path) == {"MAX_LOGO_KO": 64}
    assert config.MAX_APPELS_MODELE_PAR_TOUR == 30
    assert config.MODEL == ID_SONNET
    reglages = rendus()
    appels = reglages["MAX_APPELS_MODELE_PAR_TOUR"]
    assert (appels["valeur"], appels["source"]) == (30, "defaut")
    logo = reglages["MAX_LOGO_KO"]
    assert (logo["valeur"], logo["source"]) == (64, "utilisateur")

    recharge(env)
    assert (config.MAX_APPELS_MODELE_PAR_TOUR, config.MAX_LOGO_KO) == (30, 64)
    assert config.MODEL == ID_SONNET


# --- Démarrage ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "contenu",
    [b"{pas du json", b"[1, 2]", b'"MAX_SOURCE_MO"', b"\xff\xfe\x00\x01", b""],
    ids=["json-casse", "liste", "texte", "octets", "vide"],
)
def test_au_demarrage_un_fichier_illisible_est_ignore_en_entier_et_signale(env, tmp_path, contenu):
    # Bug attrapé : un `reglages.json` abîmé empêche le serveur de démarrer (exception à l'import
    # de `config`) ; il est ignoré sans que la rubrique Général le dise ; le message cite le
    # chemin du fichier sur le poste.
    ecrire(tmp_path, contenu)

    recharge(env)

    reponse = module_reglages.lire_reglages()
    assert reponse["ignores"], reponse["ignores"]
    for r in reponse["reglages"]:
        assert (r["valeur"], r["source"]) == (DEFAUTS[r["nom"]], "defaut"), r
    assert config.MAX_APPELS_MODELE_PAR_TOUR == 30
    texte = json.dumps(reponse, ensure_ascii=False)
    assert str(tmp_path) not in texte
    assert str(Path.home()) not in texte


def test_au_demarrage_une_valeur_hors_bornes_ou_hors_liste_est_ignoree_seule_et_listee(
    env, tmp_path
):
    # Bug attrapé : une seule valeur fausse fait ignorer tout le fichier (les bonnes valeurs
    # perdues) ; une valeur hors bornes, du mauvais type ou un modèle inconnu appliqués au
    # démarrage ; une clé hors liste blanche posée sur `config` ; `ignores` muet ou qui cite des
    # réglages appliqués.
    ecrire(
        tmp_path,
        {
            "MAX_SOURCE_MO": 9999,
            "MAX_LOGO_KO": 64,
            "MAX_COLONNES": 7,
            "SEUIL_HORS_SUJET": "haut",
            "MAX_APPELS_MODELE_PAR_TOUR": True,
            "MODEL": ID_INCONNU,
            "DELAI_REQUETE_S": 30,
        },
    )

    recharge(env)

    reponse = module_reglages.lire_reglages()
    reglages = {r["nom"]: r for r in reponse["reglages"]}
    assert (config.MAX_LOGO_KO, config.DELAI_REQUETE_S) == (64, 30)
    assert reglages["MAX_LOGO_KO"]["source"] == "utilisateur"
    assert reglages["DELAI_REQUETE_S"]["source"] == "utilisateur"
    assert config.MAX_SOURCE_MO == 20
    assert reglages["MAX_SOURCE_MO"]["source"] == "defaut"
    assert config.MAX_COLONNES == 200
    assert config.SEUIL_HORS_SUJET == 0.15
    assert config.MAX_APPELS_MODELE_PAR_TOUR == 30
    assert config.MODEL == ID_SONNET
    assert noms_ignores(reponse) == {
        "MAX_SOURCE_MO",
        "MAX_COLONNES",
        "SEUIL_HORS_SUJET",
        "MAX_APPELS_MODELE_PAR_TOUR",
        "MODEL",
    }


# --- Écriture atomique --------------------------------------------------------------------------


def test_une_panne_pendant_l_ecriture_laisse_l_ancien_fichier_lisible(env, graphe, tmp_path):
    # Bug attrapé : le fichier écrit sur place (une panne au milieu le laisse tronqué : tous les
    # réglages ignorés au démarrage suivant) ; la valeur posée sur `config` alors que l'écriture
    # a échoué (l'app dit une chose, le fichier une autre) ; la panne remonte en exception.
    reussite(definir(graphe, {"MAX_LOGO_KO": 64}))
    avant = octets(tmp_path)

    def panne(*args: Any, **kwargs: Any) -> None:
        raise OSError(28, "No space left on device")

    with pytest.MonkeyPatch.context() as p:
        p.setattr(os, "replace", panne)
        p.setattr(os, "rename", panne)
        sortie = definir(graphe, {"MAX_LOGO_KO": 128, "MAX_APPELS_MODELE_PAR_TOUR": 3})

    assert sortie["ok"] is False, sortie
    assert octets(tmp_path) == avant
    assert lu(tmp_path) == {"MAX_LOGO_KO": 64}
    assert (config.MAX_LOGO_KO, config.MAX_APPELS_MODELE_PAR_TOUR) == (64, 30)
    recharge(env)
    assert (config.MAX_LOGO_KO, config.MAX_APPELS_MODELE_PAR_TOUR) == (64, 30)
