"""Spec 101 (un chiffre juste ne bloque plus un support) et décision 0031 : preuve rattachée d'une
autre analyse du support ou du fil, nombre de méthode, seuil annoncé, limite de 33 mots.

Par `supports.composer`, l'outil `composer_support` (faux modèle, `analyses_du_fil` dans l'état du
fil), `edition.publier` et `automatisations.rejouer`. Ni réseau ni clé.

Formes que ces tests fixent :
- `rejeu.json`, `preuves_rattachees` : `{chemin du texte: [ids]}`, chemins du modèle ;
- Preuves : `{etat: "exempte", raison: "méthode"}` et `{etat: "exempte", raison: "seuil"}` ;
- une ligne du journal porte le mot `preuve_rattachee` ;
- Preuves d'un comptage : `{etat: "exempte", raison: "compté dans <table>"}` ; `rejeu.json`,
  `comptages` : `{analyse: [{table, colonne, nombre}]}`.

La diapositive de départ montre `total`, une seule ligne : aucun petit entier n'y est exempté comme
rang (spec 07), « 3 commandes » y est donc un nombre à prouver.
"""

import copy
import csv
import io
import json
import re
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from constat import (
    automatisations,
    config,
    connaissances,
    contrats,
    edition,
    projets,
    requetes,
    supports,
)
from constat.graph import build_agent

VENTES = ("zone_qzx", "mois_qzx", "montant_qzx", "marge_qzx")
# Montant par zone : Nordqx 3200 (deux chiffres significatifs), Sudqx 2422, Estqx 1673 ; par mois
# 3526 et 3769 ; total 7295. Marge (sensible) par zone : 344, 392, 446.
LIGNES: list[tuple[str, str, int, int]] = [
    ("Nordqx", "2026-01", 1511, 171),
    ("Nordqx", "2026-02", 1689, 173),
    ("Sudqx", "2026-01", 1203, 195),
    ("Sudqx", "2026-02", 1219, 197),
    ("Estqx", "2026-01", 812, 222),
    ("Estqx", "2026-02", 861, 224),
]
SUIVI = ("zone_qzx", "commandes", "evolution_pct")
EVOLUTIONS = [("Nordqx", 3, -91.7), ("Sudqx", 29, -54.1), ("Estqx", 58, 12.5)]

PAR_ZONE = "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC"
EVOLUTION = "SELECT zone_qzx, commandes, evolution_pct FROM suivi"
ANALYSES = {
    "total": "SELECT sum(montant_qzx) AS montant_qzx FROM ventes",
    "par-zone": PAR_ZONE,
    "zone-bis": PAR_ZONE,
    "zone-sud": (
        "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "WHERE zone_qzx = 'Sudqx' GROUP BY 1"
    ),
    "mensuel": "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    "evolution": f"{EVOLUTION} ORDER BY commandes",
    "evolution-est": f"{EVOLUTION} WHERE zone_qzx = 'Estqx'",
    "suivi-nord": f"{EVOLUTION} WHERE zone_qzx = 'Nordqx'",
    "constante": "SELECT 999 AS total",
    "marge-sensible": (
        "SELECT zone_qzx, sum(marge_qzx) AS marge_qzx FROM ventes GROUP BY 1 ORDER BY 1"
    ),
    # `sum / count` d'une colonne sensible (172, 196 et 223) : toute l'analyse est verrouillée
    # (spec 08), le montant aussi.
    "marge-verrouillee": (
        "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx, sum(marge_qzx) / count(*) AS marge_qzx "
        "FROM ventes GROUP BY 1 ORDER BY 1"
    ),
}
SUPPORT = "bilan-des-zones"
FOIS = chr(0xD7)  # le signe « multiplié par »
D0 = "sections[0].diapositives[0]"
D1 = "sections[0].diapositives[1]"
COMMENTAIRE = f"{D0}.commentaire"


# --- Projet ------------------------------------------------------------------------------------


class Projet101:
    """Un projet construit par l'interface publique dans `racine`."""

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

    def contrat(self, table: str, **champs_par_colonne: dict[str, Any]) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, table)
        for colonne in contrat["colonnes"]:
            colonne.update(champs_par_colonne.get(colonne["nom"], {}))
        contrats.definir_contrat(self.racine, self.id, table, contrat)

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
        return resultat.fiche

    def versions(self) -> list[str]:
        return sorted(v.name for v in (self.dossier / "supports").glob("*/v*"))

    def donnees(self, version: int = 1) -> set[str]:
        """Les analyses figées avec la version."""
        dossier = self.dossier / "supports" / SUPPORT / f"v{version}" / "donnees"
        return {f.stem for f in dossier.glob("*.csv")}

    def rejeu(self, version: int = 1) -> dict[str, Any]:
        dossier = self.dossier / "supports" / SUPPORT / f"v{version}"
        return json.loads((dossier / "rejeu.json").read_text(encoding="utf-8"))

    def preuves(self, version: int = 1) -> dict[str, Any]:
        return supports.lire_preuves(self.racine, self.id, SUPPORT, version)

    def nombres(self, chemin: str, version: int = 1) -> list[dict[str, Any]]:
        return [
            n
            for e in self.preuves(version)["preuves"]
            if e["chemin"] == chemin
            for n in e["nombres"]
        ]

    def prouve_par(self, chemin: str, version: int = 1) -> set[str]:
        """Les analyses que les Preuves nomment pour les nombres de `chemin`."""
        return {
            c["analyse"] for n in self.nombres(chemin, version) for c in n.get("cellules") or []
        }

    def rejouer(self) -> dict[str, Any]:
        recette = automatisations.creer(self.racine, self.id, SUPPORT, version=1, titre="Suivi")
        return automatisations.rejouer(self.racine, self.id, recette["id"])


@pytest.fixture(scope="module")
def base_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet101:
    p = Projet101(tmp_path_factory.mktemp("base101") / "donnees")
    p.deposer("ventes", VENTES, LIGNES)
    p.deposer("suivi", SUIVI, EVOLUTIONS)
    p.contrat("ventes", montant_qzx={"unite": "€"}, marge_qzx={"sensible": True})
    p.contrat("suivi", evolution_pct={"unite": "%", "agregation": "moyenne"})
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    # Précondition : l'analyse est bien verrouillée.
    cadre = encadre("marge-verrouillee")
    refus = p.composer(demande_de(diapositive("marge-verrouillee", encadres=[cadre])))
    assert "analyse verrouillée" in refus.texte, refus.texte
    return p


