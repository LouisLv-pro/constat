"""Réglages : `constat.config` (défauts de la spec, surcharge par `CONSTAT_<NOM>`, refus au
chargement) et la rubrique Général, Clés et À propos (spec 13) : `constat.reglages` et l'action
`reglages` du graphe `projet`.

`config` lit l'environnement à l'import. Les tests de `config` chargent une copie neuve du
module (`config_neuve`), l'environnement purgé de tout `CONSTAT_*` : le module partagé n'est pas
touché. `reglages` lit le module partagé : ses tests le rechargent (fixture `env`), puis le
rechargent encore l'environnement rétabli. Les clés sont des valeurs factices.
"""

import importlib
import importlib.metadata
import importlib.util
import json
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from constat import config, connexions
from constat import reglages as module_reglages
from constat.graphe_projet import build_graphe_projet

MANIFESTE_LIVRE = Path(config.__file__).parent / "modeles.json"
SECTIONS_ABLATION = [
    "glossaire",
    "metriques",
    "relations",
    "valeurs",
    "exemples",
    "evenements",
    "contrat",
]
# Valeurs par défaut que les specs imposent (specs 01, 05, 08, 19, 23, 24, 26, 28, 30, 32, 34,
# 35, 36, 40, 42, 44, 50, R16).
DEFAUTS_SPEC: dict[str, Any] = {
    "MAX_SOURCE_MO": 20,
    "MAX_COLONNES": 200,
    "MAX_SOURCES_PAR_PROJET": 20,
    "MAX_GLOSSAIRE_CARACTERES": 8000,
    "SEUIL_INCLUSION_RELATION": 0.9,
    "SEUIL_HORS_SUJET": 0.15,
    "MIN_CARACTERES_GARDE": 12,
    "SEUIL_CONFIANCE_POLARITE": 0.6,
    "DECISIONS_ACTIVES": True,
    "MAX_MARQUE_KO": 512,
    "MAX_LOGO_KO": 1024,
    "DELAI_LIEN_S": 10,
    "MAX_LIEN_KO": 2000,
    "MAX_LIENS": 5,
    "LIENS_ACTIFS": True,
    "MAX_RANG_EXEMPTE": 24,
    "MAX_SOURCES_CARACTERES": 12_000,
    "MAX_QUEUE_CARACTERES": 6000,
    "POINT_DE_CACHE": "auto",
    "MAX_MOTS_DEMANDE": 60,
    "MAX_VALEURS_INDEXEES": 1000,
    "MAX_VALEURS_FERMEES": 12,
    "MAX_VALEURS_RECONNUES": 8,
    "MAX_RECONNUS_CARACTERES": 1500,
    "MAX_METRIQUES": 50,
    "MAX_METRIQUES_CARACTERES": 2000,
    "SEUIL_PETIT_EFFECTIF": 5,
    "MAX_AVERTISSEMENTS_APERCU": 5,
    "SEUIL_MANQUANTS_ALERTE": 0.1,
    "MAX_REQUETES_CERTIFIEES": 100,
    "MAX_RELANCES_AU_DEPOT": 20,
    "MAX_EXEMPLES": 3,
    "MAX_EXEMPLES_CARACTERES": 2400,
    "CONTEXTE_SANS": [],
    "MAX_JOURNAL_MO": 5,
    "MAX_PASSAGE_CARACTERES": 1200,
    "MAX_PASSAGES_PAR_DOCUMENT": 400,
    "MAX_COLONNES_DETAILLEES": 12,
    "CONTROLE_CONVERSATION": True,
    "MAX_SUGGESTIONS": 5,
    "MAX_CONNEXIONS": 10,
    "MAX_FILTRES_MESURE": 5,
    "MAX_VALEURS_FILTRE_MESURE": 50,
    # Spec 42 : les six batteries Jev en ombre (spec 92 : `a_enregistrer` remplace `memoire`).
    **{
        f"JEV_{d}": "ombre"
        for d in ("NATURE", "A_ENREGISTRER", "SKILL", "SENSIBLE", "ROLE", "ADDITIVITE")
    },
    "SEUIL_JEV_A_ENREGISTRER": 0.3,
}


