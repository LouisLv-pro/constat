"""Spec 31 : sens du texte (direction, superlatif, pic, cause, et Jev en appoint), phase rouge.

Les tests passent par l'interface publique :
- `constat.sens` : `serie`, `classement`, `controler`, `phrases_a_classer` ;
- `constat.supports` : `composer` (avec `classifieur`), `modifier_textes` (`recomposer`),
  champ `sens` et `confiance` de la fiche ;
- `constat.automatisations` : `rejouer` (`textes_a_revoir` avec `raison: "sens"`) ;
- `constat.tools.creer_outils(racine, classifieur=None)` et `constat.graph.build_agent` ;
- `constat.config` : `CONTROLE_SENS`, `SENS_PAR_JEV`, `SEUIL_CONFIANCE_SENS`.

Le module `constat.sens`, les réglages nouveaux et les paramètres ajoutés (`classifieur`) sont
lus à l'appel par `importlib` ou `vars(config)` : leur absence fait échouer chaque test concerné,
jamais la collecte ni basedpyright. Aucun appel réseau ni clé : Jev est remplacé par un faux
classifieur local (`FauxClassifieurSens`) qui renvoie de vrais `ClassifierResponse`.
"""

import copy
import csv
import importlib
import io
import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_typesafe import ChoiceAnswer, ClassifierResponse, NoulAnswer

from constat import automatisations, config, contrats, evenements, projets, requetes, supports
from constat.graph import build_agent
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)

TITRE = "sections[0].diapositives[0].titre"
SOUS_TITRE = "sections[0].diapositives[0].sous_titre"
COMMENTAIRE = "sections[0].diapositives[0].commentaire"
MESURE = "sections[0].diapositives[0].mesure"
TITRE_SECTION = "sections[0].titre"
CONCLUSION = "conclusion[0]"

REGLAGES_SENS = ("CONTROLE_SENS", "SENS_PAR_JEV", "SEUIL_CONFIANCE_SENS")


# --- Outils communs et faux classifieur ---------------------------------------------------------


def sens() -> ModuleType:
    return importlib.import_module("constat.sens")


def composer_avec_classifieur(
    racine: Path,
    projet: str,
    demande: dict[str, Any],
    *,
    classifieur: Any = None,
) -> Any:
    return importlib.import_module("constat.supports").composer(
        racine, projet, demande, classifieur=classifieur
    )


def _champ(question: Any, nom: str) -> Any:
    if isinstance(question, dict):
        return question.get(nom)
    return getattr(question, nom, None)


def texte_de(valeur: Any) -> str:
    """Sérialise une requête au classifieur (état, questions pydantic) en texte."""

    def defaut(objet: Any) -> Any:
        if hasattr(objet, "model_dump"):
            return objet.model_dump()
        return str(objet)

    return json.dumps(valeur, default=defaut, ensure_ascii=False)


class FauxClassifieurSens(Runnable[dict, ClassifierResponse]):
    """Faux `TypeSafeClassifier` pour les questions `Choice` du sens (hausse, baisse, stable,
    aucun) et `Noul` de la garde de périmètre. Aucun appel réseau."""

    def __init__(
        self,
        choix: str = "hausse",
        confiance: float = 0.9,
        noul: float = 0.9,
        erreur: Exception | None = None,
        illisible: bool = False,
    ) -> None:
        self.choix = choix
        self.confiance = confiance
        self.noul = noul
        self.erreur = erreur
        self.illisible = illisible
        self.requetes: list[dict[str, Any]] = []

    @property
    def appels(self) -> int:
        return len(self.requetes)

    def questions(self, type_: str | None = None) -> list[tuple[str, Any]]:
        return [
            (id_, q)
            for requete in self.requetes
            for id_, q in dict(requete.get("questions") or {}).items()
            if type_ is None or _champ(q, "type") == type_
        ]

    def _cible(self, libelles: list[str]) -> str:
        assert len(libelles) == 4, (
            f"4 choix attendus (hausse, baisse, stable, aucun), reçu {libelles}"
        )
        for libelle in libelles:
            if libelle.lower() == self.choix.lower():
                return libelle
        if self.choix.lower() == "aucun":
            for libelle in libelles:
                if libelle.lower().startswith("aucun"):
                    return libelle
        raise AssertionError(
            f"Le faux classifieur doit répondre {self.choix!r}, absent des choix {libelles}."
        )

    def _reponse_choice(self, question: Any) -> ChoiceAnswer:
        libelles = list(dict(_champ(question, "criteria") or {}))
        cible = self._cible(libelles)
        reste = (1 - 0.85) / max(len(libelles) - 1, 1)
        probabilites = {libelle: (0.85 if libelle == cible else reste) for libelle in libelles}
        return ChoiceAnswer(
            type="choice", choice=cible, probabilities=probabilites, confidence=self.confiance
        )

    def invoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        self.requetes.append(input)
        if self.erreur is not None:
            raise self.erreur
        reponses: dict[str, Any] = {}
        if not self.illisible:
            for id_question, question in dict(input.get("questions") or {}).items():
                if _champ(question, "type") == "noul":
                    reponses[id_question] = NoulAnswer(type="noul", noul=self.noul)
                elif _champ(question, "type") == "choice":
                    reponses[id_question] = self._reponse_choice(question)
        return ClassifierResponse(model="faux-jev", answers=reponses)

    async def ainvoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        return self.invoke(input, config, **kwargs)


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    buf = io.StringIO()
    ecrivain = csv.writer(buf, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return buf.getvalue().encode("utf-8")


class Projet:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, nom: str = "Ventes sens") -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]
        self.support = ""

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> dict:
        return projets.ajouter_source(self.racine, self.id, f"{table}.csv", csv_de(entete, lignes))

    def interroger(self, id_analyse: str, sql: str, description: str = "Analyse") -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def ecrire_meta(self, id_analyse: str, **champs: Any) -> None:
        chemin = self.dossier / "analyses" / f"{id_analyse}.json"
        meta = json.loads(chemin.read_text(encoding="utf-8"))
        meta.update(champs)
        chemin.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def fiche(self, support: str | None = None, version: int = 1) -> dict[str, Any]:
        cible = support or self.support
        chemin = self.dossier / "supports" / cible / f"v{version}" / "fiche.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def versions(self, support: str | None = None) -> list[str]:
        dossier = self.dossier / "supports" / (support or self.support)
        return sorted(p.name for p in dossier.glob("v*")) if dossier.exists() else []


def demande_unique(
    analyse: str,
    titre: str,
    *,
    commentaire: str | None = None,
    sous_titre: str = "CA en k€",
    mesure: str | None = None,
    titre_support: str = "Bilan du trimestre",
    titre_section: str = "Analyse",
    conclusion: Sequence[str] = ("Suivre l'activité",),
) -> dict[str, Any]:
    diapo: dict[str, Any] = {
        "analyse": analyse,
        "titre": titre,
        "sous_titre": sous_titre,
        "polarite": "HIGHER_IS_BETTER",
    }
    if commentaire is not None:
        diapo["commentaire"] = commentaire
    if mesure is not None:
        diapo["mesure"] = mesure
    return {
        "titre": titre_support,
        "sections": [{"titre": titre_section, "diapositives": [diapo]}],
        "conclusion": list(conclusion),
    }