@pytest.fixture
def p(base_fige: Projet101, tmp_path: Path) -> Projet101:
    racine = tmp_path / "donnees"
    shutil.copytree(base_fige.racine, racine)
    return Projet101(racine, id_projet=base_fige.id)


DansLeFil = Callable[[dict[str, Any], Sequence[str]], ToolMessage]


@pytest.fixture
def dans_le_fil(p: Projet101, faux_modele: Any, appel_outil: Any) -> DansLeFil:
    """`dans_le_fil(demande, ids)` : le faux modèle appelle `composer_support` dans une conversation
    qui a calculé les analyses `ids` ; rend le retour de l'outil."""

    def appeler(demande: dict[str, Any], ids: Sequence[str]) -> ToolMessage:
        modele = faux_modele(
            appel_outil("composer_support", copy.deepcopy(demande)), AIMessage(content="Fait.")
        )
        agent = build_agent(modele, InMemorySaver(), racine=p.racine)
        entree: Any = {
            "messages": [HumanMessage(content="Un support.")],
            "projet": p.id,
            "analyses_du_fil": list(ids),
        }
        etat = agent.invoke(entree, {"configurable": {"thread_id": "fil-101"}})
        (retour,) = [m for m in etat["messages"] if isinstance(m, ToolMessage)]
        return retour

    return appeler


def diapositive(analyse: str, titre: str = "Les ventes changent", **champs: Any) -> dict[str, Any]:
    return {"analyse": analyse, "titre": titre, **champs}


def demande_de(*diapositives: dict[str, Any], **support: Any) -> dict[str, Any]:
    return {
        "titre": "Bilan des zones",
        "sections": [{"titre": "Activité", "diapositives": list(diapositives)}],
        "conclusion": ["Suivre les ventes"],
        **support,
    }


def encadre(analyse: str, ligne: int = 1, colonne: str = "montant_qzx") -> dict[str, Any]:
    return {"analyse": analyse, "colonne": colonne, "ligne": ligne}


def sur_total(*autres: str, **champs: Any) -> dict[str, Any]:
    """D0 montre `total` avec `champs` ; les analyses `autres` ont chacune leur diapositive."""
    return demande_de(diapositive("total", **champs), *(diapositive(a) for a in autres))


def cite(texte: str, n: int) -> bool:
    return re.search(rf"(?<!\d){n}(?!\d)", re.sub(r"(?<=\d)\s(?=\d{3})", "", texte)) is not None


# --- 1. Preuve rattachée -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("analyse", "commentaire", "colonne"),
    [
        pytest.param("par-zone", "Sudqx fait 2422.", "montant_qzx", id="montant"),
        pytest.param("evolution", "Sudqx recule de 54,1 %.", "evolution_pct", id="pourcentage"),
    ],
)
def test_un_nombre_precis_d_une_autre_analyse_du_support_est_publie_avec_sa_preuve(
    p: Projet101, analyse: str, commentaire: str, colonne: str
) -> None:
    # Bug attrapé : le support refusé pour un chiffre juste montré à la diapositive suivante ; ou
    # publié sans noter l'analyse (nombre « absent » dans les Preuves, clé vide au rejeu).
    p.publier(sur_total(analyse, commentaire=commentaire))

    (nombre,) = p.nombres(COMMENTAIRE)
    assert nombre["etat"] == "retrouve"
    (cellule,) = nombre["cellules"]
    assert (cellule["analyse"], cellule["colonne"], cellule["ligne"]) == (analyse, colonne, 2)
    assert p.rejeu()["preuves_rattachees"] == {COMMENTAIRE: [analyse]}


def _synthese(point: str) -> dict[str, Any]:
    return {
        "encadres": [encadre("total"), encadre("mensuel", 1), encadre("mensuel", 2)],
        "points": [point, "Le total tient"],
    }


@pytest.mark.parametrize(
    ("demande", "chemin"),
    [
        pytest.param(sur_total(commentaire="Sudqx fait 2422."), COMMENTAIRE, id="commentaire"),
        pytest.param(sur_total(points=["Porter Sudqx, à 2422"]), f"{D0}.points[0]", id="point"),
        pytest.param(
            sur_total(sous_titre="Dont 2422 pour Sudqx"), f"{D0}.sous_titre", id="sous-titre"
        ),
        pytest.param(
            demande_de(
                sections=[{"titre": "Sudqx à 2422", "diapositives": [diapositive("total")]}]
            ),
            "sections[0].titre",
            id="titre-de-section",
        ),
        pytest.param(
            demande_de(diapositive("total"), conclusion=["Porter Sudqx au-delà des 2422 actuels"]),
            "conclusion[0]",
            id="conclusion",
        ),
        pytest.param(
            demande_de(diapositive("total"), synthese=_synthese("Sudqx fait 2422")),
            None,
            id="synthese",
        ),
    ],
)
def test_un_nombre_precis_du_fil_est_prouve_par_une_analyse_que_le_support_ne_montre_pas(
    p: Projet101, dans_le_fil: DansLeFil, demande: dict[str, Any], chemin: str | None
) -> None:
    # Bug attrapé : `analyses_du_fil` non transmis par l'outil ; un champ oublié (la conclusion garde
    # l'ancien périmètre) ; l'analyse rattachée absente des Preuves ou non figée avec la version.
    retour = dans_le_fil(demande, ["total", "par-zone"])

    assert retour.status == "success", retour.content
    rattachees = p.rejeu()["preuves_rattachees"]
    assert list(rattachees.values()) == [["par-zone"]]
    if chemin is not None:
        assert list(rattachees) == [chemin]
        assert p.prouve_par(chemin) == {"par-zone"}
    assert "par-zone" in {a["id"] for a in p.preuves()["analyses"]}
    assert "par-zone" in p.donnees()


@pytest.mark.parametrize(
    ("rattachee", "commentaire"),
    [
        # `suivi-nord` n'a qu'une ligne : 3 n'y est pas un rang, il doit être retrouvé.
        pytest.param("suivi-nord", "Nordqx : 3 commandes, -91,7 %.", id="petit-entier"),
        pytest.param("par-zone", "Nordqx fait 3200, Sudqx 2422.", id="zeros-de-fin"),
    ],
)
def test_un_nombre_court_passe_avec_un_nombre_precis_de_la_meme_analyse(
    p: Projet101, rattachee: str, commentaire: str
) -> None:
    # Bug attrapé : la règle des trois chiffres appliquée nombre par nombre, sans regarder ce que
    # la même analyse prouve à côté.
    p.publier(sur_total(rattachee, commentaire=commentaire))

    assert [n["etat"] for n in p.nombres(COMMENTAIRE)] == ["retrouve", "retrouve"]
    assert p.rejeu()["preuves_rattachees"] == {COMMENTAIRE: [rattachee]}