def config_neuve(monkeypatch: pytest.MonkeyPatch, **env: str) -> Any:
    """Une copie neuve de `constat.config`, chargée sans aucun `CONSTAT_*` hors `env`."""
    for nom in [n for n in os.environ if n.startswith("CONSTAT_")]:
        monkeypatch.delenv(nom)
    for nom, valeur in env.items():
        monkeypatch.setenv(f"CONSTAT_{nom}", valeur)
    # Spec 62 : sans `CONSTAT_DATA_DIR`, la copie lirait `~/.constat/reglages.json`, donc les
    # réglages que l'utilisateur a enregistrés dans l'app. Le dossier personnel est neutralisé.
    monkeypatch.setenv("HOME", tempfile.mkdtemp(prefix="constat-test-home-"))
    # Un nom du paquet `constat` : sous xdist, la couverture ne mesure la copie qu'à ce prix.
    spec = importlib.util.spec_from_file_location("constat.config_neuve", config.__file__)
    assert spec is not None and spec.loader is not None
    copie = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copie)
    return copie


def lire_manifeste_livre() -> list[dict[str, Any]]:
    return json.loads(MANIFESTE_LIVRE.read_text(encoding="utf-8"))


# --- config : défauts, surcharge, refus ---------------------------------------------------------


def test_les_reglages_ont_les_valeurs_par_defaut_de_la_spec(monkeypatch):
    # Bug attrapé : un réglage absent de `config.py` (non surchargeable) ou à une autre valeur que
    # la spec ; `MAX_CONTEXTE_CARACTERES` resté dans `config` ; un modèle de décision flottant.
    defauts = vars(config_neuve(monkeypatch))

    for nom, valeur in DEFAUTS_SPEC.items():
        assert defauts.get(nom) == valeur, nom
    assert Path(defauts["DATA_DIR"]) == Path.home() / ".constat"
    assert "MAX_CONTEXTE_CARACTERES" not in defauts
    assert defauts["MODELE_DECISION"].strip()
    assert "latest" not in defauts["MODELE_DECISION"]


def test_chaque_reglage_se_surcharge_par_sa_variable_et_laisse_les_autres(monkeypatch, tmp_path):
    # Bug attrapé : une variable `CONSTAT_<NOM>` ignorée, un entier lu comme texte, la chaîne
    # « 0 » lue comme vrai, une liste non découpée aux virgules.
    copie = config_neuve(
        monkeypatch,
        MAX_SOURCE_MO="5",
        MAX_COLONNES="12",
        MAX_SOURCES_PAR_PROJET="3",
        MAX_GLOSSAIRE_CARACTERES="100",
        MAX_COLONNES_DETAILLEES="7",
        MAX_CONNEXIONS="3",
        DATA_DIR=str(tmp_path / "ailleurs"),
        DECISIONS_ACTIVES="0",
        CONTROLE_CONVERSATION="0",
        CONTEXTE_SANS="glossaire, metriques",
        MODELES_PERMIS="fournisseur:a, fournisseur:b",
    )

    entiers = {
        "MAX_SOURCE_MO": 5,
        "MAX_COLONNES": 12,
        "MAX_SOURCES_PAR_PROJET": 3,
        "MAX_GLOSSAIRE_CARACTERES": 100,
        "MAX_COLONNES_DETAILLEES": 7,
        "MAX_CONNEXIONS": 3,
    }
    for nom, valeur in entiers.items():
        assert getattr(copie, nom) == valeur and isinstance(getattr(copie, nom), int), nom
    assert Path(copie.DATA_DIR) == tmp_path / "ailleurs"
    assert copie.DECISIONS_ACTIVES is False
    assert copie.CONTROLE_CONVERSATION is False
    assert list(copie.CONTEXTE_SANS) == ["glossaire", "metriques"]
    assert copie.MODELES_PERMIS == ["fournisseur:a", "fournisseur:b"]

    autre = config_neuve(
        monkeypatch,
        DATA_DIR=str(tmp_path),
        CONTROLE_CONVERSATION="1",
        CONTEXTE_SANS=",".join(SECTIONS_ABLATION),
    )
    assert autre.CONTROLE_CONVERSATION is True
    assert list(autre.CONTEXTE_SANS) == SECTIONS_ABLATION
    assert (autre.MAX_COLONNES, autre.MAX_GLOSSAIRE_CARACTERES) == (200, 8000)


@pytest.mark.parametrize("valeur", ["Glossaire", "glossaire,inconnu"])
def test_un_nom_de_section_inconnu_est_refuse_au_chargement(monkeypatch, valeur):
    # Bug attrapé : une faute de frappe (ou de casse) est ignorée, l'ablation n'a pas lieu et la
    # mesure d'eval est fausse sans que personne le voie.
    with pytest.raises(ValueError, match="CONTEXTE_SANS"):
        config_neuve(monkeypatch, CONTEXTE_SANS=valeur)