# Jeux de données purs pour `constat.sens`.
SERIE_BAISSE = [
    {"mois": "2026-01", "ca": 420},
    {"mois": "2026-02", "ca": 400},
    {"mois": "2026-03", "ca": 388},
]
SERIE_HAUSSE = [
    {"mois": "2026-01", "ca": 300},
    {"mois": "2026-02", "ca": 350},
    {"mois": "2026-03", "ca": 420},
]
SERIE_MULTI = [
    {"mois": "2026-01", "ville": "Paris", "ca": 100},
    {"mois": "2026-02", "ville": "Paris", "ca": 120},
    {"mois": "2026-03", "ville": "Paris", "ca": 150},
    {"mois": "2026-01", "ville": "Lyon", "ca": 150},
    {"mois": "2026-02", "ville": "Lyon", "ca": 130},
    {"mois": "2026-03", "ville": "Lyon", "ca": 100},
    {"mois": "2026-01", "ville": "Saint-Étienne", "ca": 90},
    {"mois": "2026-02", "ville": "Saint-Étienne", "ca": 80},
    {"mois": "2026-03", "ville": "Saint-Étienne", "ca": 70},
]
CLASSEMENT_VILLES = [
    {"ville": "Paris", "ca": 512},
    {"ville": "Lyon", "ca": 430},
    {"ville": "Lille", "ca": 180},
]
SERIE_PICS = [
    {"mois": "2026-01", "ca": 100},
    {"mois": "2026-02", "ca": 250},
    {"mois": "2026-03", "ca": 200},
    {"mois": "2026-04", "ca": 300},
    {"mois": "2026-05", "ca": 500},
    {"mois": "2026-06", "ca": 400},
]


def evt(debut: str, titre: str, fin: str | None = None, id_: int = 1) -> dict[str, Any]:
    return {
        "id": id_,
        "debut": debut,
        "fin": fin,
        "titre": titre,
        "description": "",
        "mesures": ["ca"],
    }


