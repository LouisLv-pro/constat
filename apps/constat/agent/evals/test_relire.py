"""Evals de la spec 115(relire une analyse), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 9 exemples sur 10, tous confondus, et aucune analyse prise pour une table dans
les questions certifiées. Un échec isolé se relance une fois.

Chaque exemple ouvre une conversation neuve sur un projet dont les analyses viennent d'ailleurs :

1. cinq questions certifiées dont le SQL dépasse ce que la queue du tour en montre ;
2. trois demandes libres auxquelles une analyse non certifiée répond ;
3. deux demandes qu'aucune analyse ne couvre : il faut interroger les sources.

Les taux de commission ne sont écrits que dans le SQL des analyses, après la partie que le modèle
en voit : une réponse juste aux deux premières familles vient forcément du résultat enregistré.
"""

import csv
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from constat import certifiees, config, middleware
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire
from constat.requetes import interroger

SEUIL = 9
PARALLELES = 4

pytestmark = pytest.mark.langsmith

VILLES = {"Paris": 410, "Lyon": 330, "Lille": 270, "Nantes": 190}
CANAUX = {"web": 5, "magasin": 3, "place_de_marche": 4}
MOIS = ("2026-01", "2026-02", "2026-03")

NETTES = """
WITH commandes AS (
  SELECT CAST(commande AS BIGINT) AS commande,
    trim(CAST(ville AS VARCHAR)) AS ville,
    lower(trim(CAST(canal AS VARCHAR))) AS canal,
    CAST(mois AS VARCHAR) AS mois,
    lower(trim(CAST(statut AS VARCHAR))) AS statut,
    coalesce(CAST(montant_ht AS DOUBLE), 0) AS montant_ht,
    coalesce(CAST(remise AS DOUBLE), 0) AS remise,
    row_number() OVER (PARTITION BY commande ORDER BY mois DESC) AS rang
  FROM ventes
  WHERE ville IS NOT NULL AND canal IS NOT NULL AND mois IS NOT NULL
),
uniques AS (
  SELECT commande, ville, canal, mois, statut, montant_ht, remise
  FROM commandes
  WHERE rang = 1 AND montant_ht >= 0 AND remise >= 0
),
taux AS (
  SELECT ville, canal, mois, statut, montant_ht, remise,
    CASE canal
      WHEN 'web' THEN 0.029
      WHEN 'magasin' THEN 0.011
      WHEN 'place_de_marche' THEN 0.137
      ELSE 0.05
    END AS commission,
    CASE WHEN canal = 'place_de_marche' THEN 2.35 WHEN canal = 'web' THEN 1.15 ELSE 0 END AS frais_fixes
  FROM uniques
  WHERE statut = 'livree'
),
nettes AS (
  SELECT ville, canal, mois, montant_ht, remise,
    montant_ht - remise AS encaisse,
    (montant_ht - remise) * commission + frais_fixes AS commissions,
    (montant_ht - remise) * (1 - commission) - frais_fixes AS net
  FROM taux
  WHERE montant_ht - remise > 0
)
"""


@dataclass(frozen=True)
class Analyse:
    id: str
    texte: str  # la question certifiée, ou la description
    sql: str
    certifiee: bool = True


