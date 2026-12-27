"""Spec 78, seconde passe : chiffre héros (contrat et mesure), Jev (modalités et analyses),
encadrés masqués dans la fiche, comparaison (composition résolue), écart entre encadrés,
mise en avant par le premier encadré, bornes des points, synthèse et demandes du tour.

Spec 85 : le gabarit vient de la table du moteur, et le héros de Jev (actif, classifieur
injecté) ; un `gabarit` ou une `composition` envoyés sont ignorés. Un héros impossible ne
refuse plus le support : la diapositive est publiée en preuve, sans question à Jev."""

import copy
import csv
import io
import json
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_typesafe import ChoiceAnswer, ClassifierResponse
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, contrats, decisions, journal, projets, requetes, supports
from constat.graph import build_agent

D0 = "sections[0].diapositives[0]"
D1 = "sections[0].diapositives[1]"
COLONNES = ("zone_qzx", "ville_qzx", "mois_qzx", "montant_qzx", "taux_qzx", "marge_qzx")
CELLULES = (
    "Nordqx",
    "Sudqx",
    "Estqx",
    "Vaqx",
    "2026-01",
    "2026-04",
    "3200",
    "1748",
    "2089",
    "7295",
)
LIGNES: list[tuple[str, str, str, int, float, int]] = [
    ("Nordqx", "Vaqx", "2026-01", 410, 10, 40),
    ("Nordqx", "Vaqx", "2026-02", 436, 10.5, 41),
    ("Nordqx", "Vaqx", "2026-03", 385, 11, 42),
    ("Nordqx", "Vaqx", "2026-04", 476, 11.5, 43),
    ("Nordqx", "Vbqx", "2026-01", 362, 11, 43),
    ("Nordqx", "Vbqx", "2026-02", 388, 11.5, 44),
    ("Nordqx", "Vbqx", "2026-03", 326, 12, 45),
    ("Nordqx", "Vbqx", "2026-04", 417, 12.5, 46),
    ("Sudqx", "Vcqx", "2026-01", 308, 12, 46),
    ("Sudqx", "Vcqx", "2026-02", 334, 12.5, 47),
    ("Sudqx", "Vcqx", "2026-03", 283, 13, 48),
    ("Sudqx", "Vcqx", "2026-04", 363, 13.5, 49),
    ("Sudqx", "Vdqx", "2026-01", 275, 13, 49),
    ("Sudqx", "Vdqx", "2026-02", 290, 13.5, 50),
    ("Sudqx", "Vdqx", "2026-03", 239, 14, 51),
    ("Sudqx", "Vdqx", "2026-04", 330, 14.5, 52),
    ("Estqx", "Veqx", "2026-01", 221, 14, 52),
    ("Estqx", "Veqx", "2026-02", 247, 14.5, 53),
    ("Estqx", "Veqx", "2026-03", 185, 15, 54),
    ("Estqx", "Veqx", "2026-04", 276, 15.5, 55),
    ("Estqx", "Vfqx", "2026-01", 172, 15, 55),
    ("Estqx", "Vfqx", "2026-02", 198, 15.5, 56),
    ("Estqx", "Vfqx", "2026-03", 147, 16, 57),
    ("Estqx", "Vfqx", "2026-04", 227, 16.5, 58),
]
ANALYSES = {
    "par-zone": "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC",
    "par-ville": "SELECT ville_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC",
    "taux-par-zone": "SELECT zone_qzx, avg(taux_qzx) AS taux_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    "marge-par-zone": "SELECT zone_qzx, sum(marge_qzx) AS marge_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    "mensuel": "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    "mensuel-nord": (
        "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "WHERE zone_qzx = 'Nordqx' GROUP BY 1 ORDER BY 1"
    ),
    "taux-mensuel": "SELECT mois_qzx, avg(taux_qzx) AS taux_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    "total": "SELECT sum(montant_qzx) AS montant_qzx FROM ventes",
    "zone-mois": (
        "SELECT zone_qzx, mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "GROUP BY 1, 2 ORDER BY 1, 2"
    ),
}