@pytest.fixture
def recharger(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """Environnement sans `CONSTAT_<réglage>`, puis `config` rechargé en fin de test."""
    with monkeypatch.context() as m:
        for nom in REGLAGES_SENS:
            m.delenv(f"CONSTAT_{nom}", raising=False)
        try:
            yield m
        finally:
            m.undo()
            importlib.reload(config)


@pytest.fixture
def projet_baisse(tmp_path: Path) -> Projet:
    """Projet avec une série en baisse (`ca-baisse`), un classement (`ventes-ville`) et une série
    à pic en mai (`ca-pics`)."""
    p = Projet(tmp_path / "donnees")
    p.deposer(
        "mensuel",
        ("mois", "ca"),
        [("2026-01", 420), ("2026-02", 400), ("2026-03", 388)],
    )
    p.deposer("villes", ("ville", "ca"), [("Paris", 512), ("Lyon", 430), ("Lille", 180)])
    p.deposer(
        "pics",
        ("mois", "ca"),
        [("2026-01", 100), ("2026-02", 250), ("2026-03", 500)],
    )
    p.interroger("ca-baisse", "SELECT mois, ca FROM mensuel ORDER BY mois", "CA mensuel")
    p.interroger("ventes-ville", "SELECT ville, ca FROM villes ORDER BY ca DESC", "CA par ville")
    p.interroger("ca-pics", "SELECT mois, ca FROM pics ORDER BY mois", "CA avec pic en mars")
    return p


# --- Réglages -----------------------------------------------------------------------------------


def test_les_reglages_du_sens_ont_les_valeurs_par_defaut_de_la_spec(recharger):
    # Bug attrapé : `CONTROLE_SENS` mis à `bloquant` par défaut,
    # `SENS_PAR_JEV` activé par défaut (contraire à la décision 0009), ou mauvais seuil Jev.
    recharge = importlib.reload(config)
    valeurs = vars(recharge)

    assert valeurs["CONTROLE_SENS"] == "avertissement"
    assert not valeurs["SENS_PAR_JEV"]
    assert pytest.approx(0.7) == valeurs["SEUIL_CONFIANCE_SENS"]


def test_les_reglages_du_sens_se_surchargent_par_variables_d_environnement(recharger):
    # Bug attrapé : réglages codés en dur sans lecture des variables `CONSTAT_*`.
    recharger.setenv("CONSTAT_CONTROLE_SENS", "bloquant")
    recharger.setenv("CONSTAT_SENS_PAR_JEV", "1")
    recharger.setenv("CONSTAT_SEUIL_CONFIANCE_SENS", "0.85")
    valeurs = vars(importlib.reload(config))

    assert valeurs["CONTROLE_SENS"] == "bloquant"
    assert valeurs["SENS_PAR_JEV"]
    assert pytest.approx(0.85) == valeurs["SEUIL_CONFIANCE_SENS"]

    recharger.setenv("CONSTAT_CONTROLE_SENS", "coupe")
    assert vars(importlib.reload(config))["CONTROLE_SENS"] == "coupe"


# --- Détection de série et de classement --------------------------------------------------------


def test_serie_reconnait_dates_ou_annee_mois_avec_ou_sans_colonne_de_texte():
    # Bug attrapé : `annee` et `mois` comptés comme colonnes numériques (pas détecté comme série),
    # ou série par libellé rejetée.
    par_date = [{"date": "2026-01-15", "ca": 100}, {"date": "2026-02-15", "ca": 90}]
    par_annee_mois = [
        {"annee": 2026, "mois": 1, "ca": 420},
        {"annee": 2026, "mois": 2, "ca": 388},
    ]

    assert isinstance(sens().serie(SERIE_BAISSE), dict)
    assert isinstance(sens().serie(par_date), dict)
    assert isinstance(sens().serie(par_annee_mois), dict)
    assert isinstance(sens().serie(SERIE_MULTI), dict)


@pytest.mark.parametrize(
    "table",
    [
        pytest.param([], id="vide"),
        pytest.param([{"mois": "2026-01", "ca": 420}], id="un-seul-point"),
        pytest.param(CLASSEMENT_VILLES, id="sans-periode"),
        pytest.param(
            [
                {"mois": "2026-01", "ca": 100, "marge": 20},
                {"mois": "2026-02", "ca": 90, "marge": 18},
            ],
            id="deux-numeriques",
        ),
        pytest.param(
            [{"mois": "2026-01", "ville": "Paris"}, {"mois": "2026-02", "ville": "Lyon"}],
            id="sans-numerique",
        ),
        pytest.param(
            [
                {"mois": "2026-01", "ville": "Paris", "produit": "A", "ca": 100},
                {"mois": "2026-02", "ville": "Paris", "produit": "A", "ca": 90},
            ],
            id="deux-colonnes-texte",
        ),
        pytest.param(
            [
                {"mois": "2026-01", "ville": "Paris", "ca": 100},
                {"mois": "2026-02", "ville": "Lyon", "ca": 90},
            ],
            id="un-point-par-libelle",
        ),
    ],
)
def test_serie_renvoie_none_quand_la_table_n_est_pas_une_serie(table):
    # Bug attrapé : table ambiguë ou trop courte traitée comme une série, produisant de faux constats.
    assert sens().serie(table) is None


def test_classement_reconnait_un_tableau_libelle_mesure_sans_periode():
    # Bug attrapé : un classement simple à deux colonnes n'est pas reconnu.
    assert isinstance(sens().classement(CLASSEMENT_VILLES), dict)


@pytest.mark.parametrize(
    "table",
    [
        pytest.param([], id="vide"),
        pytest.param([{"ville": "Paris", "ca": 512}], id="une-ligne"),
        pytest.param(SERIE_BAISSE, id="colonne-periode"),
        pytest.param(SERIE_MULTI, id="periode-et-texte"),
        pytest.param(
            [
                {"ville": "Paris", "region": "IDF", "ca": 512},
                {"ville": "Lyon", "region": "ARA", "ca": 430},
            ],
            id="deux-colonnes-texte",
        ),
        pytest.param(
            [
                {"ville": "Paris", "ca": 512, "marge": 90},
                {"ville": "Lyon", "ca": 430, "marge": 80},
            ],
            id="deux-colonnes-numeriques",
        ),
        pytest.param([{"ca": 512}, {"ca": 430}], id="sans-texte"),
        pytest.param(
            [{"ville": "Paris", "region": "IDF"}, {"ville": "Lyon", "region": "ARA"}],
            id="sans-numerique",
        ),
    ],
)
def test_classement_renvoie_none_quand_la_table_n_est_pas_un_classement(table):
    # Bug attrapé : série datée ou tableau à plusieurs mesures pris à tort pour un classement.
    assert sens().classement(table) is None


# --- Direction ----------------------------------------------------------------------------------


def test_direction_verbe_de_hausse_sur_serie_en_baisse_rend_un_constat_avec_bornes():
    # Bug attrapé : direction inversée non détectée, ou bornes (premier/dernier point) absentes.
    constats = sens().controler("Le CA progresse au second semestre.", SERIE_BAISSE, [])

    assert len(constats) == 1
    assert constats[0]["nature"] == "direction"
    assert "progresse" in constats[0]["constat"].lower()
    assert "420" in constats[0]["constat"]
    assert "388" in constats[0]["constat"]
    assert sens().controler("Le CA recule au second semestre.", SERIE_BAISSE, []) == []


def test_direction_verbe_de_baisse_sur_serie_en_hausse_rend_un_constat():
    # Bug attrapé : seule la hausse fausse est détectée, la baisse fausse passe.
    constats = sens().controler("Le CA recule sur la période.", SERIE_HAUSSE, [])

    assert len(constats) == 1
    assert constats[0]["nature"] == "direction"
    assert "recule" in constats[0]["constat"].lower()
    assert "300" in constats[0]["constat"]
    assert "420" in constats[0]["constat"]
    assert sens().controler("Le CA progresse sur la période.", SERIE_HAUSSE, []) == []


def test_direction_trie_la_serie_par_periode_avant_de_calculer_les_ecarts():
    # Bug attrapé : calcul sur l'ordre des lignes du CSV au lieu de l'ordre chronologique.
    desordre = [
        {"mois": "2026-03", "ca": 300},
        {"mois": "2026-01", "ca": 420},
        {"mois": "2026-02", "ca": 380},
    ]

    constats = sens().controler("Le CA progresse.", desordre, [])

    assert len(constats) == 1
    assert constats[0]["nature"] == "direction"
    assert "420" in constats[0]["constat"]
    assert "300" in constats[0]["constat"]


def test_direction_fonctionne_sur_deux_points_et_sur_annee_mois():
    # Bug attrapé : besoin à tort de 3 points pour calculer l'avant-dernier, ou `annee`/`mois`
    # ignorés par le contrôle.
    table = [
        {"annee": 2026, "mois": 1, "ca": 420},
        {"annee": 2026, "mois": 2, "ca": 388},
    ]

    constats = sens().controler("Le CA progresse.", table, [])

    assert len(constats) == 1
    assert constats[0]["nature"] == "direction"
    assert "420" in constats[0]["constat"]
    assert "388" in constats[0]["constat"]


@pytest.mark.parametrize(
    "table",
    [
        pytest.param(
            [
                {"mois": "2026-01", "ca": 420},
                {"mois": "2026-02", "ca": 350},
                {"mois": "2026-03", "ca": 388},
            ],
            id="rebond-final",
        ),
        pytest.param(
            [
                {"mois": "2026-01", "ca": 300},
                {"mois": "2026-02", "ca": 400},
                {"mois": "2026-03", "ca": 350},
            ],
            id="repli-final",
        ),
    ],
)
def test_direction_un_seul_ecart_oppose_ne_rend_aucun_constat(table):
    # Bug attrapé : un seul des deux écarts suffit à déclencher, créant un faux positif sur un
    # rebond ou un repli de fin de période.
    assert sens().controler("Le CA progresse.", table, []) == []
    assert sens().controler("Le CA recule.", table, []) == []


@pytest.mark.parametrize(
    "table",
    [
        pytest.param(
            [
                {"mois": "2026-01", "ca": 310},
                {"mois": "2026-02", "ca": 290},
                {"mois": "2026-03", "ca": 310},
            ],
            id="ecart-total-nul",
        ),
        pytest.param(
            [
                {"mois": "2026-01", "ca": 420},
                {"mois": "2026-02", "ca": 388},
                {"mois": "2026-03", "ca": 388},
            ],
            id="dernier-ecart-nul",
        ),
        pytest.param(
            [
                {"mois": "2026-01", "ca": 300},
                {"mois": "2026-02", "ca": 300},
                {"mois": "2026-03", "ca": 300},
            ],
            id="serie-plate",
        ),
    ],
)
def test_direction_un_ecart_nul_ne_rend_aucun_constat(table):
    # Bug attrapé : comparaison `<= 0` au lieu de `< 0` : un palier ou un retour au point de départ
    # est traité comme une contradiction.
    assert sens().controler("Le CA progresse.", table, []) == []
    assert sens().controler("Le CA recule.", table, []) == []


@pytest.mark.parametrize(
    ("phrase", "table"),
    [
        pytest.param("Le CA ne progresse pas.", SERIE_BAISSE, id="ne-progresse-pas"),
        pytest.param("Le CA n'augmente plus.", SERIE_BAISSE, id="n-apostrophe"),
        pytest.param("Le CA n'a pas progressé.", SERIE_BAISSE, id="trois-mots-avant"),
        pytest.param("Activité sans progression.", SERIE_BAISSE, id="sans-progression"),
        pytest.param("Le CA ne recule pas.", SERIE_HAUSSE, id="ne-recule-pas"),
        pytest.param("Le CA n'a pas reculé.", SERIE_HAUSSE, id="n-a-pas-recule"),
        pytest.param("Un trimestre sans baisse.", SERIE_HAUSSE, id="sans-baisse"),
        pytest.param("Aucune baisse sur la période.", SERIE_HAUSSE, id="aucune-baisse"),
        pytest.param("Pas de baisse en mars.", SERIE_HAUSSE, id="pas-de-baisse"),
    ],
)
def test_direction_une_negation_dans_les_trois_mots_precedents_se_tait(phrase, table):
    # Bug attrapé : la négation est ignorée (« ne recule pas » lu comme une baisse), ou la fenêtre
    # de 3 mots est trop courte pour « n'a pas progressé ».
    assert sens().controler(phrase, table, []) == []


def test_direction_une_negation_loin_du_verbe_n_annule_pas_le_constat():
    # Bug attrapé : présence d'une négation n'importe où dans la phrase qui coupe tout contrôle.
    constats = sens().controler(
        "Sans surprise, le chiffre d'affaires du trimestre progresse.", SERIE_BAISSE, []
    )

    assert len(constats) == 1
    assert constats[0]["nature"] == "direction"


def test_direction_deux_verbes_opposes_dans_la_meme_phrase_se_taisent_mais_pas_en_deux_phrases():
    # Bug attrapé : deux verbes opposés dans une phrase nuancée déclenchent, ou absence de
    # découpage en phrases (`.` / `;` / `\n\n`).
    assert (
        sens().controler("Le CA recule en février puis progresse en mars.", SERIE_BAISSE, []) == []
    )
    assert (
        sens().controler("Le CA recule en février puis progresse en mars.", SERIE_HAUSSE, []) == []
    )

    deux_phrases = sens().controler("Le CA recule. Le CA progresse.", SERIE_BAISSE, [])
    assert len(deux_phrases) == 1
    assert deux_phrases[0]["nature"] == "direction"


# --- Multi-séries -------------------------------------------------------------------------------


def test_multi_series_controle_la_serie_du_seul_libelle_nomme():
    # Bug attrapé : contrôle sur une mauvaise ville, ou oubli de la forme normalisée (spec 24)
    # pour un libellé accentué/à tiret.
    constat_lyon = sens().controler("Lyon progresse.", SERIE_MULTI, [])
    assert len(constat_lyon) == 1
    assert constat_lyon[0]["nature"] == "direction"
    assert "150" in constat_lyon[0]["constat"]
    assert "100" in constat_lyon[0]["constat"]

    assert sens().controler("Lyon recule.", SERIE_MULTI, []) == []
    assert sens().controler("Paris progresse.", SERIE_MULTI, []) == []

    constat_paris = sens().controler("Paris recule.", SERIE_MULTI, [])
    assert len(constat_paris) == 1
    assert constat_paris[0]["nature"] == "direction"

    constat_norm = sens().controler("saint etienne progresse.", SERIE_MULTI, [])
    assert len(constat_norm) == 1
    assert constat_norm[0]["nature"] == "direction"
    assert "90" in constat_norm[0]["constat"]
    assert "70" in constat_norm[0]["constat"]


def test_multi_series_sans_libelle_ou_avec_deux_libelles_se_tait():
    # Bug attrapé : le code devine un libellé ou additionne les séries quand le sujet est ambigu.
    assert sens().controler("Le CA progresse.", SERIE_MULTI, []) == []
    assert sens().controler("Lyon progresse et Paris progresse.", SERIE_MULTI, []) == []

    # En deux phrases distinctes séparées par `;`, chaque phrase nomme exactement une ville.
    constats = sens().controler("Lyon progresse ; Paris recule.", SERIE_MULTI, [])
    assert len(constats) == 2
    assert all(c["nature"] == "direction" for c in constats)


# --- Formes conjuguées et accordées, et hors-liste ----------------------------------------------


@pytest.mark.parametrize(
    "phrase",
    [
        "Les ventes progressent.",
        "Le CA a progressé.",
        "Les ventes ont augmenté.",
        "Le CA croît.",
        "Les ventes grimpent.",
        "Le CA monte.",
        "Le CA a bondi.",
        "Le CA s'envole.",
        "Le CA rebondit.",
        "Le CA est en hausse.",
        "Le CA est en progression.",
        "Le CA est en croissance.",
    ],
)
def test_formes_conjuguees_et_accordees_de_hausse_sont_reconnues(phrase):
    # Bug attrapé : liste limitée à l'infinitif ou au singulier présent, manquant les pluriels,
    # participes passés ou locutions nominales.
    constats = sens().controler(phrase, SERIE_BAISSE, [])

    assert len(constats) == 1, phrase
    assert constats[0]["nature"] == "direction"


@pytest.mark.parametrize(
    "phrase",
    [
        "Le CA a reculé.",
        "Les ventes reculent.",
        "Le CA baisse.",
        "Les ventes chutent.",
        "Le CA diminue.",
        "Le CA décroît.",
        "Le CA a plongé.",
        "Le CA s'effondre.",
        "Le CA se replie.",
        "Le CA fléchit.",
        "Le CA est en baisse.",
        "Le CA est en recul.",
        "Le CA est en repli.",
    ],
)
def test_formes_conjuguees_et_accordees_de_baisse_sont_reconnues(phrase):
    # Bug attrapé : conjugaison ou locution de baisse manquée dans le motif.
    constats = sens().controler(phrase, SERIE_HAUSSE, [])

    assert len(constats) == 1, phrase
    assert constats[0]["nature"] == "direction"


def test_hors_liste_et_sujet_baisse_de_tva_respectent_strictement_la_liste():
    # Bug attrapé : ajout sauvage de « gagner » (faux positif sur « gagne un marché »), matching
    # de « hausse » nu sans « en », ou invention d'un constat hors liste sur « baisse de TVA ».
    assert sens().controler("Le CA gagne un marché.", SERIE_BAISSE, []) == []
    assert sens().controler("La hausse des prix pèse sur le trimestre.", SERIE_BAISSE, []) == []
    assert sens().controler("Le CA décolle en fin de période.", SERIE_BAISSE, []) == []
    assert sens().controler("La baisse de TVA fait progresser le CA.", SERIE_HAUSSE, []) == []
    assert sens().controler("La baisse de TVA porte sur le trimestre.", SERIE_BAISSE, []) == []


# --- Superlatif et pic --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "phrase",
    [
        "Lyon mène les ventes.",
        "Lyon est en tête.",
        "Lyon domine le classement.",
        "Lyon est premier.",
        "Lyon est première.",
        "Lyon a le plus élevé.",
        "Lyon est le plus haut.",
        "Lyon est le plus fort.",
        "Lyon est le plus grand.",
        "Lyon est numéro un.",
    ],
)
def test_superlatif_maximum_faux_rend_un_constat_avec_les_deux_valeurs(phrase):
    # Bug attrapé : tournure de maximum oubliée, ou constat sans les valeurs du vrai premier et
    # du libellé cité.
    constats = sens().controler(phrase, CLASSEMENT_VILLES, [])

    assert len(constats) == 1, phrase
    assert constats[0]["nature"] == "superlatif"
    assert "Lyon" in constats[0]["constat"]
    assert "Paris" in constats[0]["constat"]
    assert "512" in constats[0]["constat"]
    assert "430" in constats[0]["constat"]


