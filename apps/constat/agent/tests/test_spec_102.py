"""Spec 102 (deux refus à tort) : la période couverte par une analyse montrée, et un champ hors
schéma envoyé par le modèle.

Par `supports.composer`, l'outil `composer_support` (faux modèle), `edition.publier` et
`automatisations.rejouer`. Ni réseau ni clé.

Formes que ces tests fixent :
- Preuves : `{etat: "exempte", raison: "période de <analyse>"}` ;
- une ligne `CHAMPS_INCONNUS` du retour de l'outil porte le chemin de chaque champ retiré.

La diapositive de départ montre `total`, une seule ligne : aucun petit entier n'y est un rang.
"""

import copy
import csv
import io
import json
import shutil
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from constat import automatisations, contrats, edition, projets, requetes, supports
from constat.graph import build_agent

SUPPORT = "bilan"
D0 = "sections[0].diapositives[0]"
D1 = "sections[0].diapositives[1]"
COMMENTAIRE = f"{D0}.commentaire"

COLONNES = ("mois_qzx", "montant_qzx")
JOURNAL = ("jour_qzx", "visites_qzx")
ANALYSES = {
    "total": "SELECT sum(montant_qzx) AS montant_qzx FROM ventes",
    # Un premier du mois par ligne : une forme « jour », mais 30 mois et non 30 jours.
    "mensuel": "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    "avec-trou": (
        "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "WHERE mois_qzx <> '2023-06-01' GROUP BY 1 ORDER BY 1"
    ),
    "quotidien": "SELECT jour_qzx, visites_qzx FROM visites ORDER BY 1",
    "constante": (
        "SELECT '2023-' || lpad(CAST(range + 1 AS VARCHAR), 2, '0') AS mois_qzx, "
        "range + 500 AS montant_qzx FROM range(12)"
    ),
}


def _mois(n: int) -> list[tuple[str, int]]:
    """`n` mois à partir de janvier 2023, montants de quatre chiffres, sans rapport avec `n`."""
    return [(f"{2023 + k // 12}-{k % 12 + 1:02d}-01", 4100 + 7 * k) for k in range(n)]


class Projet102:
    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, colonnes: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(colonnes)
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", f.getvalue().encode("utf-8"))

    def interroger(self, id_analyse: str, sql: str) -> None:
        resultat = requetes.interroger(
            self.racine, self.id, sql, id_analyse, f"Analyse {id_analyse}"
        )
        assert resultat.ok, resultat.texte

    def composer(self, demande: dict[str, Any], **options: Any) -> Any:
        return supports.composer(self.racine, self.id, copy.deepcopy(demande), **options)

    def publier(self, demande: dict[str, Any], **options: Any) -> None:
        resultat = self.composer(demande, **options)
        assert resultat.ok is True, resultat.texte

    def versions(self) -> list[str]:
        return sorted(v.name for v in (self.dossier / "supports").glob("*/v*"))

    def nombres(self, chemin: str, version: int = 1) -> list[dict[str, Any]]:
        lues = supports.lire_preuves(self.racine, self.id, SUPPORT, version)["preuves"]
        return [n for e in lues if e["chemin"] == chemin for n in e["nombres"]]

    def ecrits(self) -> str:
        """Tout ce que les versions publiées portent, en texte."""
        fichiers = (self.dossier / "supports").rglob("*.json")
        return "\n".join(f.read_text(encoding="utf-8") for f in fichiers)


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> Projet102:
    p = Projet102(tmp_path_factory.mktemp("base102") / "donnees")
    p.deposer("ventes", COLONNES, _mois(30))
    debut = date(2024, 3, 1)
    p.deposer(
        "visites",
        JOURNAL,
        [((debut + timedelta(days=k)).isoformat(), 5100 + 3 * k) for k in range(45)],
    )
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    return p