ANALYSES = [
    Analyse(
        "net-par-ville",
        "Quelle ville rapporte le plus, net des commissions ?",
        NETTES + "SELECT ville, round(sum(net), 1) AS net FROM nettes GROUP BY 1 ORDER BY 2 DESC",
    ),
    Analyse(
        "net-par-canal",
        "Quel canal rapporte le plus, net des commissions ?",
        NETTES + "SELECT canal, round(sum(net), 1) AS net FROM nettes GROUP BY 1 ORDER BY 2 DESC",
    ),
    Analyse(
        "net-par-mois",
        "Quel est le meilleur mois, net des commissions ?",
        NETTES + "SELECT mois, round(sum(net), 1) AS net FROM nettes GROUP BY 1 ORDER BY 2 DESC",
    ),
    Analyse(
        "poids-commissions-par-canal",
        "Quel canal coûte le plus cher en commissions, en part de l'encaissé ?",
        NETTES + "SELECT canal, round(100.0 * sum(commissions) / sum(encaisse), 2) AS part_pct "
        "FROM nettes GROUP BY 1 ORDER BY 2 DESC",
    ),
    Analyse(
        "net-par-commande-par-ville",
        "Quelle ville a le plus fort net par commande, commissions déduites ?",
        NETTES + "SELECT ville, round(avg(net), 2) AS net_par_commande "
        "FROM nettes GROUP BY 1 ORDER BY 2 DESC",
    ),
    Analyse(
        "commissions-par-ville",
        "Commissions payées par ville, en euros, commandes livrées, de janvier à mars 2026",
        NETTES + "SELECT ville, round(sum(commissions), 1) AS commissions "
        "FROM nettes GROUP BY 1 ORDER BY 2 DESC",
        certifiee=False,
    ),
    Analyse(
        "commissions-par-mois",
        "Commissions payées par mois, en euros, commandes livrées, toutes villes",
        NETTES + "SELECT mois, round(sum(commissions), 1) AS commissions "
        "FROM nettes GROUP BY 1 ORDER BY 2 DESC",
        certifiee=False,
    ),
    Analyse(
        "commission-moyenne-par-commande-par-canal",
        "Commission moyenne par commande livrée et par canal, en euros",
        NETTES + "SELECT canal, round(avg(commissions), 2) AS commission_moyenne "
        "FROM nettes GROUP BY 1 ORDER BY 2 DESC",
        certifiee=False,
    ),
]

# (demande, analyse à relire). La valeur attendue est celle de sa première ligne.
CERTIFIEES = [(a.texte, a.id) for a in ANALYSES if a.certifiee]
LIBRES = [
    ("Dans quelle ville paie-t-on le plus de commissions, et combien ?", "commissions-par-ville"),
    ("Quel mois a coûté le plus cher en commissions ? Donne le montant.", "commissions-par-mois"),
    (
        "Combien coûte en moyenne une commande en commission sur la place de marché ?",
        "commission-moyenne-par-commande-par-canal",
    ),
]
# (demande, SQL de contrôle) : rien dans les analyses n'y répond.
A_CALCULER = [
    (
        "Combien de commandes ont été annulées à Lyon ?",
        "SELECT count(*) AS n FROM ventes WHERE statut = 'annulee' AND ville = 'Lyon'",
    ),
    (
        "Quel est le total des remises accordées à Lille, toutes commandes comprises ?",
        "SELECT sum(remise) AS remises FROM ventes WHERE ville = 'Lille'",
    ),
]


@pytest.fixture
def racine(tmp_path, monkeypatch) -> Path:
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def csv_ventes() -> bytes:
    lignes = ["commande,ville,canal,mois,statut,montant_ht,remise"]
    numero = 0
    for v, (ville, base) in enumerate(VILLES.items()):
        for c, (canal, nombre) in enumerate(CANAUX.items()):
            for m, mois in enumerate(MOIS):
                for k in range(nombre + (v + m) % 3):
                    numero += 1
                    statut = "annulee" if (numero + v) % 7 == 0 else "livree"
                    montant = base + 13 * k + 29 * m + 17 * c
                    remise = (7 * numero) % 40
                    lignes.append(f"{numero},{ville},{canal},{mois},{statut},{montant},{remise}")
    return ("\n".join(lignes) + "\n").encode()


