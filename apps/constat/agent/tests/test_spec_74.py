"""Spec 74 : avertissements à deux destinataires (registre, artefact d'`interroger`, confiance,
lecture des preuves, journal, relevé du tour). Phase rouge, écrite depuis la spec seule.

Forme fixée par ces tests (la spec nomme le module, pas ses fonctions) :
- `constat.avertissements.classe(code) -> str` : `"demontre"`, `"hypothese"`, `"contexte"` ou
  `"consigne"` ; un code absent du registre rend `"hypothese"`.
- `constat.avertissements.phrase(code) -> str` : la phrase montrée à l'utilisateur, sans code.
- `Resultat.avertissements` (défaut `None`) ; le `ToolMessage` d'`interroger` porte
  `artifact={"avertissements": [{code, classe, phrase, detail}]}` (`detail` absent pour un code
  de `CODES_QUI_CITENT` sur un aperçu verrouillé) ; un refus n'a pas d'`artifact`.
- `lire_preuves` rend `reserves` (`{code, phrase, detail, analyse, diapositives: [{chemin, annexe}],
  chiffres}`, `chiffres` : nombres écrits tels que dans le texte, ou objets `{nombre, ...}`),
  `eclairages` (`{code, phrase, detail?, analyse?}`), et `classe` sur chaque avertissement de
  `provenance.analyses` et chaque constat de `sens`.
- Événement `requete` du journal : `details.classes`, même ordre que `details.avertissements`.
- Relevé du tour : `appels.outils[i].avertissements` = `[{code, classe, phrase}]` pour `interroger`.

Le module `constat.avertissements` est chargé à l'exécution (`registre()`) : tant qu'il manque,
chaque test qui s'en sert échoue, pas la collecte du fichier.
"""

import csv
import importlib
import io
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_typesafe import ChoiceAnswer, ClassifierResponse, NoulAnswer

from constat import config, contrats, controles, projets, relations, requetes, supports
from constat.graph import build_agent
from constat.resultat import Resultat

CLASSES = {"demontre", "hypothese", "contexte", "consigne"}
RE_CODE = re.compile(r"[A-Z]+_[A-Z_]+")

# Le tableau « Registre » de la spec, code par code.
REGISTRE_SPEC: dict[str, str] = {
    "JOINTURE_DEMULTIPLIE": "demontre",
    "SOMME_NON_ADDITIVE": "demontre",
    "SOMME_SEMI_ADDITIVE": "demontre",
    "SENS_INVERSE_PAR_SEGMENT": "demontre",
    "JOINTURE_HORS_RELATION": "hypothese",
    "MOYENNE_DE_MOYENNES": "hypothese",
    "MOYENNE_SANS_EFFECTIF": "hypothese",
    "PETIT_EFFECTIF": "hypothese",
    "EFFECTIF_ABSENT": "hypothese",
    "PERIODE_INCOMPLETE": "demontre",
    "MANQUANTS": "demontre",
    "COLONNE_HORS_DONNEES": "hypothese",
    "CONTROLES_STATISTIQUES_INTERROMPUS": "hypothese",
    "SAISONNALITE": "contexte",
    "DOCUMENT_PERIME": "contexte",
    "SENS_DIRECTION": "demontre",
    "SENS_SUPERLATIF": "demontre",
    "SENS_PIC": "demontre",
    "SENS_CAUSE": "hypothese",
    "SENS_JEV": "hypothese",
    "TITRE_SUJET": "consigne",
    "TITRE_LONG": "consigne",
    "COMMENTAIRE_LONG": "consigne",
    "ACTION_LONGUE": "consigne",
    "SECTION_LONGUE": "consigne",
    "ANALYSE_EN_DOUBLE": "consigne",
    "INTENTION_SANS_COMPOSITION": "consigne",
    "TITLE_NUMBER_UNVERIFIED": "consigne",
    "TITRE_TROP_LONG": "consigne",
    "COMMENTAIRE_TROP_LONG": "consigne",
    "ACTION_TROP_LONGUE": "consigne",
    "TROP_DE_CLES": "consigne",
}
CODE_INCONNU = "CODE_INCONNU_SPEC_SOIXANTE_QUATORZE"