@pytest.mark.parametrize(
    ("commentaire", "refuse"),
    [
        pytest.param("Nordqx passe 3 commandes.", "3", id="petit-entier-seul"),
        pytest.param("Nordqx fait 3200.", "3200", id="zeros-de-fin-non-significatifs"),
        pytest.param("Nordqx recule de 92 %.", "92 %", id="arrondi-a-deux-chiffres"),
        pytest.param("Sudqx fait 2422 et 29 commandes.", "29", id="precis-d-une-autre-analyse"),
        pytest.param("7295 au total, 29 commandes.", "29", id="precis-de-la-diapositive"),
    ],
)
def test_un_nombre_court_sans_nombre_precis_de_la_meme_analyse_reste_refuse(
    p: Projet101, commentaire: str, refuse: str
) -> None:
    # Bug attrapé : 3200 compté pour quatre chiffres significatifs (une chance sur six de laisser
    # passer un nombre inventé) ; un nombre précis d'une autre analyse qui couvre le nombre court.
    resultat = p.composer(sur_total("evolution", "par-zone", commentaire=commentaire))

    assert resultat.ok is False
    assert f"{COMMENTAIRE} : le nombre {refuse} " in resultat.texte, resultat.texte
    assert p.versions() == []


@pytest.mark.parametrize(
    ("montrees", "fil", "commentaire", "attendues"),
    [
        pytest.param(
            ["zone-sud"],
            ["par-zone", "zone-sud"],
            "Sudqx fait 2422, Estqx 1673.",
            {"par-zone"},
            id="le-plus-de-nombres-avant-le-support",
        ),
        pytest.param(
            ["par-zone"],
            ["par-zone", "zone-bis"],
            "Sudqx fait 2422.",
            {"par-zone"},
            id="le-support-avant-la-plus-recente",
        ),
        pytest.param(
            [], ["par-zone", "zone-bis"], "Sudqx fait 2422.", {"zone-bis"}, id="la-plus-recente"
        ),
        pytest.param(
            [],
            ["zone-bis", "par-zone"],
            "Sudqx fait 2422.",
            {"par-zone"},
            id="la-plus-recente-ordre-inverse",
        ),
        pytest.param(
            [],
            ["par-zone", "mensuel"],
            "Sudqx fait 2422, le premier mois 3526.",
            {"par-zone", "mensuel"},
            id="une-analyse-par-nombre",
        ),
    ],
)
def test_entre_plusieurs_analyses_qui_conviennent_l_ordre_de_la_spec_choisit(
    p: Projet101, montrees: list[str], fil: list[str], commentaire: str, attendues: set[str]
) -> None:
    # Bug attrapé : la première trouvée (ordre alphabétique ou du disque), toutes les analyses
    # rattachées, ou deux analyses citées là où une seule prouve tout le texte.
    p.publier(sur_total(*montrees, commentaire=commentaire), analyses_du_fil=["total", *fil])

    rattachees = p.rejeu()["preuves_rattachees"][COMMENTAIRE]
    assert sorted(rattachees) == sorted(attendues)
    assert p.prouve_par(COMMENTAIRE) == attendues


# Toutes les cellules numériques des analyses que montre le support de la propriété.
CELLULES = (7295, 3200, 2422, 1673, 3526, 3769, 3, 29, 58, 91.7, 54.1, 12.5)


@pytest.mark.parametrize("ecrit", ["29,0", "58,0 %", "3,00 %", "300,0 %", "29,0 M€"])
def test_des_zeros_de_fin_ne_rendent_pas_un_nombre_precis(p: Projet101, ecrit: str) -> None:
    # Bug attrapé : « 12,0 % » compté pour trois chiffres et prouvé par un comptage qui vaut 12,
    # n'importe où dans la conversation.
    resultat = p.composer(
        sur_total(commentaire=f"La marge atteint {ecrit}."), analyses_du_fil=["total", "evolution"]
    )

    assert resultat.ok is False
    assert COMMENTAIRE in resultat.texte


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    entier=st.integers(min_value=1, max_value=99_999),
    decimales=st.integers(min_value=0, max_value=2),
    unite=st.sampled_from(["", " %", " €", " k€", " M€"]),
    accompagne=st.booleans(),
)
def test_propriete_un_nombre_absent_de_toutes_les_analyses_est_toujours_refuse(
    p: Projet101, entier: int, decimales: int, unite: str, accompagne: bool
) -> None:
    # Bug attrapé : tout le texte accepté dès qu'un de ses nombres est rattaché ; une comparaison
    # trop large (préfixe, arrondi à deux chiffres) ; un nombre inventé signalé au lieu de bloqué.
    valeur = entier / 10**decimales
    # Un suffixe a deux lectures (spec 07) : « 1250 % » égale une cellule à 12,5.
    seconde = {" %": 100, " k€": 1e-3, " M€": 1e-6}.get(unite, 1)
    lectures = [abs(c) * k for c in CELLULES for k in (1, seconde)]
    assume(all(abs(lecture - valeur) > 10**-decimales for lecture in lectures))
    # Un petit entier nu est un rang, un entier de 1900 à 2100 une année.
    assume(unite or decimales or (valeur > 24 and not 1900 <= valeur <= 2100))
    ecrit = f"{valeur:.{decimales}f}".replace(".", ",")
    debut = "Sudqx fait 2422 et l'ensemble" if accompagne else "L'ensemble fait"
    demande = sur_total("par-zone", commentaire=f"{debut} {ecrit}{unite}.")

    resultat = p.composer(demande, analyses_du_fil=["total", "par-zone", "mensuel", "evolution"])

    assert resultat.ok is False
    assert ecrit in resultat.texte
    assert p.versions() == []


def test_le_titre_d_une_diapositive_n_est_jamais_prouve_par_une_autre_analyse(
    p: Projet101, dans_le_fil: DansLeFil
) -> None:
    # Bug attrapé : la recherche étendue à tous les textes : un titre annonce 2422 au-dessus d'un
    # dessin qui montre 7295 (spec 86). Le même nombre passe dans le commentaire.
    demande = sur_total("par-zone", titre="Sudqx fait 2422")

    refus = dans_le_fil(demande, ["total", "par-zone"])

    assert refus.status == "error"
    assert f"{D0}.titre" in str(refus.content)
    assert "TITLE_NUMBER_UNVERIFIED" in str(refus.content)
    assert p.versions() == []
    p.publier(sur_total("par-zone", commentaire="Sudqx fait 2422."))