def test_superlatif_maximum_vrai_et_minimum_vrai_ou_faux():
    # Bug attrapé : superlatif vrai avertit à tort, ou tournures de minimum non contrôlées.
    assert sens().controler("Paris mène les ventes.", CLASSEMENT_VILLES, []) == []
    assert sens().controler("Lille ferme la marche.", CLASSEMENT_VILLES, []) == []
    assert sens().controler("Lille est dernier.", CLASSEMENT_VILLES, []) == []

    for phrase in (
        "Lyon ferme la marche.",
        "Lyon est dernier.",
        "Lyon est dernière.",
        "Lyon est le plus bas.",
        "Lyon est le plus faible.",
    ):
        constats = sens().controler(phrase, CLASSEMENT_VILLES, [])
        assert len(constats) == 1, phrase
        assert constats[0]["nature"] == "superlatif"
        assert "Lyon" in constats[0]["constat"]
        assert "Lille" in constats[0]["constat"]
        assert "430" in constats[0]["constat"]
        assert "180" in constats[0]["constat"]


def test_superlatif_a_egalite_sans_libelle_ou_avec_deux_libelles_se_tait():
    # Bug attrapé : un ex aequo échoue parce qu'un seul gagnant est gardé, ou une phrase sans
    # libellé (ou comparant deux libellés) déclenche un faux constat.
    egalite_max = [
        {"ville": "Paris", "ca": 512},
        {"ville": "Lyon", "ca": 512},
        {"ville": "Lille", "ca": 180},
    ]
    egalite_min = [
        {"ville": "Paris", "ca": 512},
        {"ville": "Lyon", "ca": 180},
        {"ville": "Lille", "ca": 180},
    ]

    assert sens().controler("Lyon mène.", egalite_max, []) == []
    assert sens().controler("Paris mène.", egalite_max, []) == []
    assert sens().controler("Lyon ferme la marche.", egalite_min, []) == []
    assert sens().controler("Le réseau mène les ventes.", CLASSEMENT_VILLES, []) == []
    assert sens().controler("Lyon mène devant Paris.", CLASSEMENT_VILLES, []) == []