@pytest.fixture
def p(base_figee: Projet102, tmp_path: Path) -> Projet102:
    racine = tmp_path / "donnees"
    shutil.copytree(base_figee.racine, racine)
    return Projet102(racine, id_projet=base_figee.id)


def diapositive(analyse: str, titre: str = "Les ventes changent", **champs: Any) -> dict[str, Any]:
    return {"analyse": analyse, "titre": titre, **champs}


def demande_de(*diapositives: dict[str, Any], **support: Any) -> dict[str, Any]:
    return {
        "titre": "Bilan",
        "sections": [{"titre": "Activité", "diapositives": list(diapositives)}],
        "conclusion": ["Suivre les ventes"],
        **support,
    }


def sur_total(*autres: str, **champs: Any) -> dict[str, Any]:
    return demande_de(diapositive("total", **champs), *(diapositive(a) for a in autres))


def synthese(*points: str, **champs: Any) -> dict[str, Any]:
    cadre = {"analyse": "total", "colonne": "montant_qzx", "ligne": 1}
    return {
        "encadres": [dict(cadre) for _ in range(3)],
        "points": [*points, "Le montant se suit", "La vente se tient"][:2],
        **champs,
    }


# --- 1. La période couverte ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "champs",
    [
        pytest.param({"synthese": synthese("Positif sur aucun des 30 mois observés")}, id="point"),
        pytest.param({"conclusion": ["Relire les 30 mois"]}, id="conclusion"),
        pytest.param({"titre": "Bilan sur 30 mois"}, id="titre-du-support"),
    ],
)
def test_la_periode_d_une_analyse_montree_passe_dans_un_texte_du_support(
    p: Projet102, champs: dict[str, Any]
) -> None:
    # Bug attrapé : le contrôle ne regarde que l'analyse citée par la synthèse (une ligne), « 24
    # mois » exact refusé (eval du 2026-12-24).
    p.publier(demande_de(diapositive("total"), diapositive("mensuel"), **champs))


@pytest.mark.parametrize("champ", ["commentaire", "titre", "points"])
def test_la_periode_passe_aussi_sur_une_diapositive_qui_montre_une_autre_analyse(
    p: Projet102, champ: str
) -> None:
    texte = "Les ventes tiennent sur 30 mois"
    p.publier(sur_total("mensuel", **{champ: [texte] if champ == "points" else texte}))

    chemin = f"{D0}.points[0]" if champ == "points" else f"{D0}.{champ}"
    (nombre,) = p.nombres(chemin)
    assert (nombre["etat"], nombre["raison"]) == ("exempte", "période de mensuel")


@pytest.mark.parametrize("n", [2, 12, 29, 31, 60])
def test_une_autre_duree_que_la_periode_exacte_reste_refusee(p: Projet102, n: int) -> None:
    # Bug attrapé : tout entier sous le nombre de lignes accepté, comme un rang.
    resultat = p.composer(sur_total("mensuel", commentaire=f"Les ventes tiennent sur {n} mois."))

    assert resultat.ok is False
    assert f"{COMMENTAIRE} : le nombre {n} " in resultat.texte
    assert p.versions() == []


@pytest.mark.parametrize(
    ("analyse", "periode", "passe"),
    [
        ("mensuel", "30 mois", True),
        ("mensuel", "10 trimestres", True),
        ("mensuel", "30 jours", False),
        ("mensuel", "3 ans", False),  # trois années civiles touchées, deux et demie couvertes
        ("mensuel", "2 ans", False),
        ("quotidien", "45 jours", True),
        ("quotidien", "44 jours", False),
        ("avec-trou", "29 mois", False),
        ("avec-trou", "30 mois", False),
    ],
)
def test_l_unite_ecrite_est_celle_que_les_donnees_couvrent(
    p: Projet102, analyse: str, periode: str, passe: bool
) -> None:
    # Bug attrapé : les dates comptées sans leur unité (30 premiers du mois lus « 30 jours »), les
    # années touchées comptées pleines, un mois manquant ignoré.
    resultat = p.composer(sur_total(analyse, commentaire=f"Les ventes tiennent sur {periode}."))

    assert resultat.ok is passe, resultat.texte