INTERDITES = [
    pytest.param("evolution", "Sudqx recule de 54,1 %.", id="perimee"),
    pytest.param("marge-verrouillee", "Sudqx fait 2422.", id="verrouillee"),
    pytest.param("marge-sensible", "Sudqx garde 392.", id="sensible"),
    pytest.param("constante", "Sudqx fait 999.", id="hors-donnees"),
    pytest.param("zone-sud", "Sudqx fait 2422.", id="autre-conversation"),
]


@pytest.mark.parametrize(("analyse", "commentaire"), INTERDITES)
def test_une_analyse_qui_ne_prouve_rien_n_est_jamais_rattachee(
    p: Projet101, dans_le_fil: DansLeFil, analyse: str, commentaire: str
) -> None:
    # Bug attrapé : la recherche dans le fil lit les CSV sans les filtres de la diapositive : un
    # chiffre d'avant le dernier dépôt, une valeur sensible confirmée, `SELECT 999`, ou tout
    # `analyses/` au lieu du fil. Témoin : dans le même fil, une analyse saine est rattachée.
    p.deposer("suivi", SUIVI, [(zone, n, evolution - 1) for zone, n, evolution in EVOLUTIONS])
    assert "evolution" in requetes.perimees(p.dossier)
    fil = ["total", "mensuel", *([] if analyse == "zone-sud" else [analyse])]

    refus = dans_le_fil(sur_total(commentaire=commentaire), fil)

    assert refus.status == "error", refus.content
    assert COMMENTAIRE in str(refus.content)
    assert p.versions() == []
    temoin = dans_le_fil(sur_total(commentaire="Le premier mois fait 3526."), fil)
    assert temoin.status == "success", temoin.content


def test_le_refus_d_une_valeur_sensible_du_fil_ne_la_distingue_pas_d_une_valeur_inventee(
    p: Projet101, dans_le_fil: DansLeFil
) -> None:
    # Bug attrapé : un refus qui dit « trouvé dans une analyse masquée » (le modèle devine la marge
    # par essais), ou qui propose les marges comme valeurs proches.
    fil = ["total", "marge-sensible", "marge-verrouillee"]

    vrai, invente = (
        str(dans_le_fil(sur_total(commentaire=f"Sudqx garde {n}."), fil).content)
        for n in (392, 393)
    )

    assert COMMENTAIRE in invente
    assert vrai.replace("392", "N") == invente.replace("393", "N")
    for secret in (344, 392, 446, 172, 196, 223):
        assert not cite(invente, secret), (secret, invente)


def test_un_encadre_sur_une_analyse_du_fil_non_montree_est_publie_avec_sa_valeur(
    p: Projet101, dans_le_fil: DansLeFil
) -> None:
    # Bug attrapé : « analyse absente du support » pour un chiffre clé calculé dans la
    # conversation ; ou l'encadré publié sans que son analyse soit figée (valeur vide à la lecture).
    demande = sur_total(encadres=[encadre("par-zone", ligne=2)])

    retour = dans_le_fil(demande, ["total", "par-zone"])

    assert retour.status == "success", retour.content
    support = supports.lire_support(p.racine, p.id, SUPPORT, 1)["support"]
    (diapo,) = [d for d in support["diapositives"] if d.get("chemin") == D0]
    assert [(e["analyse"], e["valeur"]) for e in diapo["encadres"]] == [("par-zone", 2422)]
    assert "par-zone" in p.donnees()
    assert "par-zone" in {a["id"] for a in p.preuves()["analyses"]}


@pytest.mark.parametrize(
    ("analyse", "colonne"),
    [
        pytest.param("evolution", "evolution_pct", id="perimee"),
        pytest.param("marge-sensible", "marge_qzx", id="sensible"),
        pytest.param("zone-sud", "montant_qzx", id="autre-conversation"),
        pytest.param("constante", "total", id="hors-donnees"),
    ],
)
def test_un_encadre_ne_designe_pas_une_analyse_du_fil_qui_ne_prouve_rien(
    p: Projet101, dans_le_fil: DansLeFil, analyse: str, colonne: str
) -> None:
    # Bug attrapé : l'encadré ouvert à toutes les analyses du projet, sans péremption ni contrôle
    # des colonnes sensibles : la marge publiée en grand.
    p.deposer("suivi", SUIVI, [(zone, n, evolution - 1) for zone, n, evolution in EVOLUTIONS])
    fil = ["total", *([] if analyse == "zone-sud" else [analyse])]

    refus = dans_le_fil(sur_total(encadres=[encadre(analyse, 1, colonne)]), fil)

    assert refus.status == "error", refus.content
    for secret in (344, 392, 446):
        assert not cite(str(refus.content), secret), refus.content
    assert p.versions() == []


# --- Rejeu, édition, versions d'avant, réglage, journal --------------------------------------------


def _publier_avec_preuve_du_fil(dans_le_fil: DansLeFil) -> None:
    demande = sur_total("mensuel", commentaire="Sudqx fait 2422.")
    retour = dans_le_fil(demande, ["total", "mensuel", "par-zone"])
    assert retour.status == "success", retour.content


def test_le_rejeu_garde_la_preuve_rattachee(p: Projet101, dans_le_fil: DansLeFil) -> None:
    # Bug attrapé : le rejeu ne connaît que les analyses montrées : le commentaire part « à
    # revoir » à chaque exécution, ou la v2 perd sa preuve.
    _publier_avec_preuve_du_fil(dans_le_fil)

    rejoue = p.rejouer()

    assert rejoue["etat"] == "publie", rejoue
    assert p.prouve_par(COMMENTAIRE, 2) == {"par-zone"}
    assert p.rejeu(2)["preuves_rattachees"] == {COMMENTAIRE: ["par-zone"]}
    assert "par-zone" in p.donnees(2)


def test_au_rejeu_un_nombre_disparu_de_l_analyse_rattachee_met_le_texte_a_revoir(
    p: Projet101, dans_le_fil: DansLeFil
) -> None:
    # Bug attrapé : l'analyse rattachée relue telle que figée, sans relancer sa requête : 2422 est
    # republié alors que Sudqx est passé à 2522.
    _publier_avec_preuve_du_fil(dans_le_fil)
    p.deposer(
        "ventes", VENTES, [(z, m, n + 50 * (z == "Sudqx"), marge) for z, m, n, marge in LIGNES]
    )

    rejoue = p.rejouer()

    assert rejoue["etat"] == "textes_a_revoir", rejoue
    assert [(t["chemin"], t["nombres"]) for t in rejoue["textes"]] == [(COMMENTAIRE, ["2422"])]
    assert p.versions() == ["v1"]