@pytest.mark.parametrize(
    ("phrase", "attendu"),
    [
        pytest.param("Pic en mars.", "mai", id="pic-mois"),
        pytest.param("Le CA culmine en mars 2026.", "mai", id="culmine-mois-annee"),
        pytest.param("Record en 2026-03.", "mai", id="record-iso"),
        pytest.param("Sommet en février.", "mai", id="sommet-fevrier"),
        pytest.param("Creux en mars.", "janvier", id="creux-mois"),
        pytest.param("Le CA atteint son plus bas en 2026-03.", "janvier", id="plus-bas-iso"),
    ],
)
def test_pic_et_creux_sur_mauvaise_periode_rendent_un_constat(phrase, attendu):
    # Bug attrapé : pic/creux non contrôlé, ou format « mars 2026 » / « 2026-03 » non reconnu.
    constats = sens().controler(phrase, SERIE_PICS, [])

    assert len(constats) == 1, phrase
    assert constats[0]["nature"] == "pic"
    constat = constats[0]["constat"].lower()
    assert attendu in constat or ("2026-05" if attendu == "mai" else "2026-01") in constat


def test_pic_et_creux_sur_bonne_periode_ou_a_egalite_se_taisent():
    # Bug attrapé : faux positif sur le vrai pic/creux, ou sur un maximum partagé par deux mois.
    assert sens().controler("Pic en mai.", SERIE_PICS, []) == []
    assert sens().controler("Record en mai 2026.", SERIE_PICS, []) == []
    assert sens().controler("Culmine en 2026-05.", SERIE_PICS, []) == []
    assert sens().controler("Creux en janvier.", SERIE_PICS, []) == []
    assert sens().controler("Plus bas en 2026-01.", SERIE_PICS, []) == []

    egalite = [
        {"mois": "2026-01", "ca": 100},
        {"mois": "2026-03", "ca": 500},
        {"mois": "2026-05", "ca": 500},
    ]
    assert sens().controler("Pic en mars.", egalite, []) == []


# --- Cause --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("phrase", "connecteur"),
    [
        ("Le CA évolue grâce à la promotion.", "grâce à"),
        ("Le CA évolue à cause de la météo.", "à cause de"),
        ("Le CA évolue en raison de la grève.", "en raison de"),
        ("Cet écart est dû à un effet calendaire.", "dû à"),
        ("Cette variation est due à la campagne.", "due à"),
        ("Le résultat change du fait de la remise.", "du fait de"),
        ("Les ventes bougent sous l'effet de l'offre.", "sous l'effet de"),
        ("L'écart s'explique par la fermeture.", "s'explique par"),
        ("La promotion explique cet écart.", "explique"),
        ("La remise entraîne cet écart.", "entraîne"),
        ("La panne provoque cet écart.", "provoque"),
        ("Cet écart est la conséquence de l'offre.", "conséquence de"),
        ("Suite à l'ouverture, le CA change.", "suite à"),
    ],
)
def test_cause_sans_evenement_rend_un_constat_qui_cite_le_connecteur(phrase, connecteur):
    # Bug attrapé : connecteur de cause absent de la liste, ou constat silencieux sans journal.
    constats = sens().controler(phrase, SERIE_BAISSE, [])

    assert len(constats) == 1, phrase
    assert constats[0]["nature"] == "cause"
    assert connecteur in constats[0]["constat"].lower()


def test_cause_avec_evenement_sur_la_periode_se_tait_et_hors_periode_avertit():
    # Bug attrapé : tout événement du journal suffit même hors période (`sur_periode` oublié),
    # ou un événement sur la période est rejeté parce que son titre ne correspond pas au texte.
    sur_periode = [evt("2026-02-10", "Incident logistique")]
    mois_entier = [evt("2026-03", "Promotion de printemps")]
    hors_periode = [evt("2025-03-01", "Promotion de printemps", fin="2025-03-15")]

    assert sens().controler("Le CA varie grâce à la promotion.", SERIE_BAISSE, sur_periode) == []
    assert sens().controler("Le CA varie grâce à la promotion.", SERIE_BAISSE, mois_entier) == []

    constats = sens().controler("Le CA varie grâce à la promotion.", SERIE_BAISSE, hors_periode)
    assert len(constats) == 1
    assert constats[0]["nature"] == "cause"


def test_cause_sans_periode_dans_l_analyse_accepte_tout_evenement_du_journal():
    # Bug attrapé : sans période dans l'analyse (classement), la cause avertit même quand un
    # événement existe dans le journal.
    journal = [evt("2025-06-01", "Ouverture de magasin")]

    assert sens().controler("Paris mène grâce à l'ouverture.", CLASSEMENT_VILLES, journal) == []
    constats = sens().controler("Paris mène grâce à l'ouverture.", CLASSEMENT_VILLES, [])
    assert len(constats) == 1
    assert constats[0]["nature"] == "cause"


# --- Analyse ni série ni classement -------------------------------------------------------------


@pytest.mark.parametrize(
    "table",
    [
        pytest.param(
            [{"ville": "Paris", "ca": 512, "marge": 90}, {"ville": "Lyon", "ca": 430, "marge": 80}],
            id="deux-mesures",
        ),
        pytest.param(
            [
                {"mois": "2026-01", "ville": "Paris", "produit": "A", "ca": 100},
                {"mois": "2026-02", "ville": "Paris", "produit": "A", "ca": 80},
            ],
            id="deux-textes",
        ),
        pytest.param([{"mois": "2026-01", "ca": 100}], id="une-ligne"),
    ],
)
def test_analyse_ni_serie_ni_classement_ne_rend_aucun_constat_de_direction_ni_superlatif(table):
    # Bug attrapé : le contrôle tente de juger direction, superlatif ou pic sur une table qu'il
    # ne sait pas interpréter.
    constats = sens().controler("Lyon progresse. Lyon mène. Pic en janvier.", table, [])

    assert constats == []
    causes = sens().controler("Lyon varie grâce à la campagne.", table, [])
    assert len(causes) == 1
    assert causes[0]["nature"] == "cause"


# --- Intégration `supports` : modes avertissement, bloquant, coupe et portée --------------------


def test_en_avertissement_par_defaut_le_support_est_publie_avec_sens_et_confiance_a_verifier(
    projet_baisse,
):
    # Bug attrapé : le défaut bloque au lieu d'avertir, la fiche perd `sens`, la confiance reste
    # à `verifie`, ou le texte rendu au modèle omet le constat.
    demande = demande_unique("ca-baisse", "Le CA progresse au trimestre")

    resultat = supports.composer(projet_baisse.racine, projet_baisse.id, demande)

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = projet_baisse.fiche(resultat.fiche["support"])
    assert len(fiche["sens"]) == 1
    assert fiche["sens"][0]["chemin"] == TITRE
    assert fiche["sens"][0]["nature"] == "direction"
    assert "progresse" in fiche["sens"][0]["constat"].lower()
    assert "420" in fiche["sens"][0]["constat"]
    assert "388" in fiche["sens"][0]["constat"]
    assert fiche["confiance"] == "a_verifier"
    assert resultat.fiche["confiance"] == "a_verifier"
    assert fiche["sens"][0]["constat"] in resultat.texte