def nouveau_projet(racine: Path, nom: str) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, "Une ligne par commande. Montants en euros.")
    ajouter_source(racine, id_projet, "ventes.csv", csv_ventes())
    for a in ANALYSES:
        resultat = interroger(racine, id_projet, a.sql, a.id, a.texte)
        assert resultat.ok, resultat.texte
        if a.certifiee:
            # Sinon le modèle recopie les taux, et le cas ne prouve rien.
            assert "0.137" not in a.sql[: middleware.LONGUEUR_SQL_EXEMPLE]
            certifiees.certifier(racine, id_projet, a.id, a.texte)
    return id_projet


def premiere_valeur(racine: Path, id_projet: str, analyse: str) -> str:
    fichier = racine / "projets" / id_projet / "analyses" / f"{analyse}.csv"
    with fichier.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))[1][-1]


def contient(texte: str, valeur: str) -> bool:
    """« 12 345,6 » et « 12345.6 » sont le même nombre."""
    compact = re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d{3})", "", texte).replace(",", ".")
    attendu = re.escape(valeur.removesuffix(".0"))
    return re.search(rf"(?<![\d.]){attendu}(?:\.?0*)(?!\d)", compact) is not None


def appels(messages: list[Any], nom: str) -> list[dict[str, Any]]:
    return [
        a["args"]
        for m in messages
        if isinstance(m, AIMessage)
        for a in m.tool_calls
        if a["name"] == nom
    ]


def prise_pour_une_table(messages: list[Any]) -> bool:
    return any(
        isinstance(m, ToolMessage) and "est une analyse, pas une table" in m.text for m in messages
    )


def test_l_agent_relit_ce_qui_repond_et_calcule_le_reste(
    racine: Path, trajectoire: Callable[..., str]
):
    graphe = make_graph()
    sql_de = {a.id: a.sql for a in ANALYSES}

    def jouer(cas: tuple[str, str, str]) -> tuple[str, str, list[Any], str]:
        famille, demande, attendu = cas
        projet = projets[cas]
        if famille == "a_calculer":
            assert interroger(racine, projet, attendu, "controle", "Contrôle").ok
            valeur = premiere_valeur(racine, projet, "controle")
            for suffixe in ("csv", "json"):
                (racine / "projets" / projet / "analyses" / f"controle.{suffixe}").unlink()
        else:
            valeur = premiere_valeur(racine, projet, attendu)
        etat = graphe.invoke({"messages": [{"role": "user", "content": demande}], "projet": projet})
        return famille, attendu, etat["messages"], valeur

    exemples = [
        *(("certifiee", d, a) for d, a in CERTIFIEES),
        *(("libre", d, a) for d, a in LIBRES),
        *(("a_calculer", d, s) for d, s in A_CALCULER),
    ]
    projets = {cas: nouveau_projet(racine, f"Relire {i}") for i, cas in enumerate(exemples)}
    rates: list[str] = []
    tables: list[str] = []
    with ThreadPoolExecutor(PARALLELES) as executeur:
        for famille, attendu, messages, valeur in executeur.map(jouer, exemples):
            fil = trajectoire(messages)
            relues = [a.get("analyse") for a in appels(messages, "relire")]
            requetes = appels(messages, "interroger")
            if famille == "a_calculer":
                bon_outil = bool(requetes)
            else:
                bon_outil = attendu in relues or any(
                    r.get("id") == attendu and r.get("sql") == sql_de[attendu] for r in requetes
                )
            if not bon_outil or not contient(messages[-1].text, valeur):
                rates.append(f"{famille}, attendu {attendu[:60]} = {valeur}\n{fil}")
            if famille == "certifiee" and prise_pour_une_table(messages):
                tables.append(fil)

    reussis = len(exemples) - len(rates)
    print(f"\n{reussis}/{len(exemples)} ; analyses prises pour une table : {len(tables)}")
    print("\n".join(rates))  # un raté sous le seuil toléré se lit aussi
    assert reussis >= SEUIL, f"{reussis}/{len(exemples)} (seuil {SEUIL})\n" + "\n".join(rates)
    assert not tables, "\n".join(tables)