def test_l_edition_garde_la_preuve_rattachee_meme_deplacee_et_apres_un_nouveau_depot(
    p: Projet101, dans_le_fil: DansLeFil
) -> None:
    # Bug attrapé : `preuves_rattachees` gardé à l'ancien chemin après un déplacement ; ou l'édition,
    # hors de la conversation, qui relit `analyses/` (périmé) au lieu des données figées et signale
    # 2422 comme non vérifié.
    _publier_avec_preuve_du_fil(dans_le_fil)
    p.deposer("ventes", VENTES, [(z, m, n + 50, marge) for z, m, n, marge in LIGNES])

    fiche = edition.publier(
        p.racine, p.id, SUPPORT, 1, [{"type": "ordre", "chemin": D1, "vers": D0}]
    )

    deplace = f"{D1}.commentaire"
    assert fiche["version"] == 2
    assert not fiche.get("textes_non_verifies")
    assert p.prouve_par(deplace, 2) == {"par-zone"}
    assert p.rejeu(2)["preuves_rattachees"] == {deplace: ["par-zone"]}


def test_une_version_sans_la_cle_preuves_rattachees_se_relit_et_se_rejoue(p: Projet101) -> None:
    # Bug attrapé : `rejeu["preuves_rattachees"]` lu sans défaut : KeyError sur tout support publié
    # avant la spec.
    p.publier(sur_total("par-zone", commentaire="L'ensemble fait 7295."))
    chemin = p.dossier / "supports" / SUPPORT / "v1" / "rejeu.json"
    rejeu = json.loads(chemin.read_text(encoding="utf-8"))
    rejeu.pop("preuves_rattachees", None)
    chemin.write_text(json.dumps(rejeu, ensure_ascii=False), encoding="utf-8")

    assert p.prouve_par(COMMENTAIRE) == {"total"}
    assert supports.lire_support(p.racine, p.id, SUPPORT, 1)["support"]["diapositives"]
    rejoue = p.rejouer()

    assert rejoue["etat"] == "publie", rejoue
    assert p.prouve_par(COMMENTAIRE, 2) == {"total"}