def test_en_avertissement_les_constats_de_sens_suivent_les_avertissements_du_support(
    projet_baisse,
):
    # Bug attrapé : les constats de sens remplacent les avertissements du support ou passent
    # avant eux dans le texte renvoyé au modèle. Spec 76 : plus d'avertissement de composition
    # dans la fiche, un titre trop long en reste un.
    demande = demande_unique("ca-baisse", "Le CA progresse au trimestre " + "x" * 70)

    resultat = supports.composer(projet_baisse.racine, projet_baisse.id, demande)

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    constat = resultat.fiche["sens"][0]["constat"]
    pos_kit = resultat.texte.find("TITRE_LONG")
    pos_sens = resultat.texte.find(constat)
    assert pos_kit != -1, resultat.texte
    assert pos_sens != -1, resultat.texte
    assert pos_kit < pos_sens


@pytest.mark.parametrize(
    ("analyse", "titre"),
    [
        pytest.param("ca-baisse", "Le CA progresse", id="direction"),
        pytest.param("ventes-ville", "Lyon mène les ventes", id="superlatif"),
        pytest.param("ca-pics", "Pic en janvier", id="pic"),
    ],
)
def test_en_bloquant_direction_superlatif_ou_pic_refuse_le_support_du_modele(
    projet_baisse, monkeypatch, analyse, titre
):
    # Bug attrapé : en mode `bloquant`, un constat de direction, superlatif ou pic publie quand
    # même, ou le refus n'indique pas le correctif de la spec.
    monkeypatch.setattr(config, "CONTROLE_SENS", "bloquant", raising=False)
    demande = demande_unique(analyse, titre)

    resultat = supports.composer(projet_baisse.racine, projet_baisse.id, demande)

    assert resultat.ok is False
    assert "Support refusé, sens non vérifié :" in resultat.texte
    assert "Réécris la phrase ou relance l'analyse" in resultat.texte
    assert not (projet_baisse.dossier / "supports").exists() or not list(
        (projet_baisse.dossier / "supports").glob("*/v*")
    )


def test_en_bloquant_un_constat_de_cause_reste_un_avertissement(projet_baisse, monkeypatch):
    # Bug attrapé : la cause bloque en mode `bloquant`, alors que la spec dit qu'elle reste un
    # avertissement dans tous les cas.
    monkeypatch.setattr(config, "CONTROLE_SENS", "bloquant", raising=False)
    demande = demande_unique(
        "ca-baisse", "Le CA recule au trimestre", commentaire="Le repli vient grâce à la météo."
    )

    resultat = supports.composer(projet_baisse.racine, projet_baisse.id, demande)

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = projet_baisse.fiche(resultat.fiche["support"])
    assert [(c["chemin"], c["nature"]) for c in fiche["sens"]] == [(COMMENTAIRE, "cause")]
    assert fiche["confiance"] == "verifie"  # spec 74 : une cause est une hypothèse


def test_supports_lit_le_journal_des_evenements_pour_controler_la_cause(projet_baisse):
    # Bug attrapé : `supports` passe une liste d'événements vide au contrôle du sens, ou ne filtre
    # pas par la période de l'analyse.
    demande = demande_unique(
        "ca-baisse",
        "Le CA recule au trimestre",
        commentaire="Le repli vient grâce à la promotion.",
    )
    evenements.definir(
        projet_baisse.racine,
        projet_baisse.id,
        [{"debut": "2025-02-01", "fin": "2025-02-15", "titre": "Ancienne promotion"}],
    )
    hors = supports.composer(projet_baisse.racine, projet_baisse.id, copy.deepcopy(demande))
    assert hors.ok and hors.fiche is not None
    assert [(c["chemin"], c["nature"]) for c in hors.fiche["sens"]] == [(COMMENTAIRE, "cause")]

    evenements.definir(
        projet_baisse.racine,
        projet_baisse.id,
        [{"debut": "2026-02-01", "fin": "2026-02-15", "titre": "Promotion de février"}],
    )
    sur = supports.composer(projet_baisse.racine, projet_baisse.id, copy.deepcopy(demande))
    assert sur.ok and sur.fiche is not None
    assert not sur.fiche.get("sens")


def test_en_bloquant_un_texte_saisi_par_l_utilisateur_est_signale_et_publie(
    projet_baisse, monkeypatch
):
    # Bug attrapé : un texte édité par l'utilisateur est bloqué en mode `bloquant`, en violation
    # de la décision 0006.
    demande = demande_unique("ca-baisse", "Le CA recule au trimestre")
    v1 = supports.composer(projet_baisse.racine, projet_baisse.id, demande)
    assert v1.ok and v1.fiche is not None
    support = v1.fiche["support"]
    monkeypatch.setattr(config, "CONTROLE_SENS", "bloquant", raising=False)

    v2 = supports.modifier_textes(
        projet_baisse.racine,
        projet_baisse.id,
        support,
        1,
        [{"chemin": TITRE, "texte": "Le CA progresse au trimestre"}],
    )

    assert v2["version"] == 2
    fiche = projet_baisse.fiche(support, 2)
    assert any(c["chemin"] == TITRE and c["nature"] == "direction" for c in fiche["sens"])
    assert fiche["confiance"] == "a_verifier"


def test_en_coupe_rien_n_est_controle(projet_baisse, monkeypatch):
    # Bug attrapé : `CONTROLE_SENS=coupe` continue à remplir `sens` ou à baisser la confiance.
    monkeypatch.setattr(config, "CONTROLE_SENS", "coupe", raising=False)
    demande = demande_unique("ca-baisse", "Le CA progresse grâce à la promo")

    resultat = supports.composer(projet_baisse.racine, projet_baisse.id, demande)

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = projet_baisse.fiche(resultat.fiche["support"])
    assert not fiche.get("sens")
    if not any(a.startswith("Rendu non") for a in fiche["avertissements"]):
        assert fiche["confiance"] == "verifie"


def test_portee_diapositive_a_deux_analyses_support_entier_et_champs_ignores(projet_baisse):
    # Bug attrapé : direction/superlatif contrôlés sur la couverture, la conclusion ou une
    # diapositive à deux analyses ; sous-titres, mesure ou titre de section contrôlés à tort.
    demande = {
        "titre": "Le CA progresse grâce à la promo",
        "sous_titre": "Le CA progresse grâce à la promo",
        "sections": [
            {
                "titre": "Le CA progresse grâce à la promo",
                "diapositives": [
                    {
                        "analyses": ["ca-baisse", "ventes-ville"],
                        "titre": "Le CA progresse grâce à la promo",
                        "sous_titre": "Le CA progresse grâce à la promo",
                        "mesure": "Le CA progresse grâce à la promo",
                        "polarite": "HIGHER_IS_BETTER",
                        "commentaire": "Lyon mène le trimestre.",
                    }
                ],
            }
        ],
        "conclusion": ["Le CA progresse grâce à la promo"],
    }

    resultat = supports.composer(projet_baisse.racine, projet_baisse.id, demande)

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = projet_baisse.fiche(resultat.fiche["support"])
    signales = {(c["chemin"], c["nature"]) for c in fiche["sens"]}
    assert signales == {
        ("titre", "cause"),
        (TITRE, "cause"),
        (CONCLUSION, "cause"),
    }


def test_colonne_hors_donnees_exclue_du_controle_du_sens(tmp_path, monkeypatch):
    # Bug attrapé : `supports` passe la table brute au lieu de retirer `colonnes_hors_donnees`
    # (spec 28) : la colonne constante ajoutée empêche la détection de la série.
    p = Projet(tmp_path / "donnees")
    p.deposer("mensuel", ("mois", "ca"), [("2026-01", 420), ("2026-02", 400), ("2026-03", 388)])
    p.interroger(
        "ca-constante",
        "SELECT mois, ca, 500 AS objectif FROM mensuel ORDER BY mois",
        "CA avec constante",
    )
    p.ecrire_meta("ca-constante", colonnes_hors_donnees=["objectif"])
    monkeypatch.setattr(config, "CONTROLE_SENS", "bloquant", raising=False)

    resultat = supports.composer(p.racine, p.id, demande_unique("ca-constante", "Le CA progresse"))

    assert resultat.ok is False
    assert "Support refusé, sens non vérifié :" in resultat.texte