class Projet:
    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(COLONNES)
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, "ventes.csv", f.getvalue().encode("utf-8"))

    def sensible(self, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            if colonne["nom"] in noms:
                colonne["sensible"] = True
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def interroger(self, id_analyse: str, sql: str) -> None:
        resultat = requetes.interroger(
            self.racine, self.id, sql, id_analyse, f"Analyse {id_analyse}"
        )
        assert resultat.ok, resultat.texte

    def composer(self, demande: dict[str, Any], **options: Any) -> Any:
        return supports.composer(self.racine, self.id, copy.deepcopy(demande), **options)

    def publier(self, demande: dict[str, Any], **options: Any) -> dict[str, Any]:
        resultat = self.composer(demande, **options)
        assert resultat.ok is True, resultat.texte
        assert resultat.fiche is not None
        return resultat.fiche

    def version(self, support: str, n: int) -> Path:
        return self.dossier / "supports" / support / f"v{n}"

    def brut(self, fiche: dict[str, Any], nom: str) -> str:
        return (self.version(fiche["support"], fiche["version"]) / nom).read_text(encoding="utf-8")

    def json_de(self, fiche: dict[str, Any], nom: str) -> dict[str, Any]:
        return json.loads(self.brut(fiche, nom))

    def lire(self, fiche: dict[str, Any]) -> dict[str, Any]:
        return supports.lire_support(self.racine, self.id, fiche["support"], fiche["version"])[
            "support"
        ]


def construire(racine: Path) -> Projet:
    p = Projet(racine)
    p.deposer(LIGNES)
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    return p


def copie(source: Projet, tmp_path: Path) -> Projet:
    racine = tmp_path / "donnees"
    shutil.copytree(source.racine, racine)
    return Projet(racine, id_projet=source.id)


def diapositive(analyse: str | list[str] | None, titre: str = "Les ventes changent", **champs: Any):
    if analyse is None:
        source: dict[str, Any] = {}
    elif isinstance(analyse, list):
        source = {"analyses": analyse}
    else:
        source = {"analyse": analyse}
    return {**source, "titre": titre, "polarite": "HIGHER_IS_BETTER", **champs}


def demande_de(*diapositives: dict[str, Any], titre: str = "Bilan des zones") -> dict[str, Any]:
    return {
        "titre": titre,
        "sections": [{"titre": "Activité", "diapositives": list(diapositives)}],
        "conclusion": ["Suivre les ventes"],
    }


def encadre(colonne: str = "montant_qzx", ligne: int = 1, analyse: str | None = None):
    sortie: dict[str, Any] = {"colonne": colonne, "ligne": ligne}
    if analyse is not None:
        sortie["analyse"] = analyse
    return sortie


def par_chemin(support: dict[str, Any], chemin: str) -> dict[str, Any]:
    (d,) = [d for d in support["diapositives"] if d.get("chemin") == chemin]
    return d


def gabarit_de(p: "Projet", fiche: dict[str, Any], chemin: str = D0) -> str:
    return par_chemin(p.json_de(fiche, "support.json"), chemin).get("gabarit", "preuve")


def jev_heros(monkeypatch: pytest.MonkeyPatch, confiance: float = 0.95) -> "ClassifieurGabarit":
    """Spec 85 : Jev actif, qui choisit le héros partout où la table le propose."""
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    return ClassifieurGabarit("chiffre_heros", confiance)


class ClassifieurGabarit(Runnable[dict, ClassifierResponse]):
    def __init__(self, gabarit: str = "chiffre_heros", confiance: float = 0.8) -> None:
        self.gabarit = gabarit
        self.confiance = confiance
        self.requetes: list[dict[str, Any]] = []

    @property
    def appels(self) -> int:
        return len(self.requetes)

    @staticmethod
    def options(question: Any) -> list[str]:
        criteres = question.get("criteria") if isinstance(question, dict) else question.criteria
        return list(dict(criteres or {}))

    @classmethod
    def est_gabarit(cls, question: Any) -> bool:
        options = cls.options(question)
        return bool(options) and set(options) <= {
            "synthese",
            "chiffre_heros",
            "preuve",
            "comparaison",
            "recommandation",
        }

    def questions_gabarit(self) -> list[Any]:
        return [
            q for r in self.requetes for q in dict(r["questions"]).values() if self.est_gabarit(q)
        ]

    def invoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        self.requetes.append(input)
        reponses: dict[str, Any] = {}
        for id_question, question in dict(input["questions"]).items():
            options = self.options(question)
            assert options
            choix = self.gabarit if self.gabarit in options else options[0]
            reste = (1 - self.confiance) / max(len(options) - 1, 1)
            reponses[id_question] = ChoiceAnswer(
                type="choice",
                choice=choix,
                probabilities={o: self.confiance if o == choix else reste for o in options},
                confidence=self.confiance,
            )
        return ClassifierResponse(model="faux-jev-78-cor", answers=reponses)

    async def ainvoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        return self.invoke(input, config, **kwargs)


def texte_de(valeur: Any) -> str:
    def defaut(objet: Any) -> Any:
        return objet.model_dump() if hasattr(objet, "model_dump") else str(objet)

    return json.dumps(valeur, default=defaut, ensure_ascii=False)


@pytest.fixture(scope="module")
def base_cor(tmp_path_factory: pytest.TempPathFactory) -> Projet:
    return construire(tmp_path_factory.mktemp("cor78") / "donnees")


@pytest.fixture
def p(base_cor: Projet, tmp_path: Path) -> Projet:
    return copie(base_cor, tmp_path)


@pytest.fixture(scope="module")
def sensible_cor(tmp_path_factory: pytest.TempPathFactory) -> Projet:
    p = construire(tmp_path_factory.mktemp("sensible78cor") / "donnees")
    p.sensible("ville_qzx", "marge_qzx")
    p.interroger(
        "marge-sensible",
        "SELECT zone_qzx, sum(marge_qzx) AS marge_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    )
    p.interroger(
        "ville-verrouillee",
        "SELECT upper(ville_qzx) AS v, sum(montant_qzx) AS montant_qzx FROM ventes "
        "GROUP BY 1 ORDER BY 1",
    )
    return p


@pytest.fixture
def ps(sensible_cor: Projet, tmp_path: Path) -> Projet:
    return copie(sensible_cor, tmp_path / "sensible")


def test_heros_choisit_la_mesure_demandee_et_ignore_une_colonne_sensible(
    p: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    p.interroger(
        "taux-montant",
        "SELECT mois_qzx, avg(taux_qzx) AS taux_qzx, sum(montant_qzx) AS montant_qzx "
        "FROM ventes GROUP BY 1 ORDER BY 1",
    )
    fiche = p.publier(
        demande_de(diapositive("taux-montant", titre="Le montant remonte", mesure="montant_qzx")),
        classifieur=jev_heros(monkeypatch),
    )
    ecrit = par_chemin(p.json_de(fiche, "support.json"), D0)
    assert ecrit["heros"]["colonne"] == "montant_qzx"
    assert par_chemin(p.lire(fiche), D0)["heros"]["valeur"] == 2089


def test_heros_impossible_sur_deux_dimensions_publie_une_preuve_sans_question_a_jev(
    p: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    jev = jev_heros(monkeypatch)
    fiche = p.publier(
        demande_de(diapositive("zone-mois", titre="Le montant remonte", gabarit="chiffre_heros")),
        classifieur=jev,
    )
    assert gabarit_de(p, fiche) == "preuve"
    assert jev.questions_gabarit() == []


def test_heros_impossible_sur_une_mesure_sensible_publie_une_preuve(
    ps: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    ps.interroger("total-marge", "SELECT sum(marge_qzx) AS marge_qzx FROM ventes")
    jev = jev_heros(monkeypatch)
    fiche = ps.publier(
        demande_de(diapositive("total-marge", titre="La marge tient")), classifieur=jev
    )
    assert gabarit_de(ps, fiche) == "preuve"
    assert jev.questions_gabarit() == []


def test_heros_se_lit_masque_apres_sensibilite(p: Projet, monkeypatch: pytest.MonkeyPatch) -> None:
    p.interroger("total2", "SELECT sum(montant_qzx) AS montant_qzx FROM ventes")
    fiche = p.publier(
        demande_de(
            diapositive("total2", titre="Le total tient"),
            diapositive("mensuel", titre="Le mois remonte"),
        ),
        classifieur=jev_heros(monkeypatch),
    )
    assert par_chemin(p.lire(fiche), D0)["heros"]["valeur"] == 7295
    p.sensible("montant_qzx")
    lus = p.lire(fiche)
    assert par_chemin(lus, D0)["heros"]["valeur"] is None
    assert par_chemin(lus, D1)["heros"]["valeur"] is None
    brut = json.dumps(lus, ensure_ascii=False)
    assert "7295" not in brut and "2089" not in brut


def test_jev_gabarit_masque_les_modalites_de_toutes_les_analyses(
    p: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Spec 85 : Jev ne départage plus qu'héros ou preuve (une analyse, sans encadré) ; une
    # diapositive à deux analyses est tranchée par la table, sans question.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    deux_analyses = demande_de(
        diapositive("mensuel", titre="Nordqx porte la hausse"),
        diapositive(["mensuel", "zone-mois"], titre="Nordqx porte la hausse"),
        diapositive("par-zone", titre="Les zones changent"),
    )
    jev = ClassifieurGabarit("preuve", 0.8)
    p.publier(deux_analyses, classifieur=jev)
    assert len(jev.questions_gabarit()) == 1
    texte = texte_de(jev.requetes)
    assert "Nordqx" not in texte
    for interdit in (*CELLULES, "zone_qzx", "mois_qzx", "montant_qzx"):
        assert interdit not in texte, interdit

    p.sensible("zone_qzx")
    jev2 = ClassifieurGabarit("preuve", 0.8)
    p.composer(deux_analyses, classifieur=jev2)
    assert jev2.appels == 0


def test_preuve_encadre_masque_ne_laisse_pas_la_valeur_dans_la_fiche_apres_edition(
    p: Projet,
) -> None:
    fiche = p.publier(
        demande_de(diapositive("par-zone", titre="Nordqx mène", encadres=[encadre()]))
    )
    p.sensible("montant_qzx")
    suivante = supports.modifier_textes(
        p.racine,
        p.id,
        fiche["support"],
        fiche["version"],
        [{"chemin": "conclusion[0]", "texte": "Suivre Estqx"}],
    )
    assert "3200" not in p.brut(suivante, "fiche.json")


def test_comparaison_exige_la_meme_composition_resolue(p: Projet) -> None:
    barres_et_courbe = p.publier(
        demande_de(diapositive(["par-zone", "mensuel"], gabarit="comparaison"))
    )
    assert gabarit_de(p, barres_et_courbe) == "preuve"

    fiche = p.publier(
        demande_de(
            diapositive(["mensuel", "mensuel-nord"]),
            diapositive("total", titre="Le total tient"),
        )
    )
    lu = par_chemin(p.lire(fiche), D0)
    assert lu["gabarit"] == "comparaison"
    assert [g["composition"] for g in lu["graphiques"]] == ["courbe", "courbe"]
    assert lu["echelle"]["min"] <= 711 and lu["echelle"]["max"] >= 2089


def test_ecart_entre_deux_encadres_calcule_a_la_lecture_et_mise_en_avant_encadre(
    p: Projet,
) -> None:
    fiche = p.publier(
        demande_de(
            diapositive(
                "par-zone",
                titre="Deux actions pour le réseau",
                gabarit="recommandation",
                points=["Renforcer Sudqx", "Relancer Estqx"],
                encadres=[encadre(ligne=1), encadre(ligne=3)],
            )
        )
    )
    ecrit = par_chemin(p.json_de(fiche, "support.json"), D0)
    assert "ecart_encadres" not in ecrit
    lu = par_chemin(p.lire(fiche), D0)
    assert lu["ecart_encadres"]["valeur"] == 1527
    assert lu["ecart_encadres"]["analyse"] == "par-zone"

    fiche2 = p.publier(
        demande_de(diapositive("par-zone", titre="Les zones changent", encadres=[encadre(ligne=2)]))
    )
    graphique = par_chemin(p.json_de(fiche2, "support.json"), D0)["graphiques"][0]
    assert graphique["mise_en_avant"] == "Sudqx"


def test_points_bornes(p: Projet) -> None:
    # Spec 85 : la synthèse peut citer des analyses montrées nulle part ailleurs (test_spec_85).
    resultat = p.composer(
        demande_de(diapositive("par-zone", titre="Nordqx mène", points=["a", "b", "c", "d", "e"]))
    )
    assert resultat.ok is False
    assert f"{D0}.points" in resultat.texte


def test_repetition_demandee_reconnait_vendeur_et_journal_garde_les_nouvelles_decisions() -> None:
    assert decisions._repetition_dans_message("une diapositive par vendeur")
    assert decisions._repetition_dans_message("fais une diapositive par région")
    assert not decisions._repetition_dans_message("par hasard")
    assert not decisions._repetition_dans_message("une diapositive par exemple")
    assert {"gabarit", "composition_demandee", "repetition_demandee"} <= set(journal.DECISIONS_JEV)


def test_heros_sur_une_mesure_demandee_sensible_ou_inconnue_n_est_pas_publie(
    p: Projet, ps: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Spec 85 : pas de refus pour la forme ; le héros n'est pas proposé, la preuve est publiée,
    # sans héros sur une autre mesure à la place.
    ps.interroger(
        "marge-montant",
        "SELECT mois_qzx, sum(marge_qzx) AS marge_qzx, sum(montant_qzx) AS montant_qzx "
        "FROM ventes GROUP BY 1 ORDER BY 1",
    )
    sensible = ps.publier(
        demande_de(diapositive("marge-montant", titre="La marge remonte", mesure="marge_qzx")),
        classifieur=jev_heros(monkeypatch),
    )
    assert gabarit_de(ps, sensible) == "preuve"
    p.interroger(
        "taux-montant",
        "SELECT mois_qzx, avg(taux_qzx) AS taux_qzx, sum(montant_qzx) AS montant_qzx "
        "FROM ventes GROUP BY 1 ORDER BY 1",
    )
    inconnue = p.publier(
        demande_de(diapositive("taux-montant", titre="La marge remonte", mesure="marge brute")),
        classifieur=jev_heros(monkeypatch),
    )
    assert gabarit_de(p, inconnue) == "preuve"


def test_heros_sur_une_periode_sensible_n_est_pas_publie(
    ps: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    ps.interroger(
        "mensuel-s",
        "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    )
    ps.sensible("mois_qzx")
    fiche = ps.publier(
        demande_de(diapositive("mensuel-s", titre="Le montant remonte")),
        classifieur=jev_heros(monkeypatch),
    )
    assert gabarit_de(ps, fiche) == "preuve"


def test_encadres_sans_zone_retires_et_dits(p: Projet) -> None:
    # Spec 85 (amendement) : un encadré sur deux analyses n'est plus refusé ; il est retiré, la
    # diapositive est publiée sans encadré et le retour le dit.
    deux = p.composer(
        demande_de(
            diapositive(
                ["mensuel", "mensuel-nord"],
                titre="Le mois remonte",
                encadres=[encadre(ligne=1, analyse="mensuel")],
            )
        )
    )
    assert deux.ok, deux.texte
    assert f"ENCADRES_RETIRES : {D0}.encadres : 1 encadré retiré" in deux.texte
    d = par_chemin(p.json_de(deux.fiche, "support.json"), D0)
    assert not d.get("encadres")
    # Spec 85 : un héros nommé avec un encadré n'est plus refusé ; la table publie une preuve à
    # encadré. Les petits multiples ne se demandent plus au modèle (cas retiré).
    hero = p.publier(
        demande_de(
            diapositive(
                "mensuel",
                titre="Le mois remonte",
                gabarit="chiffre_heros",
                encadres=[encadre(ligne=1)],
            )
        )
    )
    d = par_chemin(p.json_de(hero, "support.json"), D0)
    assert (d.get("gabarit", "preuve"), d["disposition"]) == ("preuve", "graphique_encadres")


def test_synthese_ne_declenche_pas_analyse_en_double(p: Projet) -> None:
    fiche = p.publier(
        demande_de(
            diapositive("par-zone", titre="Nordqx mène"),
            diapositive("mensuel", titre="Le mois remonte"),
            diapositive("total", titre="Le total tient"),
        )
        | {
            "synthese": {
                "encadres": [
                    encadre(analyse="par-zone", ligne=1),
                    encadre(analyse="mensuel", ligne=4),
                    encadre(analyse="total", ligne=1),
                ],
                "points": ["Nordqx mène le réseau", "Le dernier mois remonte"],
            }
        }
    )
    assert not [a for a in fiche["avertissements"] if a.startswith("ANALYSE_EN_DOUBLE")]


@pytest.mark.parametrize(
    "lignes", [(1, 4), (4, 1)], ids=["ancien-puis-recent", "recent-puis-ancien"]
)
def test_l_ecart_entre_deux_periodes_va_de_l_ancienne_a_la_recente(
    p: Projet, lignes: tuple[int, int]
) -> None:
    # Bug attrapé : janvier puis mai, en hausse, annotés « ▼ -52 469 » (premier moins second).
    fiche = p.publier(
        demande_de(
            diapositive(
                "mensuel",
                titre="Le dernier mois remonte",
                encadres=[encadre(ligne=ligne) for ligne in lignes],
            )
        )
    )
    lu = par_chemin(p.lire(fiche), D0)
    par_ligne = {e["ligne"]: e["valeur"] for e in lu["encadres"]}

    assert par_ligne[1] != par_ligne[4]
    assert lu["ecart_encadres"]["valeur"] == par_ligne[4] - par_ligne[1]


def test_unite_lue_du_contrat_ou_du_nom_eur_pour_encadres_heros_et_ecart(
    p: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    p.interroger(
        "ca-eur",
        "SELECT zone_qzx, sum(montant_qzx) AS ca_eur FROM ventes GROUP BY 1 ORDER BY 2 DESC",
    )
    p.interroger(
        "mensuel-eur",
        "SELECT mois_qzx, sum(montant_qzx) AS montant_eur FROM ventes GROUP BY 1 ORDER BY 1",
    )
    fiche = p.publier(
        demande_de(
            diapositive(
                "ca-eur",
                titre="Nordqx mène",
                encadres=[
                    encadre(colonne="ca_eur", ligne=1),
                    encadre(colonne="ca_eur", ligne=3),
                ],
            ),
            diapositive("mensuel-eur", titre="Le mois remonte"),
        ),
        classifieur=jev_heros(monkeypatch),
    )
    lu = par_chemin(p.lire(fiche), D0)
    assert [e["unite"] for e in lu["encadres"]] == ["€", "€"]
    assert lu["ecart_encadres"]["unite"] == "€"
    assert lu["ecart_encadres"]["valeur"] == 1527
    assert par_chemin(p.lire(fiche), D1)["heros"]["unite"] == "€"


def test_jev_recoit_les_modalites_des_sources_meme_filtrees(
    p: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    jev = ClassifieurGabarit("preuve", 0.8)
    p.publier(
        demande_de(diapositive("mensuel-nord", titre="Nordqx porte la hausse")),
        classifieur=jev,
    )
    assert jev.questions_gabarit()
    assert "Nordqx" not in texte_de(jev.requetes)


def test_comparaison_jev_composition_une_seule_question_commune(
    p: Projet, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)
    jev = ClassifieurGabarit("preuve", 0.9)
    fiche = p.publier(
        demande_de(
            diapositive(["mensuel", "mensuel-nord"], titre="Le mois remonte", gabarit="comparaison")
        ),
        classifieur=jev,
    )
    compositions = [
        q
        for r in jev.requetes
        for q in dict(r["questions"]).values()
        if set(jev.options(q)) <= set(decisions.CRITERES_COMPOSITION)
    ]
    assert len(compositions) == 1
    graphiques = par_chemin(p.json_de(fiche, "support.json"), D0)["graphiques"]
    assert graphiques[0]["composition"] == graphiques[1]["composition"]


def test_echelle_commune_des_compositions_empilees_suit_les_totaux(p: Projet) -> None:
    p.interroger(
        "ville-mois",
        "SELECT ville_qzx, mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "WHERE zone_qzx <> 'Estqx' GROUP BY 1, 2 ORDER BY 1, 2",
    )
    publiee = p.publier(
        demande_de(diapositive(["zone-mois", "ville-mois"], titre="Les ventes changent"))
    )
    for composition in ("aire", "barres_empilees"):
        # Spec 85 : la forme se choisit par l'utilisateur, graphique par graphique.
        support = publiee["support"]
        supports.changer_composition(p.racine, p.id, support, f"{D0}.graphiques[0]", composition)
        fiche = supports.changer_composition(
            p.racine, p.id, support, f"{D0}.graphiques[1]", composition
        )
        lu = par_chemin(p.lire(fiche), D0)
        assert lu["gabarit"] == "comparaison"
        assert [g["composition"] for g in lu["graphiques"]] == [composition, composition]
        max_single = 0
        max_stacked = 0
        for graphique in lu["graphiques"]:
            listes = [
                s["valeurs"]
                for s in graphique["donnees"].get("series") or []
                if isinstance(s, dict)
            ]
            for valeurs in listes:
                max_single = max(max_single, max((v or 0) for v in valeurs))
            longueur = max((len(v) for v in listes), default=0)
            for rang in range(longueur):
                total = sum(
                    v or 0 for valeurs in listes if rang < len(valeurs) for v in [valeurs[rang]]
                )
                max_stacked = max(max_stacked, total)
        assert max_stacked > max_single
        assert lu["echelle"]["max"] >= max_stacked


def test_verbes_de_constat_et_titres_sans_titre_sujet(p: Projet) -> None:
    from constat import sens

    for titre in (
        "Paris devance Lyon",
        "Le magasin porte l'essentiel du CA",
        "Le Nord tient ses ventes",
        "Nordqx mène le réseau",
        "Nordqx domine le Sud",
        "Le Nord dépasse le Sud",
        "Avril culmine à 2089",
        "Nordqx distance le Sud",
        "Le Nord creuse l'écart",
        "Le Nord pèse lourd",
        "Nordqx concentre les ventes",
        "Le Nord représente le tiers",
        "Le Nord reste devant",
        "Le Sud recule",
        "Le Nord progresse",
        "Avril accélère",
        "Le Sud ralentit",
        "Avril rebondit",
        "Le Sud chute",
        "Paris en tête",
    ):
        assert sens.porte_un_constat(titre), titre
    fiche = p.publier(
        demande_de(
            diapositive("par-zone", titre="Paris en tête"),
            diapositive("par-zone", titre="Le magasin porte l'essentiel du CA"),
        )
    )
    assert not [a for a in fiche["avertissements"] if a.startswith("TITRE_SUJET")]


# --- Forme demandée et gabarit de Jev (evals 63 et 76 après la spec 78, repris par la spec 85) --


def test_une_courbe_demandee_par_l_utilisateur_n_est_pas_remplacee_par_un_heros_de_jev(
    p: Projet, monkeypatch: pytest.MonkeyPatch, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé (evals des specs 63 et 76 tombées à 0 sur 5 après la spec 78) : l'utilisateur
    # demande une courbe du CA par mois ; Jev, actif, choisit le héros (sans graphique) et la
    # courbe disparaît du support publié. Spec 85 : la forme vient des mots de l'utilisateur.
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", False, raising=False)  # garde hors sujet
    jev = jev_heros(monkeypatch)
    args = demande_de(diapositive("mensuel", titre="Le montant remonte"))
    for diapo in args["sections"][0]["diapositives"]:
        diapo.pop("polarite")  # spec 85 : retirée du schéma de `composer_support`
    modele = faux_modele(appel_outil("composer_support", args), AIMessage(content="Fait."))
    agent = build_agent(modele, InMemorySaver(), racine=p.racine, classifieur=jev)
    demande = "Une courbe du CA par mois, dans un support."

    resultat = agent.invoke(
        {"messages": [HumanMessage(content=demande)], "projet": p.id},
        {"configurable": {"thread_id": "fil-78-courbe"}},
    )

    (retour,) = [
        m
        for m in resultat["messages"]
        if isinstance(m, ToolMessage) and m.name == "composer_support"
    ]
    assert retour.status == "success", retour.content
    (version,) = list((p.dossier / "supports").glob("*/v*/support.json"))
    d = par_chemin(json.loads(version.read_text(encoding="utf-8")), D0)
    assert d.get("gabarit", "preuve") == "preuve"
    assert [g["composition"] for g in d["graphiques"]] == ["courbe"]