def test_le_reglage_coupe_rend_le_refus_d_avant_et_laisse_les_preuves_publiees(
    p: Projet101, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : `CONSTAT_PREUVE_RATTACHEE` sans effet (retour en arrière impossible), ou qui
    # efface les preuves des versions déjà publiées.
    demande = sur_total("par-zone", commentaire="Sudqx fait 2422.")
    p.publier(demande)
    monkeypatch.setattr(config, "PREUVE_RATTACHEE", False)

    resultat = p.composer(demande)

    assert resultat.ok is False
    assert f"{COMMENTAIRE} : le nombre 2422 " in resultat.texte
    assert p.versions() == ["v1"]
    assert p.prouve_par(COMMENTAIRE) == {"par-zone"}


def test_le_journal_compte_les_rattachements_sans_texte_ni_valeur(p: Projet101) -> None:
    # Bug attrapé : rien au journal (l'effet de la spec ne se mesure pas), ou le texte et le nombre
    # rattaché écrits dedans (spec 32).
    champs = {"commentaire": "Sudqx fait 2422.", "sous_titre": "Dont 2422 pour Sudqx"}
    p.publier(sur_total("par-zone", "mensuel", **champs))

    journal = (p.dossier / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    (ligne,) = [x for x in journal if "preuve_rattachee" in x]
    assert 2 in json.loads(ligne)["details"].values(), ligne
    assert "Sudqx" not in ligne
    assert not cite(ligne, 2422)


# --- 2. Nombre de méthode --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sous_titre", "nombre"),
    [(f"Moyenne {FOIS} 2", "2"), ("Contre 29 autres jours", "29"), ("Cumul sur 6 mois", "6")],
)
def test_un_nombre_de_methode_passe_dans_un_sous_titre_et_les_preuves_le_disent(
    p: Projet101, sous_titre: str, nombre: str
) -> None:
    # Bug attrapé : un sous-titre qui décrit le calcul refusé comme un résultat, ou publié avec un
    # nombre « absent » dans les Preuves (contrôle et Preuves en désaccord).
    p.publier(sur_total(sous_titre=sous_titre))

    (preuve,) = p.nombres(f"{D0}.sous_titre")
    assert (preuve["nombre"], preuve["etat"], preuve["raison"]) == (nombre, "exempte", "méthode")


@pytest.mark.parametrize(
    ("champ", "texte"),
    [
        pytest.param("commentaire", f"Moyenne {FOIS} 2 jours.", id="fois-dans-un-commentaire"),
        pytest.param("commentaire", "Livré en 3 jours.", id="duree-dans-un-commentaire"),
        pytest.param("sous_titre", "Dont 29 commandes", id="entier-sans-duree"),
        pytest.param("sous_titre", "Délai de 6,5 jours", id="duree-non-entiere"),
    ],
)
def test_une_duree_hors_sous_titre_ou_un_autre_nombre_du_sous_titre_reste_refuse(
    p: Projet101, champ: str, texte: str
) -> None:
    # Bug attrapé : l'exemption étendue à tous les textes (« livré en 3 jours » est un résultat) ou
    # à tout nombre d'un sous-titre.
    resultat = p.composer(sur_total(**{champ: texte}))

    assert resultat.ok is False
    assert f"{D0}.{champ} : le nombre " in resultat.texte, resultat.texte


@pytest.mark.parametrize(
    ("sous_titre", "nombre"),
    [
        pytest.param("Marge pour 1 000 EUR de CA, en 2024", "1 000", id="pour-mille-euros"),
        pytest.param("Montant pour 10 000 € d'achats", "10 000", id="devise-et-apostrophe"),
        pytest.param("Commandes pour 100 clients", "100", id="pour-cent-clients"),
        pytest.param("Indice vs moyenne mensuelle (100 = moyenne)", "100", id="cent-egale"),
        pytest.param("Indice, base 100 en 2023", "100", id="base-cent"),
        pytest.param("Indice (janvier 2023 = 100)", "100", id="date-egale-cent"),
    ],
)
def test_une_base_de_calcul_passe_dans_un_sous_titre(
    p: Projet101, sous_titre: str, nombre: str
) -> None:
    # Bug attrapé : la base refusée parce qu'une devise la suit (« 1 000 EUR » n'est pas nu), ou
    # exemptée au contrôle et « absente » dans les Preuves.
    p.publier(sur_total(sous_titre=sous_titre))

    raisons = {n["nombre"]: n["raison"] for n in p.nombres(f"{D0}.sous_titre")}
    assert raisons[nombre] == "méthode"


@pytest.mark.parametrize(
    ("champ", "texte"),
    [
        pytest.param("sous_titre", "Marge pour 1 200 EUR de CA", id="pas-une-puissance-de-dix"),
        pytest.param("sous_titre", "Indice (150 = moyenne)", id="indice-autre-que-cent"),
        pytest.param("sous_titre", "Marge pour 100 % des ventes", id="pourcentage"),
        pytest.param("sous_titre", "Marge pour 1 000,5 EUR de CA", id="decimales"),
        pytest.param("sous_titre", "Marge pour +1 000 EUR de CA", id="signe"),
        pytest.param("sous_titre", "Vendu pour 1 000 EUR", id="un-montant"),
        pytest.param("sous_titre", "Dont 1 000 EUR de CA", id="sans-pour"),
        pytest.param("sous_titre", "Vendu pour 1 000 Euros", id="devise-en-majuscule"),
        pytest.param("sous_titre", "Vendu pour 1 000 francs", id="autre-monnaie"),
        pytest.param("sous_titre", "Cédé pour 10 000 environ", id="adverbe"),
        pytest.param("sous_titre", "Gain pour 100 points", id="points"),
        pytest.param("sous_titre", "Vendu pour 1 000 EUR de plus", id="de-plus"),
        pytest.param("sous_titre", "Pour 10 clients", id="dix"),
        pytest.param("commentaire", "Marge pour 1 000 EUR de CA.", id="pour-dans-un-commentaire"),
        pytest.param("commentaire", "Sudqx est stable (100 = moyenne).", id="indice-commentaire"),
    ],
)
def test_un_nombre_qui_n_est_pas_une_base_de_calcul_reste_refuse(
    p: Projet101, champ: str, texte: str
) -> None:
    # Bug attrapé : tout nombre rond, ou tout nombre après « pour », exempté.
    resultat = p.composer(sur_total(**{champ: texte}))

    assert resultat.ok is False
    assert f"{D0}.{champ} : le nombre " in resultat.texte, resultat.texte


# --- 2 bis. Comptage de la source ------------------------------------------------------------------

SOUS_TITRE = f"{D0}.sous_titre"
# 47 boutiques, 41 enseignes, 43 clients (sensible), effectif de 1 à 44 (mesure).
BOUTIQUES = ("boutique_id", "nom_boutique", "enseigne", "client", "effectif")


def _boutiques(n: int = 47) -> list[tuple[Any, ...]]:
    return [(900 + k, f"Bqx{k % 39}", f"Eqx{k % 41}", f"Cqx{k % 43}", 1 + k % 44) for k in range(n)]


@pytest.fixture
def avec_boutiques(p: Projet101) -> Projet101:
    p.deposer("boutiques", BOUTIQUES, _boutiques())
    p.contrat("boutiques", client={"sensible": True}, effectif={"role": "mesure"})
    p.interroger("effectifs", "SELECT sum(effectif) AS total_effectif FROM boutiques")
    return p


def sur_effectifs(sous_titre: str, **champs: Any) -> dict[str, Any]:
    return demande_de(diapositive("effectifs", sous_titre=sous_titre, **champs))


@pytest.mark.parametrize(
    ("sous_titre", "nombre"),
    [
        ("Effectif total, 47 boutiques, en 2024", "47"),
        (f"Effectif (47 boutiques {FOIS} 12 mois)", "47"),
        ("Effectif des 41 enseignes", "41"),
    ],
)
def test_un_comptage_exact_de_la_source_passe_dans_un_sous_titre(
    avec_boutiques: Projet101, sous_titre: str, nombre: str
) -> None:
    # Bugs attrapés : le compte cherché dans les seules cellules de l'analyse ; le libellé (39 noms)
    # préféré à l'identifiant ; des Preuves qui ne disent pas d'où vient le compte.
    avec_boutiques.publier(sur_effectifs(sous_titre))

    preuve = avec_boutiques.nombres(SOUS_TITRE)[0]
    assert (preuve["nombre"], preuve["etat"]) == (nombre, "exempte")
    assert preuve["raison"] == "compté dans boutiques"


def test_l_identifiant_sans_autre_mot_compte_les_lignes_de_sa_table(p: Projet101) -> None:
    # Bug attrapé : `depots.id` ne dit « dépôts » que par le nom de sa table.
    p.deposer("entrepots", ("id", "surface"), [(k, 10 + k) for k in range(1, 38)])
    p.interroger("surfaces", "SELECT sum(surface) AS surface_totale FROM entrepots")

    p.publier(demande_de(diapositive("surfaces", sous_titre="Surface totale, 37 entrepôts")))

    assert p.nombres(SOUS_TITRE)[0]["raison"] == "compté dans entrepots"


@pytest.mark.parametrize(
    "sous_titre",
    [
        pytest.param("Effectif, 48 boutiques", id="compte-faux"),
        pytest.param("Effectif, 39 boutiques", id="compte-des-libelles"),
        pytest.param("Effectif, 47 magasins", id="autre-mot"),
        pytest.param("Effectif, 44 effectifs", id="mesure"),
        pytest.param("Effectif, 43 clients", id="colonne-sensible"),
        pytest.param("Effectif, 47 boutiques ouvertes avant 2024", id="sous-ensemble"),
        pytest.param("Effectif, 47", id="sans-mot"),
        pytest.param("Effectif, +47 boutiques", id="signe"),
        pytest.param("Effectif de plus de 47 boutiques", id="plus-de"),
        pytest.param("Effectif, dont 47 boutiques", id="dont"),
    ],
)
def test_un_comptage_que_la_source_ne_donne_pas_reste_refuse(
    avec_boutiques: Projet101, sous_titre: str
) -> None:
    # Bug attrapé : tout entier suivi d'un nom exempté, ou une colonne sensible qui confirme un
    # compte.
    resultat = avec_boutiques.composer(sur_effectifs(sous_titre))

    assert resultat.ok is False
    assert f"{SOUS_TITRE} : le nombre " in resultat.texte, resultat.texte


def test_une_colonne_sensible_dans_une_autre_source_ne_compte_plus_mais_l_edition_reste_possible(
    avec_boutiques: Projet101,
) -> None:
    # Bugs attrapés : `boutique_id` sensible ailleurs mais compté ici ; une version publiée avant
    # que la colonne soit marquée, qu'on ne peut plus éditer (le compte n'est pas une valeur).
    p = avec_boutiques
    p.publier(
        demande_de(
            diapositive("effectifs", sous_titre="Effectif, 47 boutiques"), diapositive("total")
        )
    )
    p.deposer("baux", ("boutique_id", "loyer"), [(900, 12), (901, 14)])
    p.contrat("baux", boutique_id={"sensible": True})

    refus = p.composer(sur_effectifs("Effectif, 47 boutiques"))
    edition.publier(p.racine, p.id, SUPPORT, 1, [{"type": "ordre", "chemin": D1, "vers": D0}])

    assert refus.ok is False
    assert f"{SOUS_TITRE} : le nombre 47" in refus.texte
    assert p.nombres(f"{D1}.sous_titre", 2)[0]["raison"] == "compté dans boutiques"


def test_un_comptage_suivi_d_un_repere_de_document_est_fige(avec_boutiques: Projet101) -> None:
    # Bug attrapé : le contrôle lit le texte sans son repère, le gel le lisait avec.
    p = avec_boutiques
    connaissances.ajouter_document(p.racine, p.id, "plan.md", b"# Plan\n\nLe plan du reseau.\n")

    p.publier(sur_effectifs("Effectif, 47 boutiques @plan"), documents=["plan"])

    assert p.rejeu()["comptages"]["effectifs"][0]["nombre"] == 47


@pytest.mark.parametrize("nom", [None, ["boutique_id"]])
def test_un_profil_abime_ne_bloque_pas_la_composition(avec_boutiques: Projet101, nom: Any) -> None:
    # Bug attrapé : `KeyError` ou `TypeError` sur une colonne sans nom lisible.
    p = avec_boutiques
    chemin = p.dossier / "sources" / "boutiques.profil.json"
    profil = json.loads(chemin.read_text(encoding="utf-8"))
    profil["colonnes"].append({"nom": nom, "type": "texte", "distincts": 47})
    chemin.write_text(json.dumps(profil), encoding="utf-8")

    p.publier(sur_effectifs("Effectif total"))


def test_un_mot_sans_lettre_latine_ne_compte_rien(p: Projet101) -> None:
    # Bug attrapé : une colonne `nom` ne désigne rien, un sigma non plus : deux vides égaux.
    p.deposer("equipes", ("nom", "taille"), [(f"Eq{k % 39}", k) for k in range(60)])
    p.interroger("tailles", "SELECT sum(taille) AS taille_totale FROM equipes")

    resultat = p.composer(demande_de(diapositive("tailles", sous_titre=f"Écart, 39 {chr(0x3C3)}")))

    assert resultat.ok is False


def test_un_comptage_ne_vaut_ni_dans_un_commentaire_ni_pour_une_autre_source(
    avec_boutiques: Projet101,
) -> None:
    # Bug attrapé : les sources de tout le projet, ou d'une autre diapositive, prouvent un compte.
    p = avec_boutiques
    commentaire = p.composer(sur_effectifs("Effectif", commentaire="Les 47 boutiques tiennent."))
    ailleurs = p.composer(sur_total("effectifs", sous_titre="Montant, 47 boutiques"))

    assert (commentaire.ok, ailleurs.ok) == (False, False)
    assert f"{COMMENTAIRE} : le nombre 47" in commentaire.texte
    assert f"{SOUS_TITRE} : le nombre 47" in ailleurs.texte


def test_un_comptage_publie_survit_a_un_depot_en_edition_et_en_restauration(
    avec_boutiques: Projet101,
) -> None:
    # Bug attrapé : le compte relu sur la source du jour ; une version publiée ne s'édite plus.
    p = avec_boutiques
    demande = demande_de(
        diapositive("effectifs", sous_titre="Effectif, 47 boutiques"), diapositive("total")
    )
    p.publier(demande)
    p.deposer("boutiques", BOUTIQUES, _boutiques(52))

    edition.publier(p.racine, p.id, SUPPORT, 1, [{"type": "ordre", "chemin": D1, "vers": D0}])
    supports.restaurer(p.racine, p.id, SUPPORT, 1)

    for version, chemin in ((2, f"{D1}.sous_titre"), (3, SOUS_TITRE)):
        assert p.nombres(chemin, version)[0]["raison"] == "compté dans boutiques"
        (compte,) = p.rejeu(version)["comptages"]["effectifs"]
        assert compte == {"table": "boutiques", "colonne": "boutique_id", "nombre": 47}


def test_au_rejeu_un_comptage_qui_a_change_est_a_revoir(avec_boutiques: Projet101) -> None:
    # Bug attrapé : le compte figé repris au rejeu, un sous-titre faux publié sans rien dire.
    p = avec_boutiques
    p.publier(sur_effectifs("Effectif, 47 boutiques"))
    p.deposer("boutiques", BOUTIQUES, _boutiques(52))

    rejoue = p.rejouer()

    assert rejoue["etat"] == "textes_a_revoir"
    assert [t["chemin"] for t in rejoue["textes"]] == [SOUS_TITRE]


@pytest.mark.parametrize("abimee", [None, 5, [["x"]], [{"table": "boutiques"}], [{"nombre": "47"}]])
def test_une_cle_comptages_abimee_ne_bloque_pas_l_edition(
    avec_boutiques: Projet101, abimee: Any
) -> None:
    # Bug attrapé : une exception sur une clé mal formée, au lieu d'un nombre à revoir ailleurs.
    p = avec_boutiques
    p.publier(demande_de(diapositive("effectifs"), diapositive("total")))
    chemin = p.dossier / "supports" / SUPPORT / "v1" / "rejeu.json"
    chemin.write_text(json.dumps({**p.rejeu(), "comptages": {"effectifs": abimee}}))

    fiche = edition.publier(
        p.racine, p.id, SUPPORT, 1, [{"type": "ordre", "chemin": D1, "vers": D0}]
    )

    assert fiche["version"] == 2


@pytest.mark.parametrize("abimee", [None, 5, [["x"]], "par-zone"])
def test_une_cle_preuves_rattachees_abimee_ne_bloque_ni_les_preuves_ni_le_projet(
    p: Projet101, abimee: Any
) -> None:
    # Bug attrapé : un seul `rejeu.json` abîmé fait planter l'ouverture du projet entier.
    p.publier(sur_total(commentaire="Sudqx fait 2422."), analyses_du_fil=["total", "par-zone"])
    chemin = p.dossier / "supports" / SUPPORT / "v1" / "rejeu.json"
    chemin.write_text(json.dumps({**p.rejeu(), "preuves_rattachees": {COMMENTAIRE: abimee}}))

    assert p.preuves()["preuves"]
    assert projets.ouvrir_projet(p.racine, p.id)["supports"]


def test_la_methode_exportee_donne_la_requete_d_une_analyse_rattachee(p: Projet101) -> None:
    # Bug attrapé : un chiffre publié dont la méthode ne dit pas d'où il vient.
    p.publier(sur_total(commentaire="Sudqx fait 2422."), analyses_du_fil=["total", "par-zone"])

    texte = supports.methode(p.racine, p.id, SUPPORT, 1)

    assert "## Analyses rattachées à un texte" in texte
    assert "GROUP BY" in texte.split("Analyse `par-zone`")[1]


# --- 3. Seuil --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("analyse", "commentaire"),
    [
        pytest.param("evolution", "Deux zones reculent de plus de 50 %.", id="plus-de-negatif"),
        pytest.param("par-zone", "Nordqx passe au-dessus de 3 000 €.", id="au-dessus-de"),
        pytest.param("par-zone", "Nordqx va au-delà de 3 000 €.", id="au-dela-de"),
        pytest.param("par-zone", "Nordqx a un montant supérieur à 3 000 €.", id="superieur-a"),
        pytest.param("par-zone", "Estqx fait moins de 2 000 €.", id="moins-de"),
        pytest.param("par-zone", "Estqx reste en dessous de 2 000 €.", id="en-dessous-de"),
        pytest.param("par-zone", "Estqx a un montant inférieur à 2 000 €.", id="inferieur-a"),
        pytest.param("evolution", "Estqx passe plus de 40 commandes.", id="mot-de-la-colonne"),
    ],
)
def test_un_seuil_rond_du_bon_cote_d_une_cellule_passe_et_les_preuves_le_disent(
    p: Projet101, analyse: str, commentaire: str
) -> None:
    # Bug attrapé : une tournure oubliée ; -54,1 comparé avec son signe (« plus de 50 % » refusé) ;
    # contrôle et Preuves en désaccord.
    p.publier(demande_de(diapositive(analyse, commentaire=commentaire)))

    (preuve,) = p.nombres(COMMENTAIRE)
    assert (preuve["etat"], preuve["raison"]) == ("exempte", "seuil")