def registre() -> ModuleType:
    return importlib.import_module("constat.avertissements")


@pytest.fixture(autouse=True)
def modes_actifs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec 75 : les tests de la spec 74 éprouvent les deux destinataires, pas les modes par
    défaut ; tous les codes sont posés en `actif`."""
    for code in [
        *registre().REGISTRE,
        *[c for c, _ in controles.CONTROLES],
        *[c for c, _ in controles.STATISTIQUES],
    ]:
        monkeypatch.setattr(config, f"AVERT_{code}", "actif", raising=False)


def codes_emis() -> list[str]:
    """Chaque code que le code peut émettre : contrôles (specs 28, 38), règles bloquantes, et
    les codes que la spec liste (textes et rendu d'un support, natures de sens)."""
    emis = [code for code, _ in controles.CONTROLES]
    emis += [code for code, _ in controles.STATISTIQUES]
    emis += [controles.CODE_INTERROMPU, *config.REGLES_BLOQUANTES, *REGISTRE_SPEC]
    return list(dict.fromkeys(emis))


# --- Projets construits par l'interface publique ----------------------------------------------


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


@dataclass(frozen=True)
class Publie:
    """Un support publié : le texte rendu au modèle et la fiche."""

    texte: str
    fiche: dict[str, Any]


class Projet:
    def __init__(self, racine: Path, nom: str = "Avertissements 74") -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", csv_de(entete, lignes))

    def interroger(self, id_analyse: str, sql: str, description: str = "Analyse") -> Resultat:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte
        return resultat

    def meta(self, id_analyse: str) -> dict[str, Any]:
        chemin = self.dossier / "analyses" / f"{id_analyse}.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def codes(self, id_analyse: str) -> list[str]:
        return [a["code"] for a in self.meta(id_analyse).get("avertissements", [])]

    def ecrire_avertissements(self, id_analyse: str, avertissements: list[dict[str, str]]) -> None:
        chemin = self.dossier / "analyses" / f"{id_analyse}.json"
        meta = json.loads(chemin.read_text(encoding="utf-8"))
        meta["avertissements"] = avertissements
        chemin.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def composer(self, demande: dict[str, Any], classifieur: Any = None) -> "Publie":
        resultat = supports.composer(self.racine, self.id, demande, classifieur=classifieur)
        assert resultat.ok is True, resultat.texte
        assert resultat.fiche is not None
        return Publie(resultat.texte, resultat.fiche)

    def fiche_json(self, support: str, version: int = 1) -> Path:
        return self.dossier / "supports" / support / f"v{version}" / "fiche.json"

    def fiche(self, support: str, version: int = 1) -> dict[str, Any]:
        return json.loads(self.fiche_json(support, version).read_text(encoding="utf-8"))

    def preuves(self, support: str, version: int = 1) -> dict[str, Any]:
        return supports.lire_preuves(self.racine, self.id, support, version)

    def journal(self) -> list[dict[str, Any]]:
        chemin = self.dossier / "journal.jsonl"
        if not chemin.exists():
            return []
        lignes = chemin.read_text(encoding="utf-8").splitlines()
        return [json.loads(ligne) for ligne in lignes if ligne.strip()]


# Jointure qui démultiplie (spec 28) : `ventes.id` est unique, `livraisons.vente_id` ne l'est pas.
VILLES = [(1, "Paris", "IDF"), (2, "Lyon", "ARA"), (3, "Lille", "HDF")]
VENTES = [
    (i, 1 if i <= 6 else 2 if i <= 11 else 3, "Paris" if i <= 6 else "Lyon" if i <= 11 else "Lille",
     100 + i)
    for i in range(1, 16)
]  # fmt: skip
LIVRAISONS = [(i, vente, 5 + i) for i, vente in enumerate([1, 1, 2, 2, 3, 3, 4, 4, 5, 5], 1)]
RELATION = {
    "de": "ventes.ville_id",
    "vers": "villes.id",
    "cardinalite": "n-1",
    "statut": "confirmee",
}
SQL_DEMULTIPLIE = (
    "SELECT v.ville, sum(v.ca) AS ca FROM ventes v "
    "JOIN livraisons l ON l.vente_id = v.id GROUP BY v.ville"
)
LIGNE_DEMULTIPLIE = (
    "- la jointure ventes.id = livraisons.vente_id répète des lignes de ventes ; "
    "une somme de ventes.ca peut être gonflée"
)


@pytest.fixture
def jointure(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Jointure")
    p.deposer("villes", ("id", "nom", "region"), VILLES)
    p.deposer("ventes", ("id", "ville_id", "ville", "ca"), VENTES)
    p.deposer("livraisons", ("id", "vente_id", "poids"), LIVRAISONS)
    relations.definir_relations(p.racine, p.id, [RELATION])
    return p


# Projet à colonnes sensibles : 3 clients à Quimper (sous le seuil d'effectif), 7 à Brest.
LIGNE_MASQUE = "Valeurs masquées (colonne sensible). Agrège plutôt : count, sum, avg."
CLIENTS = [
    (f"client{i}@exemple.fr", "Quimper" if i < 3 else "Brest", 40000 + 1000 * i) for i in range(10)
]


@pytest.fixture
def sensible(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Clients")
    p.deposer("clients", ("email", "ville", "salaire"), CLIENTS)
    contrat = contrats.lire_contrat(p.racine, p.id, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in {"email", "salaire"}
    contrats.definir_contrat(p.racine, p.id, "clients", contrat)
    return p


# Projet du support : CA par ville (Paris 420, Lyon 310, Lille 180), deux analyses identiques.
VILLES_CA = [("Paris", 420), ("Lyon", 310), ("Lille", 180)]
SQL_VILLES = "SELECT ville, ca FROM ventes ORDER BY ca DESC"
SAINE = "ca-par-ville"
RESERVEE = "ca-joint"
DETAIL_JOINTURE = "la jointure ventes.id = livraisons.vente_id répète des lignes de ventes"
COMMENTAIRE_CHIFFRE = "Paris réalise 420 k€ contre 310 k€ pour Lyon."


@pytest.fixture
def villes(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Villes")
    p.deposer("ventes", ("ville", "ca"), VILLES_CA)
    for id_analyse in (SAINE, RESERVEE):
        p.interroger(id_analyse, SQL_VILLES, "CA par ville en k€")
        assert p.codes(id_analyse) == []  # précondition : rien avant l'écriture à la main
    return p


def diapo(
    analyse: str, titre: str, commentaire: str | None = None, annexe: bool | None = None
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "analyse": analyse,
        "titre": titre,
        "sous_titre": "CA en k€",
        "polarite": "HIGHER_IS_BETTER",
    }
    if commentaire is not None:
        d["commentaire"] = commentaire
    if annexe is not None:
        d["annexe"] = annexe
    return d


def demande(titre: str, *diapositives: dict[str, Any]) -> dict[str, Any]:
    return {
        "titre": titre,
        "sections": [{"titre": "Résultats", "diapositives": list(diapositives)}],
        "conclusion": ["Renforcer la prospection à Lyon."],
    }


def nombres(chiffres: list[Any]) -> list[str]:
    return [c if isinstance(c, str) else str(c.get("nombre")) for c in chiffres]


# --- Agent : un tour avec le faux modèle -------------------------------------------------------


def tour(faux_modele: Any, p: Projet, *appels: Any, reponse_finale: Any) -> dict[str, Any]:
    modele = faux_modele(*appels, reponse_finale)
    agent = build_agent(modele, racine=p.racine)
    return agent.invoke(
        {"messages": [{"role": "user", "content": "CA par ville, s'il te plaît."}], "projet": p.id}
    )


def messages_outil(sortie: dict[str, Any]) -> list[ToolMessage]:
    return [m for m in sortie["messages"] if isinstance(m, ToolMessage)]


# --- Registre ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("code", "attendue"), list(REGISTRE_SPEC.items()))
def test_chaque_code_du_tableau_a_la_classe_de_la_spec(code, attendue):
    # Bug attrapé : un code mal classé, par exemple `SAISONNALITE` en réserve (badge « À vérifier »
    # sur une simple information) ou `JOINTURE_DEMULTIPLIE` en hypothèse (vraie faute cachée).
    assert registre().classe(code) == attendue


@pytest.mark.parametrize("code", codes_emis())
def test_chaque_code_emis_a_une_classe_et_une_phrase_propre_sans_code_interne(code):
    # Bug attrapé : un contrôle ajouté sans entrée au registre (il tombe dans le cas par défaut),
    # ou une phrase qui recopie le code (`JOINTURE_DEMULTIPLIE : ...`) montrée à l'utilisateur.
    r = registre()
    phrase = r.phrase(code)

    assert r.classe(code) in CLASSES
    assert phrase.strip() != ""
    assert code not in phrase
    assert RE_CODE.search(phrase) is None, phrase
    assert phrase != r.phrase(CODE_INCONNU), code  # une phrase à lui, pas celle du défaut


@pytest.mark.parametrize("code", [CODE_INCONNU, "X", "MOYENNE_ANCIENNE"])
def test_un_code_inconnu_du_registre_vaut_hypothese(code):
    # Bug attrapé : un code d'une méta ancienne lève `KeyError` à la lecture, ou devient une réserve
    # (support « À vérifier » sans raison démontrée).
    assert registre().classe(code) == "hypothese"


def test_resultat_porte_avertissements_none_par_defaut():
    # Bug attrapé : champ obligatoire, qui casse chaque `Resultat(ok, texte)` des autres outils.
    assert vars(Resultat(True, "texte"))["avertissements"] is None


# --- interroger : artefact ---------------------------------------------------------------------


def test_une_jointure_qui_demultiplie_rend_une_reserve_dans_artifact_et_le_meme_texte(
    jointure, faux_modele, appel_outil, reponse
):
    # Bugs attrapés : artefact absent ou vide ; entrée sans phrase, sans détail ou mal classée ;
    # ordre ou nombre différent de la méta ; le bloc « À vérifier » retiré ou changé du texte que
    # lit le modèle (decision 0022 : le modèle voit tout, au caractère près).
    sortie = tour(
        faux_modele,
        jointure,
        appel_outil("interroger", {"sql": SQL_DEMULTIPLIE, "id": "joint", "description": "CA"}),
        reponse_finale=reponse("Voici."),
    )

    (message,) = messages_outil(sortie)
    assert message.status == "success"
    assert LIGNE_DEMULTIPLIE in str(message.content).split("\n")
    assert "demontre" not in str(message.content)
    entrees = message.artifact["avertissements"]
    assert [e["code"] for e in entrees] == jointure.codes("joint")
    (texte_meta,) = [
        a["texte"]
        for a in jointure.meta("joint")["avertissements"]
        if a["code"] == "JOINTURE_DEMULTIPLIE"
    ]
    (entree,) = [e for e in entrees if e["code"] == "JOINTURE_DEMULTIPLIE"]
    assert entree["classe"] == "demontre"
    assert entree["phrase"] == registre().phrase("JOINTURE_DEMULTIPLIE")
    assert entree["detail"] == texte_meta
    for e in entrees:
        assert set(e) == {"code", "classe", "phrase", "detail"}
        assert e["classe"] == registre().classe(e["code"])


def test_apercu_verrouille_garde_petit_effectif_dans_artifact_sans_detail(
    sensible, faux_modele, appel_outil, reponse
):
    # Bug attrapé : le détail de `PETIT_EFFECTIF` (qui cite « Quimper ») passe dans l'artefact d'un
    # aperçu verrouillé, ou le code disparaît de l'artefact avec sa ligne de l'aperçu.
    sql = "SELECT ville, avg(salaire) * 2 AS m, count(*) AS n FROM clients GROUP BY ville"
    sortie = tour(
        faux_modele,
        sensible,
        appel_outil("interroger", {"sql": sql, "id": "salaires", "description": "Salaires"}),
        reponse_finale=reponse("Voici."),
    )

    (message,) = messages_outil(sortie)
    assert message.status == "success", message.content
    assert LIGNE_MASQUE in str(message.content).split("\n")  # précondition : aperçu verrouillé
    assert "PETIT_EFFECTIF" in sensible.codes("salaires")  # précondition : le contrôle a parlé
    entrees = message.artifact["avertissements"]
    (petit,) = [e for e in entrees if e["code"] == "PETIT_EFFECTIF"]
    assert "detail" not in petit
    assert petit["classe"] == "hypothese"
    assert petit["phrase"] == registre().phrase("PETIT_EFFECTIF")
    assert "Quimper" not in json.dumps(message.artifact, ensure_ascii=False)


def test_un_refus_d_interroger_n_a_pas_d_artifact_alors_qu_une_reussite_en_a_un(
    jointure, faux_modele, appel_outil, reponse
):
    # Bug attrapé : un refus porte un artefact (vide ou d'une analyse précédente) que l'interface
    # afficherait comme réserve d'une requête qui n'a rien calculé.
    sortie = tour(
        faux_modele,
        jointure,
        appel_outil("interroger", {"sql": "SELECT * FROM inconnue", "id": "x", "description": "?"}),
        appel_outil("interroger", {"sql": SQL_DEMULTIPLIE, "id": "joint", "description": "CA"}),
        reponse_finale=reponse("Voici."),
    )

    refus, reussite = messages_outil(sortie)
    assert refus.status == "error"
    assert refus.artifact is None
    assert reussite.status == "success"
    assert [e["code"] for e in reussite.artifact["avertissements"]] == jointure.codes("joint")


def test_un_refus_de_requetes_interroger_laisse_avertissements_a_none(jointure):
    # Bug attrapé : un refus rend `[]` ou les avertissements d'une analyse précédente.
    jointure.interroger("joint", SQL_DEMULTIPLIE)

    refus = requetes.interroger(jointure.racine, jointure.id, "SELECT * FROM inconnue", "x", "?")

    assert refus.ok is False
    assert vars(refus)["avertissements"] is None


# --- Confiance à la publication ----------------------------------------------------------------


def test_un_ratio_de_sommes_par_mois_leve_une_hypothese_et_le_support_qui_le_cite_est_verifie(
    tmp_path, monkeypatch
):
    # Bug attrapé : `MOYENNE_SANS_EFFECTIF` (faux positif connu sur un ratio de sommes) passe le
    # support en « À vérifier », ce que les utilisateurs ont signalé.
    monkeypatch.setattr(config, "CONTROLES_STATISTIQUES", False)
    p = Projet(tmp_path / "donnees", "Panier")
    p.deposer(
        "commandes",
        ("mois", "ca", "commandes"),
        [("2026-01", 400, 10), ("2026-01", 200, 10), ("2026-02", 300, 10), ("2026-02", 300, 20)],
    )

    resultat = p.interroger(
        "panier", "SELECT mois, sum(ca) / sum(commandes) AS panier FROM commandes GROUP BY mois"
    )

    assert "MOYENNE_SANS_EFFECTIF" in p.codes("panier")  # précondition
    entrees = vars(resultat)["avertissements"]
    (entree,) = [e for e in entrees if e["code"] == "MOYENNE_SANS_EFFECTIF"]
    assert entree["classe"] == "hypothese"
    publie = p.composer(demande("Panier mensuel", diapo("panier", "Le panier moyen se tient")))
    assert not p.fiche(publie.fiche["support"]).get("sens")  # précondition : aucun constat de sens
    assert publie.fiche["confiance"] == "verifie"


def test_une_reserve_sur_une_diapositive_hors_annexe_donne_a_verifier(villes):
    # Bug attrapé : la réserve démontrée d'une analyse citée ne baisse plus la confiance.
    villes.ecrire_avertissements(
        RESERVEE, [{"code": "JOINTURE_DEMULTIPLIE", "texte": DETAIL_JOINTURE}]
    )

    publie = villes.composer(
        demande("Bilan joint", diapo(RESERVEE, "Paris mène les ventes", COMMENTAIRE_CHIFFRE))
    )

    assert publie.fiche["confiance"] == "a_verifier"


def test_la_meme_reserve_citee_en_annexe_seulement_donne_verifie(villes):
    # Bug attrapé : `_confiance` ignore `annexe` : une analyse reléguée en annexe fait passer tout le
    # support en « À vérifier ».
    villes.ecrire_avertissements(
        RESERVEE, [{"code": "JOINTURE_DEMULTIPLIE", "texte": DETAIL_JOINTURE}]
    )

    publie = villes.composer(
        demande(
            "Bilan annexe",
            diapo(SAINE, "Paris mène les ventes", COMMENTAIRE_CHIFFRE),
            diapo(RESERVEE, "Détail des ventes jointes", annexe=True),
        )
    )

    assert not villes.fiche(publie.fiche["support"]).get("sens")  # précondition
    assert publie.fiche["confiance"] == "verifie"


def test_saisonnalite_seule_donne_verifie_et_un_eclairage(villes):
    # Bug attrapé : une information neutre (même mois de l'an passé) passe le support en « À
    # vérifier », ou disparaît de la lecture au lieu de devenir un éclairage.
    texte = "même mois de l'an passé : 400"
    villes.ecrire_avertissements(RESERVEE, [{"code": "SAISONNALITE", "texte": texte}])

    publie = villes.composer(
        demande("Bilan saison", diapo(RESERVEE, "Paris mène les ventes", COMMENTAIRE_CHIFFRE))
    )

    assert not villes.fiche(publie.fiche["support"]).get("sens")  # précondition
    assert publie.fiche["confiance"] == "verifie"
    lues = villes.preuves(publie.fiche["support"])
    assert lues["reserves"] == []
    (eclairage,) = lues["eclairages"]
    assert eclairage["code"] == "SAISONNALITE"
    assert eclairage["phrase"] == registre().phrase("SAISONNALITE")
    assert eclairage.get("analyse") == RESERVEE
    assert eclairage.get("detail") == texte


# --- Sens du texte (spec 31) -------------------------------------------------------------------


@pytest.fixture
def baisse(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Sens")
    p.deposer("mensuel", ("mois", "ca"), [("2026-01", 420), ("2026-02", 400), ("2026-03", 388)])
    p.interroger("ca-baisse", "SELECT mois, ca FROM mensuel ORDER BY mois", "CA mensuel")
    return p


def test_un_constat_de_cause_seul_ne_donne_pas_a_verifier_et_se_lit_en_hypothese(baisse):
    # Bug attrapé : l'absence d'événement au journal (une hypothèse) passe le support en « À
    # vérifier » comme une contradiction mesurée.
    publie = baisse.composer(
        demande(
            "Bilan cause",
            diapo("ca-baisse", "Le CA recule au trimestre", "Le repli vient grâce à la météo."),
        )
    )

    support = publie.fiche["support"]
    assert [c["nature"] for c in baisse.fiche(support)["sens"]] == ["cause"]  # précondition
    assert publie.fiche["confiance"] == "verifie"
    assert [c["classe"] for c in baisse.preuves(support)["sens"]] == ["hypothese"]


def test_une_direction_contredite_donne_a_verifier_et_se_lit_demontree(baisse):
    # Bug attrapé : une contradiction mesurée sur la série (« progresse » sur une baisse) ne compte
    # plus comme réserve.
    publie = baisse.composer(
        demande("Bilan direction", diapo("ca-baisse", "Le CA progresse au trimestre"))
    )

    support = publie.fiche["support"]
    assert [c["nature"] for c in baisse.fiche(support)["sens"]] == ["direction"]  # précondition
    assert publie.fiche["confiance"] == "a_verifier"
    assert [c["classe"] for c in baisse.preuves(support)["sens"]] == ["demontre"]


class FauxClassifieurSens(Runnable[dict, ClassifierResponse]):
    """Répond `choix` à toute question `Choice` du sens, `noul` à toute `Noul`. Aucun réseau."""

    def __init__(self, choix: str = "hausse", confiance: float = 0.85, noul: float = 0.9) -> None:
        self.choix = choix
        self.confiance = confiance
        self.noul = noul

    @staticmethod
    def _champ(question: Any, nom: str) -> Any:
        return question.get(nom) if isinstance(question, dict) else getattr(question, nom, None)

    def _choice(self, question: Any) -> ChoiceAnswer:
        libelles = list(dict(self._champ(question, "criteria") or {}))
        cible = next(lib for lib in libelles if lib.lower() == self.choix)
        reste = (1 - 0.85) / max(len(libelles) - 1, 1)
        return ChoiceAnswer(
            type="choice",
            choice=cible,
            probabilities={lib: (0.85 if lib == cible else reste) for lib in libelles},
            confidence=self.confiance,
        )

    def invoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        reponses: dict[str, Any] = {}
        for id_question, question in dict(input.get("questions") or {}).items():
            if self._champ(question, "type") == "noul":
                reponses[id_question] = NoulAnswer(type="noul", noul=self.noul)
            elif self._champ(question, "type") == "choice":
                reponses[id_question] = self._choice(question)
        return ClassifierResponse(model="faux-jev", answers=reponses)

    async def ainvoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        return self.invoke(input, config, **kwargs)


def test_un_constat_origine_jev_est_une_hypothese_qui_ne_donne_pas_a_verifier(baisse, monkeypatch):
    # Bug attrapé : la phrase lue par un classifieur (une probabilité) compte comme contradiction
    # démontrée et passe le support en « À vérifier ».
    monkeypatch.setattr(config, "SENS_PAR_JEV", True, raising=False)
    monkeypatch.setattr(config, "SEUIL_CONFIANCE_SENS", 0.7, raising=False)

    publie = baisse.composer(
        demande("Bilan jev", diapo("ca-baisse", "Le CA marque le pas")),
        classifieur=FauxClassifieurSens(choix="hausse"),
    )

    support = publie.fiche["support"]
    constats = baisse.fiche(support)["sens"]
    assert [(c["nature"], c.get("origine")) for c in constats] == [("direction", "jev")]
    assert publie.fiche["confiance"] == "verifie"
    assert [c["classe"] for c in baisse.preuves(support)["sens"]] == ["hypothese"]


# --- Lecture des preuves -----------------------------------------------------------------------


def test_lire_preuves_rend_la_reserve_avec_sa_diapositive_et_ses_chiffres_sans_consigne(villes):
    # Bugs attrapés : réserve sans la diapositive qui la porte, ou sans les chiffres qu'elle touche ;
    # une consigne au modèle (`TITRE_SUJET`) montrée comme réserve ou éclairage ; une hypothèse
    # rangée parmi les réserves ; `classe` absente de la provenance.
    villes.ecrire_avertissements(
        RESERVEE,
        [
            {"code": "JOINTURE_DEMULTIPLIE", "texte": DETAIL_JOINTURE},
            {"code": "MOYENNE_DE_MOYENNES", "texte": "moyenne de moyennes"},
        ],
    )
    publie = villes.composer(
        demande(
            "Bilan lu",
            diapo(RESERVEE, "Ventes par ville", COMMENTAIRE_CHIFFRE),
            diapo(SAINE, "Lille ferme la marche", "Lille atteint 180 k€."),
        )
    )
    support = publie.fiche["support"]
    assert any(a.startswith("TITRE_SUJET") for a in villes.fiche(support)["avertissements"])

    lues = villes.preuves(support)

    (reserve,) = lues["reserves"]
    assert reserve["code"] == "JOINTURE_DEMULTIPLIE"
    assert reserve["phrase"] == registre().phrase("JOINTURE_DEMULTIPLIE")
    assert reserve["detail"] == DETAIL_JOINTURE
    assert reserve["analyse"] == RESERVEE
    assert [d["chemin"] for d in reserve["diapositives"]] == ["sections[0].diapositives[0]"]
    assert not reserve["diapositives"][0]["annexe"]
    assert {"420", "310"} <= set(nombres(reserve["chiffres"]))
    assert "180" not in nombres(reserve["chiffres"])
    assert lues["eclairages"] == []
    vus = json.dumps([lues["reserves"], lues["eclairages"]], ensure_ascii=False)
    assert "TITRE_SUJET" not in vus
    assert "MOYENNE_DE_MOYENNES" not in vus
    (analyse,) = [a for a in lues["provenance"]["analyses"] if a["id"] == RESERVEE]
    assert [a["classe"] for a in analyse["avertissements"]] == ["demontre", "hypothese"]


def test_une_fiche_publiee_avant_la_spec_se_lit_et_garde_sa_confiance(villes):
    # Bug attrapé : la lecture recalcule la confiance d'une version déjà publiée (hors périmètre),
    # ou échoue sur une fiche sans les champs de la spec.
    villes.ecrire_avertissements(
        RESERVEE, [{"code": "MOYENNE_DE_MOYENNES", "texte": "moyenne de moyennes"}]
    )
    publie = villes.composer(
        demande("Bilan ancien", diapo(RESERVEE, "Paris mène les ventes", COMMENTAIRE_CHIFFRE))
    )
    support = publie.fiche["support"]
    chemin = villes.fiche_json(support)
    fiche = json.loads(chemin.read_text(encoding="utf-8"))
    fiche["confiance"] = "a_verifier"  # ce qu'écrivait la règle d'avant la spec
    chemin.write_text(json.dumps(fiche, ensure_ascii=False), encoding="utf-8")

    lues = villes.preuves(support)

    assert lues["confiance"] == "a_verifier"
    assert lues["reserves"] == []
    assert lues["eclairages"] == []


def test_fiche_et_texte_de_composer_support_gardent_les_consignes(villes):
    # Bug attrapé : les consignes retirées de `fiche["avertissements"]` ou du texte de
    # `composer_support` : le modèle et la relecture (spec 52) ne les voient plus.
    publie = villes.composer(
        demande("Bilan consignes", diapo(SAINE, "Ventes par ville", COMMENTAIRE_CHIFFRE))
    )

    assert any(a.startswith("TITRE_SUJET") for a in publie.fiche["avertissements"])
    assert "TITRE_SUJET" in publie.texte
    fiche = villes.fiche(publie.fiche["support"])
    assert any(a.startswith("TITRE_SUJET") for a in fiche["avertissements"])


# --- Journal et relevé du tour -----------------------------------------------------------------


def test_l_evenement_requete_porte_les_classes_dans_l_ordre_des_codes(jointure):
    # Bug attrapé : `classes` absent, trié, ou décalé d'un code (l'ordre des codes n'est pas suivi).
    jointure.interroger("joint", SQL_DEMULTIPLIE)

    (evenement,) = [e for e in jointure.journal() if e["type"] == "requete"]
    details = evenement["details"]
    assert set(details) == {"analyse", "avertissements", "classes"}
    assert details["avertissements"] == jointure.codes("joint")
    assert details["classes"] == [registre().classe(c) for c in details["avertissements"]]
    assert len(set(details["classes"])) >= 2, details  # deux classes : l'ordre se voit


def test_le_releve_du_tour_porte_code_classe_et_phrase_pour_interroger(
    jointure, faux_modele, appel_outil, reponse
):
    # Bug attrapé : le relevé garde la liste de codes, ou y met le détail (texte des données).
    sortie = tour(
        faux_modele,
        jointure,
        appel_outil("interroger", {"sql": SQL_DEMULTIPLIE, "id": "joint", "description": "CA"}),
        reponse_finale=reponse("Voici."),
    )

    (outil,) = sortie["detail_du_tour"]["appels"]["outils"]
    attendus = [
        {"code": c, "classe": registre().classe(c), "phrase": registre().phrase(c)}
        for c in jointure.codes("joint")
    ]
    assert outil["avertissements"] == attendus
    assert any(a["code"] == "JOINTURE_DEMULTIPLIE" for a in attendus)