def test_deux_annees_pleines_font_deux_ans(p: Projet102) -> None:
    p.interroger(
        "deux-ans",
        "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "WHERE mois_qzx < '2025-01-01' GROUP BY 1 ORDER BY 1",
    )

    p.publier(sur_total("deux-ans", commentaire="Les ventes tiennent sur 2 ans."))


@pytest.mark.parametrize(
    "tournure",
    [
        "Les 30 mois montrent une tendance",
        "Une base de 30 mois de données",
        "Série : 30 mois observés",
        "Le montant tient sur les 30 derniers mois",
        "Vu sur 30 mois, le montant tient",
        "Le mobile domine sur les 30 mois",
        "Sur les 30 mois, l'objectif est atteint",
        "Sur les 30 mois observés, le montant tient",
        "Sur 5 semestres, le montant tient",
    ],
)
def test_une_tournure_qui_designe_toute_la_periode_passe(p: Projet102, tournure: str) -> None:
    p.publier(sur_total("mensuel", commentaire=f"{tournure}."))


@pytest.mark.parametrize(
    "tournure",
    [
        "Soit 30 mois de hausse",
        "Les 30 mois de baisse pèsent",
        "En recul depuis 30 mois",
        "En recul depuis les 30 mois",
        "Un creux de plus de 30 mois",
        "Dont 30 mois en recul",
        "Les 30 mois consécutifs de recul",
        "Les 30 mois où le montant recule",
        "Une revue tous les 30 mois",
        "Un retour attendu dans les 30 mois",
        "Un délai de 30 mois",
        "Un écart de +30 mois",
        # Relecture du 2026-12-24 : tout ce qui suit passait avec une liste de mots interdits.
        "Amorti en 30 mois",
        "Payable en 30 mois",
        "Les 30 mois déficitaires",
        "Les 30 mois les plus faibles",
        "Les 30 mois à perte",
        "Sur les 30 mois à venir",
        "Une prévision sur 30 mois",
        "Une moyenne mobile sur 30 mois",
        "Par rapport aux 30 mois précédents",
        "Soit 30 mois observés en hausse",
        "Près de 30 mois observés",
        "Au moins 30 mois observés",
        "Les ventes reculent pendant 30 mois",
        "La garantie couvre 30 mois",
        "Un engagement ferme (30 mois)",
        "Les 30 mois sont déficitaires",
        "Les 30 mois observés sont tous en perte",
        "Les 30 mois restent sous le seuil",
    ],
)
def test_une_tournure_qui_annonce_un_resultat_reste_refusee(p: Projet102, tournure: str) -> None:
    # Bug attrapé : le compte des périodes prouve une affirmation qu'il ne démontre pas.
    resultat = p.composer(sur_total("mensuel", commentaire=f"{tournure}."))

    assert resultat.ok is False
    assert COMMENTAIRE in resultat.texte


def _interroger_dates(
    p: Projet102, colonnes: Sequence[str], lignes: Sequence[Sequence[Any]]
) -> None:
    p.deposer("dates", colonnes, lignes)
    p.interroger("dates", f"SELECT {', '.join(colonnes)} FROM dates")