@pytest.mark.parametrize(
    ("analyse", "commentaire"),
    [
        # Estqx : 12,5 % et 58 commandes. 58 dépasse 50, mais ce n'est pas un pourcentage.
        pytest.param("evolution-est", "Estqx gagne plus de 50 %.", id="autre-unite"),
        pytest.param(
            "par-zone", "Nordqx passe au-dessus de 4 000 €.", id="aucune-cellule-au-dessus"
        ),
        pytest.param("par-zone", "Estqx fait moins de 1 000 €.", id="aucune-cellule-en-dessous"),
        pytest.param("par-zone", "Nordqx fait plus de 3 150 €.", id="nombre-non-rond"),
        pytest.param("par-zone", "Nordqx fait 3 000 €.", id="sans-tournure-de-seuil"),
        # `commandes` (3, 29, 58) n'a pas d'unité : ni un montant, ni des jours, ni des clients.
        pytest.param("evolution", "Le stock vaut moins de 1 000 000 €.", id="devise-sans-colonne"),
        pytest.param("evolution", "Moins de 2 M€ de pertes.", id="millions-sans-colonne"),
        pytest.param("evolution", "Plus de 40 jours de retard.", id="jours-sans-colonne"),
        pytest.param("evolution", "Plus de 50 clients perdus.", id="autre-mot"),
        pytest.param("evolution", "Un total supérieur à 40.", id="aucune-unite-ecrite"),
        # 1673 est dans `par-zone`, montrée par la diapositive suivante.
        pytest.param("total", "Estqx fait moins de 2 000 €.", id="cellule-d-une-autre-diapositive"),
    ],
)
def test_un_seuil_qu_aucune_cellule_de_la_diapositive_ne_verifie_reste_refuse(
    p: Projet101, analyse: str, commentaire: str
) -> None:
    # Bug attrapé : la tournure suffit à exempter le nombre ; l'unité ignorée ; un nombre précis
    # inventé glissé derrière « plus de ».
    demande = demande_de(diapositive(analyse, commentaire=commentaire), diapositive("par-zone"))

    resultat = p.composer(demande)

    assert resultat.ok is False
    assert f"{COMMENTAIRE} : le nombre " in resultat.texte, resultat.texte