# --- Rejeu (spec 14) ----------------------------------------------------------------------------


def test_au_rejeu_un_titre_sans_nombre_dont_la_direction_s_est_inversee_est_a_revoir(tmp_path):
    # Bug attrapé : le rejeu ne vérifie que les chiffres et publie un titre sans nombre devenu
    # faux (« Le CA progresse » sur une série désormais en baisse).
    p = Projet(tmp_path / "donnees")
    p.deposer("mensuel", ("mois", "ca"), [("2026-01", 300), ("2026-02", 350), ("2026-03", 420)])
    p.interroger("ca-mensuel", "SELECT mois, ca FROM mensuel ORDER BY mois", "CA mensuel")
    v1 = supports.composer(p.racine, p.id, demande_unique("ca-mensuel", "Le CA progresse"))
    assert v1.ok and v1.fiche is not None
    support = v1.fiche["support"]
    automatisations.creer(p.racine, p.id, support, version=1, titre="Suivi CA")
    p.deposer("mensuel", ("mois", "ca"), [("2026-01", 420), ("2026-02", 350), ("2026-03", 300)])

    resultat = automatisations.rejouer(p.racine, p.id, "suivi-ca")

    assert resultat["etat"] == "textes_a_revoir", resultat
    assert p.versions(support) == ["v1"]
    (texte,) = resultat["textes"]
    assert texte["chemin"] == TITRE
    assert texte["texte"] == "Le CA progresse"
    assert texte["raison"] == "sens"
    assert isinstance(texte["constat"], str) and texte["constat"].strip()
    assert "420" in texte["constat"] and "300" in texte["constat"]

    corrige = automatisations.rejouer(
        p.racine, p.id, "suivi-ca", corrections={TITRE: "Le CA recule"}
    )
    assert corrige["etat"] == "publie", corrige
    assert not p.fiche(support, 2).get("sens")


def test_au_rejeu_en_mode_coupe_le_sens_n_arrete_pas_le_rejeu(tmp_path, monkeypatch):
    # Bug attrapé : `CONTROLE_SENS=coupe` oublié dans le chemin du rejeu.
    p = Projet(tmp_path / "donnees")
    p.deposer("mensuel", ("mois", "ca"), [("2026-01", 300), ("2026-02", 350), ("2026-03", 420)])
    p.interroger("ca-mensuel", "SELECT mois, ca FROM mensuel ORDER BY mois", "CA mensuel")
    v1 = supports.composer(p.racine, p.id, demande_unique("ca-mensuel", "Le CA progresse"))
    assert v1.ok and v1.fiche is not None
    automatisations.creer(p.racine, p.id, v1.fiche["support"], version=1, titre="Suivi CA")
    p.deposer("mensuel", ("mois", "ca"), [("2026-01", 420), ("2026-02", 350), ("2026-03", 300)])
    monkeypatch.setattr(config, "CONTROLE_SENS", "coupe", raising=False)

    resultat = automatisations.rejouer(p.racine, p.id, "suivi-ca")

    assert resultat["etat"] == "publie", resultat


# --- Partie 2 : Jev en appoint (décision 0009) --------------------------------------------------


def test_partie_2_coupee_par_defaut_le_faux_classifieur_n_est_jamais_appele(projet_baisse):
    # Bug attrapé : `SENS_PAR_JEV` ignoré : des phrases partent chez Jev dès qu'un classifieur
    # est branché, en violation de la décision 0009 (point 5).
    classifieur = FauxClassifieurSens(choix="hausse", confiance=0.95)
    demande = demande_unique("ca-baisse", "Le CA marque le pas", commentaire="L'activité se tasse.")

    resultat = composer_avec_classifieur(
        projet_baisse.racine, projet_baisse.id, demande, classifieur=classifieur
    )

    assert resultat.ok is True, resultat.texte
    assert classifieur.appels == 0
    assert resultat.fiche is not None
    assert not resultat.fiche.get("sens")


def test_partie_2_active_envoie_sans_chiffre_avec_mesure_en_une_seule_requete(
    projet_baisse, monkeypatch
):
    # Bug attrapé : des nombres de la phrase fuient chez Jev, le libellé de mesure manque,
    # plusieurs requêtes partent par support, ou des phrases déjà couvertes par le lexique /
    # sur un classement sont envoyées à tort.
    monkeypatch.setattr(config, "SENS_PAR_JEV", True, raising=False)
    classifieur = FauxClassifieurSens(choix="stable", confiance=0.9)
    demande = {
        "titre": "Bilan trimestriel",
        "sections": [
            {
                "titre": "Évolution",
                "diapositives": [
                    {
                        "analyse": "ca-baisse",
                        "titre": "Le CA tient 420 puis 388",
                        "sous_titre": "CA en k€",
                        "polarite": "HIGHER_IS_BETTER",
                        "mesure": "Chiffre d'affaires net",
                        "commentaire": "L'activité se tasse autour de 400.",
                    },
                    {
                        "analyse": "ca-baisse",
                        "titre": "Le CA recule nettement",
                        "sous_titre": "CA en k€",
                        "polarite": "HIGHER_IS_BETTER",
                    },
                    {
                        "analyse": "ventes-ville",
                        "titre": "Paris garde sa position",
                        "sous_titre": "CA en k€",
                        "polarite": "HIGHER_IS_BETTER",
                    },
                ],
            }
        ],
        "conclusion": ["Maintenir le rythme"],
    }

    resultat = composer_avec_classifieur(
        projet_baisse.racine, projet_baisse.id, demande, classifieur=classifieur
    )

    assert resultat.ok is True, resultat.texte
    assert classifieur.appels == 1
    questions = classifieur.questions("choice")
    assert len(questions) == 2  # titre et commentaire de la diapositive 1 seulement
    envoye = texte_de(classifieur.requetes[0])
    assert "N" in envoye
    for nombre in ("420", "400", "388", "512", "430", "180"):
        assert nombre not in envoye, f"Nombre {nombre} envoyé à Jev : {envoye}"
    assert "Chiffre d'affaires net" in envoye
    assert "Le CA recule nettement" not in envoye
    assert "Paris garde sa position" not in envoye
    assert "mensuel.csv" not in envoye


def test_partie_2_active_n_envoie_pas_une_phrase_qui_nomme_une_valeur_sensible(
    tmp_path, monkeypatch
):
    # Bug attrapé : une valeur d'une colonne sensible citée dans un titre ou un commentaire fuit
    # chez TypeSafe (décision 0009, section Conséquences).
    p = Projet(tmp_path / "donnees", "Clients sensibles")
    p.deposer(
        "clients",
        ("client", "mois", "ca"),
        [
            ("ZoeMarchalSecret", "2026-01", 420),
            ("ZoeMarchalSecret", "2026-02", 400),
            ("ZoeMarchalSecret", "2026-03", 388),
        ],
    )
    contrat = contrats.lire_contrat(p.racine, p.id, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] == "client"
    contrats.definir_contrat(p.racine, p.id, "clients", contrat)
    p.interroger(
        "ca-mensuel", "SELECT mois, sum(ca) AS ca FROM clients GROUP BY mois ORDER BY mois"
    )
    monkeypatch.setattr(config, "SENS_PAR_JEV", True, raising=False)
    classifieur = FauxClassifieurSens(choix="hausse", confiance=0.95)
    demande = {
        "titre": "Suivi mensuel",
        "sections": [
            {
                "titre": "Évolution",
                "diapositives": [
                    {
                        "analyse": "ca-mensuel",
                        "titre": "ZoeMarchalSecret marque le pas",
                        "sous_titre": "CA en k€",
                        "polarite": "HIGHER_IS_BETTER",
                        "commentaire": "L'activité se tasse sur le trimestre.",
                    }
                ],
            }
        ],
        "conclusion": ["Suivre l'activité"],
    }

    resultat = composer_avec_classifieur(p.racine, p.id, demande, classifieur=classifieur)

    assert resultat.ok is True, resultat.texte
    assert classifieur.appels == 1
    envoye = texte_de(classifieur.requetes[0])
    assert "ZoeMarchalSecret" not in envoye
    assert len(classifieur.questions("choice")) == 1  # seul le commentaire sûr est parti