def test_les_reglages_de_la_spec_ont_leurs_valeurs_par_defaut_et_se_surchargent(monkeypatch):
    # Bug attrapé : `MAX_REQUETES_DE_CONTROLE` ou `CONTROLES_STATISTIQUES` absents de `config.py`,
    # à une autre valeur par défaut, ou insensibles à `CONSTAT_<NOM>`.
    defaut = config_neuve(monkeypatch)
    assert vars(defaut).get("MAX_REQUETES_DE_CONTROLE") == 6
    assert vars(defaut).get("CONTROLES_STATISTIQUES") is True

    coupe = config_neuve(monkeypatch, MAX_REQUETES_DE_CONTROLE="3", CONTROLES_STATISTIQUES="0")
    assert vars(coupe).get("MAX_REQUETES_DE_CONTROLE") == 3
    assert vars(coupe).get("CONTROLES_STATISTIQUES") is False


def test_constat_jev_surcharge_le_mode_et_refuse_une_valeur_inconnue(monkeypatch):
    # Bug attrapé : `CONSTAT_JEV_<DECISION>` ignoré, ou une faute de frappe silencieusement prise
    # pour `ombre` ou `actif`.
    copie = config_neuve(monkeypatch, JEV_NATURE="actif", JEV_SENSIBLE="coupe", JEV_ROLE="ombre")
    assert vars(copie).get("JEV_NATURE") == "actif"
    assert vars(copie).get("JEV_SENSIBLE") == "coupe"
    assert vars(copie).get("JEV_ROLE") == "ombre"

    with pytest.raises(ValueError, match="JEV_NATURE"):
        config_neuve(monkeypatch, JEV_NATURE="toujours")


def test_les_modeles_permis_sont_les_courants_du_manifeste_livre_qui_decrit_le_modele(
    monkeypatch, tmp_path
):
    # Bug attrapé : la liste reste figée dans `config.py` ou inclut les modèles `ancien` ;
    # `config.MODEL` n'est pas décrit dans le manifeste (ni prix, ni capacités, ni cache) ; les
    # modèles d'une connexion locale (spec 34) ne sont pas permis.
    copie = config_neuve(monkeypatch, DATA_DIR=str(tmp_path))
    livre = lire_manifeste_livre()
    courants = sorted(e["id"] for e in livre if e["statut"] == "courant")
    assert sorted(copie.MODELES_PERMIS) == courants
    assert copie.MODEL in {e["id"] for e in livre}

    locale: dict[str, Any] = {"nom": "local", "adresse": "http://localhost:11434/v1"}
    locale |= {"variable_cle": "CLE_QZX", "modeles": [{"id": "qwen2.5", "outils": True}]}
    (tmp_path / "connexions.json").write_text(json.dumps([locale]), encoding="utf-8")
    avec_connexion = config_neuve(monkeypatch, DATA_DIR=str(tmp_path))
    assert sorted(avec_connexion.MODELES_PERMIS) == sorted([*courants, "local:qwen2.5"])


def test_max_connexions_borne_le_fichier_des_connexions(monkeypatch):
    # Bug attrapé : la limite de connexions n'est pas appliquée.
    monkeypatch.setattr(config, "MAX_CONNEXIONS", 10, raising=False)
    modele = {"id": "qwen2.5", "nom": "Qwen 2.5", "outils": True, "fenetre": 32768}
    dix = [
        {"nom": f"srv-{i:02d}", "adresse": "http://localhost:11434/v1", "modeles": [modele]}
        for i in range(11)
    ]
    assert len(connexions.valider(dix[:10])) == 10

    with pytest.raises(ValueError):
        connexions.valider(dix)


# --- reglages (spec 13) -------------------------------------------------------------------------