@pytest.mark.parametrize(
    ("colonne", "passe"), [("ca", True), ("nb_ca", False), ("taux_marge", False), ("stock", False)]
)
def test_un_seuil_en_euros_se_lit_sur_une_colonne_sans_unite_au_nom_de_montant(
    p: Projet101, colonne: str, passe: bool
) -> None:
    # Bugs attrapés : « plus de 3 000 € » refusé sur une colonne `ca` au contrat incomplet, ou
    # accepté sur un compte ou un taux.
    p.deposer("boutique", ("zone_qzx", colonne), [("Nordqx", 3217), ("Sudqx", 1204)])
    p.interroger("boutique", f"SELECT zone_qzx, {colonne} FROM boutique")

    resultat = p.composer(
        demande_de(diapositive("boutique", commentaire="Nordqx fait plus de 3 000 €."))
    )

    assert resultat.ok is passe, resultat.texte


# --- 4. Longueur -----------------------------------------------------------------------------------


@pytest.mark.parametrize("champ", ["point", "conclusion"])
def test_trente_trois_mots_sont_publies_avec_un_avertissement_et_trente_quatre_refuses(
    p: Projet101, champ: str
) -> None:
    # Bug attrapé : la limite relevée pour la conclusion et pas pour les points, décalée d'un mot,
    # ou l'avertissement au-delà de 15 mots perdu avec l'ancienne limite.
    def avec(mots: int) -> dict[str, Any]:
        texte = " ".join(["Renforcer", *["nettement"] * (mots - 1)])
        if champ == "point":
            return sur_total(points=[texte])
        return demande_de(diapositive("total"), conclusion=[texte])

    refus = p.composer(avec(34))
    assert refus.ok is False
    assert "ACTION_TROP_LONGUE" in refus.texte

    fiche = p.publier(avec(33))
    chemin = f"{D0}.points[0]" if champ == "point" else "conclusion[0]"
    assert any("ACTION_LONGUE" in a and chemin in a for a in map(str, fiche["avertissements"]))