@pytest.mark.parametrize(
    ("choix", "confiance"),
    [
        pytest.param("hausse", 0.69, id="sous-le-seuil"),
        pytest.param("stable", 0.95, id="stable"),
        pytest.param("aucun", 0.95, id="aucun"),
        pytest.param("baisse", 0.95, id="sens-conforme"),
    ],
)
def test_partie_2_active_sous_seuil_stable_aucun_ou_conforme_ne_rend_rien(
    projet_baisse, monkeypatch, choix, confiance
):
    # Bug attrapé : une réponse incertaine, neutre ou conforme crée un faux avertissement Jev.
    monkeypatch.setattr(config, "SENS_PAR_JEV", True, raising=False)
    monkeypatch.setattr(config, "SEUIL_CONFIANCE_SENS", 0.7, raising=False)
    classifieur = FauxClassifieurSens(choix=choix, confiance=confiance)
    demande = demande_unique("ca-baisse", "Le CA marque le pas")

    resultat = composer_avec_classifieur(
        projet_baisse.racine, projet_baisse.id, demande, classifieur=classifieur
    )

    assert resultat.ok is True, resultat.texte
    assert classifieur.appels == 1
    assert resultat.fiche is not None
    assert not resultat.fiche.get("sens")


def test_partie_2_active_respecte_la_regle_des_deux_ecarts(tmp_path, monkeypatch):
    # Bug attrapé : Jev déclenche sur un seul écart opposé au lieu d'appliquer la règle des deux
    # écarts.
    p = Projet(tmp_path / "donnees")
    p.deposer("rebond", ("mois", "ca"), [("2026-01", 420), ("2026-02", 350), ("2026-03", 388)])
    p.interroger("ca-rebond", "SELECT mois, ca FROM rebond ORDER BY mois")
    monkeypatch.setattr(config, "SENS_PAR_JEV", True, raising=False)
    classifieur = FauxClassifieurSens(choix="hausse", confiance=0.95)

    resultat = composer_avec_classifieur(
        p.racine, p.id, demande_unique("ca-rebond", "Le CA marque le pas"), classifieur=classifieur
    )

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    assert not resultat.fiche.get("sens")


def test_partie_2_active_contradiction_jev_avertit_avec_origine_jev_et_ne_bloque_jamais(
    projet_baisse, monkeypatch
):
    # Bug attrapé : un constat issu de Jev bloque en mode `bloquant` ou oublie `origine: "jev"`.
    monkeypatch.setattr(config, "SENS_PAR_JEV", True, raising=False)
    monkeypatch.setattr(config, "CONTROLE_SENS", "bloquant", raising=False)
    monkeypatch.setattr(config, "SEUIL_CONFIANCE_SENS", 0.7, raising=False)
    classifieur = FauxClassifieurSens(choix="hausse", confiance=0.85)
    demande = demande_unique("ca-baisse", "Le CA marque le pas")

    resultat = composer_avec_classifieur(
        projet_baisse.racine, projet_baisse.id, demande, classifieur=classifieur
    )

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = projet_baisse.fiche(resultat.fiche["support"])
    assert len(fiche["sens"]) == 1
    assert fiche["sens"][0]["chemin"] == TITRE
    assert fiche["sens"][0]["nature"] == "direction"
    assert fiche["sens"][0]["origine"] == "jev"
    assert fiche["confiance"] == "verifie"  # spec 74 : Jev lit à une probabilité, hypothèse


def test_partie_2_active_panne_ou_reponse_illisible_ne_rend_rien_sans_erreur(
    projet_baisse, classifieur_en_panne, classifieur_illisible, monkeypatch
):
    # Bug attrapé : une panne réseau ou une réponse vide de Jev fait échouer la publication du
    # support.
    monkeypatch.setattr(config, "SENS_PAR_JEV", True, raising=False)
    demande = demande_unique("ca-baisse", "Le CA marque le pas")

    for classifieur in (classifieur_en_panne, classifieur_illisible):
        resultat = composer_avec_classifieur(
            projet_baisse.racine, projet_baisse.id, copy.deepcopy(demande), classifieur=classifieur
        )
        assert resultat.ok is True, resultat.texte
        assert resultat.fiche is not None
        assert not resultat.fiche.get("sens")


def test_creer_outils_et_build_agent_transmettent_le_classifieur_a_composer_support(
    projet_baisse, faux_modele, appel_outil, reponse, monkeypatch
):
    # Bug attrapé : `build_agent` passe le classifieur à la garde mais oublie de le passer à
    # `creer_outils(racine, classifieur=...)` (spec 31, partie 2).
    monkeypatch.setattr(config, "SENS_PAR_JEV", True, raising=False)
    classifieur = FauxClassifieurSens(choix="hausse", confiance=0.9)
    outils = importlib.import_module("constat.tools").creer_outils(
        projet_baisse.racine, classifieur=classifieur
    )
    assert len(outils) == 7  # spec 115 : `relire`

    demande = demande_unique("ca-baisse", "Le CA marque le pas")
    modele = faux_modele(appel_outil("composer_support", demande), reponse("Le support est prêt."))
    agent = build_agent(modele, racine=projet_baisse.racine, classifieur=classifieur)

    resultat = agent.invoke(
        {
            "messages": [{"role": "user", "content": "Compose le support du trimestre."}],
            "projet": projet_baisse.id,
        }
    )

    assert len(classifieur.questions("choice")) == 1
    retours = [m for m in resultat["messages"] if isinstance(m, ToolMessage)]
    assert len(retours) == 1
    (fiche,) = resultat["artefacts"]
    assert fiche["sens"][0]["origine"] == "jev"


def test_le_module_sens_expose_phrases_a_classer():
    # Bug attrapé : la fonction publique `phrases_a_classer` nommée par la spec est absente.
    assert callable(sens().phrases_a_classer)


# --- Garde de budget : six outils (specs 92, 109 et 112) et contexte fixe sous le plafond ----------------------------


def test_les_cinq_outils_restent_inchanges_et_le_contexte_fixe_reste_sous_son_plafond(tmp_path):
    # Bug attrapé : la spec 31 ajoute un outil, un argument au schéma de `composer_support`, ou
    # allonge le prompt système au-delà de 10 800 caractères.
    outils = creer_outils(tmp_path)
    assert sorted(o.name for o in outils) == [
        "afficher",
        "composer_support",
        "composer_tableau_de_bord",
        "enregistrer",
        "interroger",
        "memoriser",
        "relire",
    ]

    schemas = sum(
        len(json.dumps(convert_to_openai_tool(outil), ensure_ascii=False)) for outil in outils
    )
    assert len(SYSTEM_PROMPT) + schemas <= PLAFOND_CONTEXTE_FIXE