# (nom, défaut) de la liste blanche : modèle, modèle de décision, budget de tokens, plafonds
# d'appels, délai d'une requête, tailles maximales, seuils de Jev.
DEFAUTS = {
    "MODEL": "openrouter:anthropic/claude-sonnet-5.5",
    "NIVEAU_RAISONNEMENT": "",  # Spec 81 : seize réglages, deux de plus
    "BUDGET_COUT_PAR_FIL": 5.0,
    "MODELE_DECISION": "jev-1.13.0",
    "BUDGET_TOKENS_PAR_FIL": 3_000_000,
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
# Spec 59 : cinq clés (Anthropic ajoutée), dans l'ordre de la rubrique.
CLES = {
    "OPENROUTER_API_KEY": "modèle",
    "ANTHROPIC_API_KEY": "modèle",
    "DEEPSEEK_API_KEY": "modèle",
    "TYPESAFE_API_KEY": "décisions typées",
    "LANGSMITH_API_KEY": "traces",
}
# Valeurs factices distinctives : aucun de leurs fragments ne ressemble à un numéro de version.
SECRETS = {
    "OPENROUTER_API_KEY": "sk-or-test-QzxSecretRouteur",
    "ANTHROPIC_API_KEY": "sk-an-test-BfgSecretDirect",
    "DEEPSEEK_API_KEY": "sk-ds-test-WvkSecretProfond",
    "TYPESAFE_API_KEY": "ts-test-JmpSecretTypee",
    "LANGSMITH_API_KEY": "ls-test-HqrSecretTraces",
}
VARIABLES = [*(f"CONSTAT_{nom}" for nom in DEFAUTS), *CLES]


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[pytest.MonkeyPatch]:
    """Environnement purgé des réglages et des clés, dossier des données vide (jamais le
    `~/.constat` du poste) ; `config` rechargé en fin de test."""
    with monkeypatch.context() as m:
        for nom in VARIABLES:
            m.delenv(nom, raising=False)
        m.setenv("CONSTAT_DATA_DIR", str(tmp_path))
        importlib.reload(config)
        try:
            yield m
        finally:
            m.undo()
            importlib.reload(config)


def recharge() -> ModuleType:
    return importlib.reload(config)


def par_nom(reponse: dict[str, Any], cle: str) -> dict[str, dict[str, Any]]:
    return {entree["nom"]: entree for entree in reponse[cle]}


def fragments(secret: str, taille: int = 8) -> set[str]:
    """Tous les morceaux de `taille` caractères : une valeur coupée reste une fuite."""
    return {secret[i : i + taille] for i in range(len(secret) - taille + 1)}


def test_sans_variable_la_rubrique_rend_la_liste_blanche_les_cles_et_les_versions(env):
    # Bug attrapé : un réglage hors liste blanche ou manquant, un champ de la spec absent, un
    # défaut qui diverge de `config.py`, une clé manquante ou une version figée.
    reponse = module_reglages.lire_reglages()

    noms = [r["nom"] for r in reponse["reglages"]]
    assert sorted(noms) == sorted(DEFAUTS)
    for reglage in reponse["reglages"]:
        nom = reglage["nom"]
        # Spec 62 : `source`, `type`, `min`, `max` et `choix` s'ajoutent.
        assert set(reglage) == {
            "nom",
            "libelle",
            "valeur",
            "defaut",
            "surcharge",
            "variable",
            "source",
            "type",
            "min",
            "max",
            "choix",
        }
        assert isinstance(reglage["libelle"], str) and reglage["libelle"].strip()
        assert reglage["libelle"] != nom
        assert reglage["defaut"] == reglage["valeur"] == DEFAUTS[nom] == getattr(config, nom)
        assert reglage["surcharge"] is False, nom

    # Spec 72 : les cinq clés en tête, puis le reste de la liste blanche calculée (préréglages).
    assert [c["nom"] for c in reponse["cles"]][: len(CLES)] == list(CLES)
    for cle in reponse["cles"]:
        # Spec 59 : la source et les quatre derniers caractères s'ajoutent à la présence.
        assert set(cle) == {"nom", "role", "presente", "source", "fin"}
        assert (cle["presente"], cle["source"], cle["fin"]) == (False, None, None)
        assert cle["role"] == CLES.get(cle["nom"], "modèle")

    versions = reponse["versions"]
    assert versions["constat"] == importlib.metadata.version("constat-agent")
    assert versions["langgraph"] == importlib.metadata.version("langgraph")
    assert versions["duckdb"] == importlib.metadata.version("duckdb")
    assert set(versions) == {"constat", "langgraph", "duckdb"}  # spec 55 : plus de kit-charts


def test_une_surcharge_est_rendue_avec_sa_variable_sans_chemin_ni_variable_etrangere(env, tmp_path):
    # Bug attrapé : la surcharge perd son défaut ou sa variable, la virgule française n'est pas
    # lue, un réglage hors liste blanche sort, le dossier des données ou une autre variable
    # d'environnement fuit dans la réponse.
    env.setenv("CONSTAT_MAX_SOURCE_MO", "5")
    env.setenv("CONSTAT_MODEL", "deepseek:deepseek-chat")
    env.setenv("CONSTAT_SEUIL_HORS_SUJET", "0,3")
    env.setenv("CONSTAT_MAX_COLONNES", "7")
    env.setenv("CONSTAT_DATA_DIR", str(tmp_path / "donnees-privees-qzx"))
    env.setenv("CONSTAT_VARIABLE_ETRANGERE_QZX", "valeur-etrangere-qzx")
    recharge()

    reponse = module_reglages.lire_reglages()
    rendus = par_nom(reponse, "reglages")

    source = rendus["MAX_SOURCE_MO"]
    assert source["valeur"] == 5 and isinstance(source["valeur"], int)
    assert (source["defaut"], source["surcharge"]) == (20, True)
    assert source["variable"] == "CONSTAT_MAX_SOURCE_MO"
    assert rendus["MODEL"]["valeur"] == "deepseek:deepseek-chat"
    assert rendus["MODEL"]["defaut"] == DEFAUTS["MODEL"]
    assert (rendus["MODEL"]["surcharge"], rendus["MODEL"]["variable"]) == (True, "CONSTAT_MODEL")
    assert rendus["SEUIL_HORS_SUJET"]["valeur"] == pytest.approx(0.3)
    assert rendus["SEUIL_HORS_SUJET"]["surcharge"] is True
    assert rendus["SEUIL_HORS_SUJET"]["variable"] == "CONSTAT_SEUIL_HORS_SUJET"
    assert (rendus["MAX_LOGO_KO"]["surcharge"], rendus["MAX_LOGO_KO"]["valeur"]) == (False, 1024)
    assert "MAX_COLONNES" not in rendus
    texte = json.dumps(reponse, ensure_ascii=False)
    for absent in ("CONSTAT_MAX_COLONNES", "donnees-privees-qzx", str(tmp_path), "DATA_DIR"):
        assert absent not in texte, absent
    assert str(Path.home()) not in texte
    assert "VARIABLE_ETRANGERE_QZX" not in texte
    assert "valeur-etrangere-qzx" not in texte


@pytest.mark.parametrize("brut", ["", "   "])
def test_une_variable_vide_n_est_ni_une_surcharge_ni_une_cle_presente(env, brut):
    env.setenv("CONSTAT_MAX_SOURCE_MO", brut)
    env.setenv("TYPESAFE_API_KEY", brut)
    recharge()

    reponse = module_reglages.lire_reglages()

    reglage = par_nom(reponse, "reglages")["MAX_SOURCE_MO"]
    assert (reglage["valeur"], reglage["surcharge"]) == (20, False)
    assert par_nom(reponse, "cles")["TYPESAFE_API_KEY"]["presente"] is False


def test_une_cle_posee_est_presente_et_une_cle_absente_ne_l_est_pas(env):
    env.setenv("OPENROUTER_API_KEY", SECRETS["OPENROUTER_API_KEY"])
    env.setenv("LANGSMITH_API_KEY", SECRETS["LANGSMITH_API_KEY"])

    cles = par_nom(module_reglages.lire_reglages(), "cles")

    assert cles["OPENROUTER_API_KEY"]["presente"] is True
    assert cles["LANGSMITH_API_KEY"]["presente"] is True
    assert cles["DEEPSEEK_API_KEY"]["presente"] is False
    assert cles["TYPESAFE_API_KEY"]["presente"] is False


def test_l_action_reglages_marche_sans_projet_lit_config_et_ne_fuit_ni_cle_ni_chemin(env, tmp_path):
    # Bug attrapé : l'action exige un projet, ne relit pas `config`, ou renvoie la valeur d'une
    # clé (même coupée) ou un chemin du disque.
    for nom, secret in SECRETS.items():
        env.setenv(nom, secret)
    env.setenv("CONSTAT_MAX_SOURCE_MO", "5")
    recharge()
    # Racine jamais créée : l'action ne dépend d'aucun projet sur disque.
    graphe = build_graphe_projet(tmp_path / "donnees-absentes-qzx")

    sortie = graphe.invoke({"action": "reglages"})

    assert sortie["ok"] is True and sortie["erreur"] is None, sortie
    resultat = sortie["resultat"]
    assert {r["nom"] for r in resultat["reglages"]} == set(DEFAUTS)
    # Spec 72 : les cinq clés en tête, puis le reste de la liste blanche calculée.
    assert [c["nom"] for c in resultat["cles"]][: len(CLES)] == list(CLES)
    assert "versions" in resultat
    reglage = par_nom(resultat, "reglages")["MAX_SOURCE_MO"]
    assert (reglage["valeur"], reglage["surcharge"]) == (5, True)
    for texte in (
        json.dumps(sortie, ensure_ascii=False),
        json.dumps(module_reglages.lire_reglages(), ensure_ascii=False),
    ):
        for secret in SECRETS.values():
            for morceau in fragments(secret):
                assert morceau not in texte, morceau
    texte = json.dumps(sortie, ensure_ascii=False)
    assert "donnees-absentes-qzx" not in texte
    assert str(tmp_path) not in texte
    assert str(Path.home()) not in texte