@pytest.mark.parametrize(
    ("colonnes", "lignes", "periode", "passe"),
    [
        pytest.param(
            ("commande_qzx", "livraison_qzx", "v_qzx"),
            [(f"2023-{m:02d}", f"2023-{(m - 1) % 3 + 1:02d}", 5100 + m) for m in range(1, 13)],
            "3 mois",
            False,
            id="deux-dates-en-desaccord",
        ),
        pytest.param(
            ("annee", "v_qzx"),
            [(a, 5100 + a) for a in (2023, 2024, 2025)],
            "36 mois",
            False,
            id="annees-en-mois",
        ),
        pytest.param(
            ("annee", "v_qzx"),
            [(a, 5100 + a) for a in (2023, 2024, 2025)],
            "3 ans",
            True,
            id="annees-en-ans",
        ),
        pytest.param(
            ("t_qzx", "v_qzx"),
            [(f"2023-T{t}", 5100 + t) for t in range(1, 5)],
            "12 mois",
            False,
            id="trimestres-en-mois",
        ),
        pytest.param(
            ("t_qzx", "v_qzx"),
            [(f"2023-T{t}", 5100 + t) for t in range(1, 5)],
            "4 trimestres",
            True,
            id="trimestres",
        ),
        pytest.param(
            ("annee", "ouverture_qzx", "v_qzx"),
            [(2023 + k, f"2024-{3 + k:02d}", 5100 + k) for k in range(3)],
            "3 mois",
            False,
            id="date-secondaire-plus-fine",
        ),
        pytest.param(
            ("annee", "mois_qzx", "v_qzx"),
            [(2023 + k // 12, f"{2023 + k // 12}-{k % 12 + 1:02d}", 5100 + k) for k in range(18)],
            "18 mois",
            True,
            id="annee-a-cote-du-mois",
        ),
        pytest.param(
            ("j_qzx", "v_qzx"),
            [("9999-12-30", 5101), ("9999-12-31", 5102)],
            "2 jours",
            True,
            id="date-sentinelle",
        ),
        pytest.param(
            ("j_qzx", "v_qzx"),
            [("2024-01-31", 5101), ("2024-02-01", 5102)],
            "2 mois",
            False,
            id="deux-jours-a-cheval",
        ),
    ],
)
def test_une_date_ne_prouve_que_ce_qu_elle_couvre(
    p: Projet102,
    colonnes: Sequence[str],
    lignes: Sequence[Sequence[Any]],
    periode: str,
    passe: bool,
) -> None:
    # Bug attrapé (relecture du 2026-12-24) : la première colonne de date venue, des années lues
    # comme douze mois observés, deux jours comptés pour deux mois.
    _interroger_dates(p, colonnes, lignes)

    # Le texte est sur une diapositive d'une ligne : aucun petit entier n'y est un rang.
    resultat = p.composer(sur_total("dates", commentaire=f"Les ventes tiennent sur {periode}."))

    assert resultat.ok is passe, resultat.texte


def test_une_diapositive_supprimee_ne_prouve_plus_la_periode(p: Projet102) -> None:
    # Bug attrapé : ses données restent figées, « période de mensuel » dit pour une analyse que le
    # support ne montre plus.
    p.publier(sur_total("mensuel", commentaire="Les ventes tiennent sur 30 mois."))

    with pytest.raises(supports.TextesARevoir) as a_revoir:
        edition.publier(p.racine, p.id, SUPPORT, 1, [{"type": "supprimer", "chemin": D1}])

    assert COMMENTAIRE in str(a_revoir.value)
    assert p.versions() == ["v1"]


def test_une_analyse_que_le_support_ne_montre_pas_ne_prouve_aucune_periode(p: Projet102) -> None:
    # Bug attrapé : les analyses de la conversation comptées, dont le CSV n'est pas figé.
    demande = sur_total(commentaire="Les ventes tiennent sur 30 mois.")

    resultat = p.composer(demande, analyses_du_fil=["total", "mensuel"])

    assert resultat.ok is False


def test_une_date_sensible_ne_prouve_aucune_periode(p: Projet102) -> None:
    # Bug attrapé : l'étendue d'une colonne sensible dite par le refus ou par la publication.
    contrat = contrats.lire_contrat(p.racine, p.id, "ventes")
    for colonne in contrat["colonnes"]:
        if colonne["nom"] == "mois_qzx":
            colonne["sensible"] = True
    contrats.definir_contrat(p.racine, p.id, "ventes", contrat)
    p.interroger("mensuel", ANALYSES["mensuel"])

    resultat = p.composer(sur_total("mensuel", commentaire="Les ventes tiennent sur 30 mois."))

    assert resultat.ok is False
    assert "période de" not in resultat.texte


def test_une_date_ecrite_dans_la_requete_ne_prouve_aucune_periode(p: Projet102) -> None:
    # Bug attrapé : douze mois inventés par `range(12)` pris pour des données (spec 28).
    resultat = p.composer(sur_total("constante", commentaire="Les ventes tiennent sur 12 mois."))

    assert resultat.ok is False


def test_une_periode_publiee_survit_a_un_depot_en_edition_et_se_revoit_au_rejeu(
    p: Projet102,
) -> None:
    # Bug attrapé : la période relue sur la source du jour (une version publiée ne s'édite plus),
    # ou reprise telle quelle au rejeu (« 30 mois » republié sur 31 mois de données).
    p.publier(sur_total("mensuel", commentaire="Les ventes tiennent sur 30 mois."))
    recette = automatisations.creer(p.racine, p.id, SUPPORT, version=1, titre="Suivi")
    p.deposer("ventes", COLONNES, _mois(31))

    fiche = edition.publier(
        p.racine, p.id, SUPPORT, 1, [{"type": "ordre", "chemin": D1, "vers": D0}]
    )
    assert not fiche.get("textes_non_verifies")
    assert p.nombres(f"{D1}.commentaire", 2)[0]["raison"] == "période de mensuel"

    rejoue = automatisations.rejouer(p.racine, p.id, recette["id"])
    assert rejoue["etat"] == "textes_a_revoir", rejoue
    assert [t["chemin"] for t in rejoue["textes"]] == [COMMENTAIRE]


# --- 2. Un champ inconnu -------------------------------------------------------------------------

ParLOutil = Callable[[dict[str, Any]], ToolMessage]
SECRET = "Avec 12 magasins, texte-perdu-qzx"


@pytest.fixture
def par_l_outil(p: Projet102, faux_modele: Any, appel_outil: Any) -> ParLOutil:
    """Le faux modèle appelle `composer_support` : la validation des arguments de l'outil, où le
    refus se produisait, est traversée."""

    def appeler(demande: dict[str, Any]) -> ToolMessage:
        modele = faux_modele(appel_outil("composer_support", demande), AIMessage(content="Fait."))
        agent = build_agent(modele, InMemorySaver(), racine=p.racine)
        entree: Any = {"messages": [HumanMessage(content="Un support.")], "projet": p.id}
        etat = agent.invoke(entree, {"configurable": {"thread_id": "fil-102"}})
        (retour,) = [m for m in etat["messages"] if isinstance(m, ToolMessage)]
        return retour

    return appeler


def _ligne(texte: Any) -> str:
    (ligne,) = [li for li in str(texte).split("\n") if li.startswith("CHAMPS_INCONNUS : ")]
    return ligne


def _avec_section(**champs: Any) -> dict[str, Any]:
    demande = demande_de(diapositive("total"))
    demande["sections"][0].update(champs)
    return demande


@pytest.mark.parametrize(
    ("demande", "chemin"),
    [
        pytest.param(sur_total(message=SECRET), f"{D0}.message", id="diapositive"),
        pytest.param(_avec_section(resume=SECRET), "sections[0].resume", id="section"),
        pytest.param(
            demande_de(diapositive("total"), synthese=synthese("Tout tient", note=SECRET)),
            "synthese.note",
            id="synthese",
        ),
    ],
)
def test_un_champ_inconnu_est_retire_et_dit_sans_refuser_le_support(
    p: Projet102,
    par_l_outil: ParLOutil,
    recwarn: pytest.WarningsRecorder,
    demande: dict[str, Any],
    chemin: str,
) -> None:
    # Bug attrapé : tout l'appel rejeté par le schéma de l'outil (eval du 2026-12-24) ; ou le champ
    # retiré en silence, ou son texte non contrôlé écrit dans un fichier publié ou un journal.
    retour = par_l_outil(demande)

    assert retour.status == "success", retour.content
    assert f" {chemin} " in _ligne(retour.content)
    assert p.versions() == ["v1"]
    assert "texte-perdu-qzx" not in p.ecrits()
    assert "texte-perdu-qzx" not in str(retour.content)
    assert not [w for w in recwarn if "texte-perdu-qzx" in str(w.message)]


def test_un_champ_inconnu_du_support_ne_refuse_pas(p: Projet102, par_l_outil: ParLOutil) -> None:
    retour = par_l_outil(demande_de(diapositive("total"), theme=SECRET))

    assert retour.status == "success", retour.content
    assert "texte-perdu-qzx" not in p.ecrits()


def test_des_sections_en_chaine_json_avec_un_champ_inconnu_passent(
    par_l_outil: ParLOutil,
) -> None:
    # Bug attrapé : les arguments rendus bruts avant d'être décodés (spec 80).
    demande = sur_total(message=SECRET)

    retour = par_l_outil({**demande, "sections": json.dumps(demande["sections"])})

    assert retour.status == "success", retour.content


def test_un_refus_dit_aussi_les_champs_retires(par_l_outil: ParLOutil) -> None:
    # Bug attrapé : le modèle corrige le chiffre et renvoie le champ inconnu, sans savoir.
    retour = par_l_outil(sur_total(message=SECRET, commentaire="Un total de 987654."))

    assert retour.status == "error"
    assert "987654" in str(retour.content)
    assert f"{D0}.message" in _ligne(retour.content)


def test_au_dela_de_dix_champs_le_retour_en_donne_le_compte(p: Projet102) -> None:
    resultat = p.composer(sur_total(**{f"champ_{k}": "x" for k in range(13)}))

    assert resultat.ok is True, resultat.texte
    ligne = _ligne(resultat.texte)
    assert ligne.count(f"{D0}.champ_") == 10
    assert "et 3 autres" in ligne


@pytest.mark.parametrize("par_synthese", [False, True])
def test_un_champ_inconnu_d_un_encadre_reste_refuse(
    p: Projet102, par_l_outil: ParLOutil, par_synthese: bool
) -> None:
    # Bug attrapé : une valeur écrite à la main retirée en silence, l'encadré montre une autre
    # cellule que celle voulue (spec 78).
    cadre = {"analyse": "total", "colonne": "montant_qzx", "ligne": 1, "valeur": 12}
    demande = sur_total(encadres=[cadre])
    if par_synthese:
        demande = demande_de(diapositive("total"), synthese=synthese("Tout tient"))
        demande["synthese"]["encadres"][0] = cadre

    retour = par_l_outil(demande)

    assert retour.status == "error"
    assert "valeur" in str(retour.content)
    assert p.versions() == []


@pytest.mark.parametrize("valeur", [5, True, {"couleur": "bleu"}, [5]])
def test_un_champ_inconnu_qui_n_est_pas_un_texte_reste_refuse(
    p: Projet102, par_l_outil: ParLOutil, valeur: Any
) -> None:
    # Bug attrapé : un réglage voulu (`top: 5`) perdu, un autre support que celui demandé publié.
    demande = sur_total(top=valeur)

    retour = par_l_outil(demande)

    assert retour.status == "error"
    assert "top" in str(retour.content)
    assert p.versions() == []
    assert "champ inconnu" in p.composer(demande).texte


def test_un_champ_inconnu_avec_une_faute_de_forme_reste_refuse(
    p: Projet102, par_l_outil: ParLOutil
) -> None:
    demande = sur_total(message=SECRET)
    del demande["sections"][0]["diapositives"][0]["titre"]

    retour = par_l_outil(demande)

    assert retour.status == "error"
    assert "titre" in str(retour.content)
    assert p.versions() == []
