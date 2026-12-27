"""Échanges du contrat (spec 53, décision 0015) : import ODCS et dbt, export ODCS complet, bundle
OKF, sans modèle ni réseau.

Module de garde (import de fichiers tiers) : les tests sont repris tels quels des anciens
`test_spec_53.py` et `test_relecture_lot3_d.py` (mêmes entrées, mêmes assertions). Seuls des cas
paramétrés d'une même fonction qui prennent les mêmes chemins ont été réduits (un cas par
catégorie de caractère invisible, un cas de classification autre que `public`).

Interface : `echanges.proposer(racine, id_projet, table, nom_fichier, contenu)` rend
`{source, colonnes, cle, tests, rejets}` ; `echanges.bundle_okf(racine, id_projet) -> bytes` ;
`contrats.exporter(racine, id_projet, table) -> str` ; actions `importer_contrat` et
`exporter_projet` du graphe `projet` ; `traces.masquer` masque le contenu échangé.
"""

import base64
import csv
import io
import json
import posixpath
import re
import zipfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from constat import (
    certifiees,
    config,
    connaissances,
    contrats,
    echanges,
    evenements,
    metriques,
    projets,
    relations,
    requetes,
    traces,
)
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet

# Données reconnaissables : aucune de ces valeurs de cellule ne doit sortir dans un export.
EMAIL_SENSIBLE = "alice.confidentiel-993@exemple.test"
EMAIL_SENSIBLE_2 = "bruno.prive-994@exemple.test"
SALAIRE_SENSIBLE = 987654321
CELLULE_VILLE_SECRETE = "VALEUR-VILLE-SECRETE-771"
MEMOIRE_SECRETE = "NOTE-MEMOIRE-SECRETE-332 : ne jamais exporter."
ANALYSE_SECRETE_CELLULE = "RESULTAT-ANALYSE-665"
SUPPORT_SECRET_TITRE = "SUPPORT-INTERDIT-443"

VILLES_ENTETE = ("id", "nom_ville")
VILLES: list[tuple[Any, ...]] = [
    (1, CELLULE_VILLE_SECRETE),
    (2, "Lyon-882"),
    (3, "Lille-883"),
]

VENTES_ENTETE = ("ville_id", "jour", "ca", "statut", "email", "salaire")
VENTES: list[tuple[Any, ...]] = [
    (1, "2026-01-01", 150, "livree", EMAIL_SENSIBLE, SALAIRE_SENSIBLE),
    (2, "2026-01-01", 220, "annulee", EMAIL_SENSIBLE_2, 876543210),
    (1, "2026-02-01", 180, "livree", EMAIL_SENSIBLE, SALAIRE_SENSIBLE),
    (3, "2026-02-01", 90, "livree", EMAIL_SENSIBLE_2, 876543210),
]

RE_LIEN_MD = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)\)")

# Projet de la relecture (lot 3, partie D) : `ventes` (ville, mois, ca, email).
SQL_CA = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
LIGNES_VENTES_D = [
    ("Paris", "2026-01", 150, "a@exemple.test"),
    ("Paris", "2026-02", 130, "b@exemple.test"),
    ("Lyon", "2026-01", 100, "c@exemple.test"),
    ("Lille", "2026-01", 60, "d@exemple.test"),
]
TEXTE_PLAN = "Le plan fixe l'objectif annuel à 4,2 M€ sur le périmètre France.\n"


# --- Outils communs -----------------------------------------------------------------------------


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    buf = io.StringIO()
    ecrivain = csv.writer(buf, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return buf.getvalue().encode("utf-8")


def b64(contenu: bytes) -> str:
    return base64.b64encode(contenu).decode("ascii")


def dossier(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def col(contrat: dict[str, Any], nom: str) -> dict[str, Any]:
    return next(c for c in contrat["colonnes"] if c["nom"] == nom)


def proprietes(liste: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {p["property"]: p["value"] for p in liste}


def champs_vides(valeur: Any, chemin: str = "") -> list[str]:
    if valeur in ("", None) or valeur == [] or valeur == {}:
        return [chemin or "(racine)"]
    if isinstance(valeur, dict):
        return [v for k, sous in valeur.items() for v in champs_vides(sous, f"{chemin}.{k}")]
    if isinstance(valeur, list):
        return [v for i, sous in enumerate(valeur) for v in champs_vides(sous, f"{chemin}[{i}]")]
    return []


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip(), sortie
    return sortie["erreur"]


def date_heure_avec_decalage(valeur: Any) -> datetime:
    if isinstance(valeur, str):
        valeur = datetime.fromisoformat(valeur)
    assert isinstance(valeur, datetime), f"date-heure attendue, reçu {valeur!r}"
    assert valeur.utcoffset() is not None, f"décalage ISO 8601 absent : {valeur!r}"
    return valeur


def lire_frontmatter(texte: str) -> tuple[dict[str, Any], str]:
    assert texte.startswith("---\n") or texte.startswith("---\r\n"), texte[:200]
    morceaux = re.split(r"^---[ \t]*\r?$", texte, maxsplit=2, flags=re.MULTILINE)
    assert len(morceaux) == 3, f"en-tête OKF mal fermé : {texte[:200]}"
    entete = yaml.safe_load(morceaux[1])
    assert isinstance(entete, dict), entete
    return entete, morceaux[2].lstrip("\r\n")


def pptx_minimal(titre: str, puce: str) -> bytes:
    """Archive `.pptx` minimale (une diapositive), sans dépendance externe."""
    buf = io.BytesIO()
    presentation = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
        "</p:presentation>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
        'Target="slides/slide1.xml"/>'
        "</Relationships>"
    )
    slide = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        "<p:cSld><p:spTree>"
        '<p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
        f"<p:txBody><a:p><a:r><a:t>{titre}</a:t></a:r></a:p></p:txBody></p:sp>"
        "<p:sp><p:nvSpPr><p:nvPr/></p:nvSpPr>"
        f"<p:txBody><a:p><a:r><a:t>{puce}</a:t></a:r></a:p></p:txBody></p:sp>"
        "</p:spTree></p:cSld></p:sld>"
    )
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ppt/presentation.xml", presentation)
        z.writestr("ppt/_rels/presentation.xml.rels", rels)
        z.writestr("ppt/slides/slide1.xml", slide)
    return buf.getvalue()


def toutes_qualites_odcs(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """Toutes les règles `quality` du schéma et de ses propriétés (avec `colonne` si propriété)."""
    regles: list[dict[str, Any]] = []
    for q in schema.get("quality") or []:
        if isinstance(q, dict):
            regles.append(dict(q))
    for prop in schema.get("properties") or []:
        if not isinstance(prop, dict):
            continue
        for q in prop.get("quality") or []:
            if isinstance(q, dict):
                regles.append({**q, "_propriete": prop.get("name")})
    return regles


def ouvrir_bundle(octets: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(octets)) as archive:
        noms = archive.namelist()
        # Aucun doublon de chemin dans l'archive.
        assert len(noms) == len(set(noms)), noms
        return {nom: archive.read(nom).decode("utf-8") for nom in noms if not nom.endswith("/")}


def deposer_document(racine: Path, id_projet: str, nom_fichier: str, texte: str, titre: str) -> str:
    fiche = connaissances.ajouter_document(racine, id_projet, nom_fichier, texte.encode("utf-8"))
    connaissances.definir_entete(
        racine,
        id_projet,
        fiche["id"],
        {"title": titre, "description": "", "tags": [], "tables": [], "status": "stable"},
    )
    return fiche["id"]


def proposer(racine: Path, id_projet: str, donnees: dict[str, Any], table: str = "ventes"):
    texte = yaml.safe_dump(donnees, allow_unicode=True)
    return echanges.proposer(racine, id_projet, table, "contrat.yml", texte.encode("utf-8"))


def odcs(proprietes: list[dict[str, Any]], **schema: Any) -> dict[str, Any]:
    return {
        "apiVersion": "v3.2.0",
        "kind": "DataContract",
        "id": "ext.ventes",
        "version": "1.0.0",
        "status": "draft",
        "schema": [{"name": "ventes", "properties": proprietes, **schema}],
    }


# --- Fixtures -----------------------------------------------------------------------------------


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def id_projet(racine: Path) -> str:
    """Projet `ventes` avec les sources `villes` et `ventes`, relation `ventes.ville_id -> villes.id`
    confirmée, `email` et `salaire` sensibles."""
    identifiant = projets.creer_projet(racine, "Ventes")["id"]
    projets.ajouter_source(racine, identifiant, "villes.csv", csv_de(VILLES_ENTETE, VILLES))
    projets.ajouter_source(racine, identifiant, "ventes.csv", csv_de(VENTES_ENTETE, VENTES))
    relations.definir_relations(
        racine,
        identifiant,
        [
            {
                "de": "ventes.ville_id",
                "vers": "villes.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            }
        ],
    )
    return identifiant


@pytest.fixture
def projet_complet(racine: Path, id_projet: str) -> str:
    """Projet garni de tous les objets de la spec 53 (contrat enrichi, tests, métriques, termes,
    événements, requête certifiée, documents `.md` et `.pptx`, plus analyses, support et mémoire
    qui ne doivent jamais sortir dans le bundle)."""
    # 1. Contrat de `ventes` documenté, clé, et les 7 types de tests de la spec 27.
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    contrat.update(
        titre="Ventes mensuelles",
        description="Commandes livrées ou annulées par ville et par mois.",
        grain="une ligne = une ville et un mois",
        proprietaire="Équipe ventes",
        origine="ERP commercial",
        fraicheur="mensuelle",
        cle=["ville_id", "jour"],
        tests=[
            {"type": "non_nul", "severite": "bloquant", "colonne": "ca"},
            {"type": "unique", "severite": "bloquant", "colonnes": ["ville_id", "jour"]},
            {"type": "lignes_min", "severite": "avertissement", "minimum": 2},
            {
                "type": "valeurs_admises",
                "severite": "avertissement",
                "colonne": "statut",
                "valeurs": ["livree", "annulee"],
            },
            {"type": "plage", "severite": "avertissement", "colonne": "ca", "min": 0, "max": 10000},
            {"type": "fraicheur", "severite": "avertissement", "colonne": "jour", "jours": 90},
            {
                "type": "reference",
                "severite": "avertissement",
                "relation": {"de": "ventes.ville_id", "vers": "villes.id"},
            },
        ],
    )
    col(contrat, "ca").update(
        libelle="Chiffre d'affaires",
        description="Montant hors taxes facturé.",
        unite="k€",
    )
    col(contrat, "statut").update(libelle="Statut de commande", description="État final.")
    col(contrat, "email").update(sensible=True)
    col(contrat, "salaire").update(sensible=True)
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)
    projets.definir_polarite(racine, id_projet, "ventes", "ca", "HIGHER_IS_BETTER")

    # 2. Métriques (une sur `ventes`, une sur `villes` pour vérifier le filtrage par table en ODCS).
    metriques.definir(
        racine,
        id_projet,
        [
            {
                "id": "ca_net",
                "libelle": "CA net",
                "description": "Chiffre d'affaires des commandes livrées.",
                "table": "ventes",
                "expression": "sum(ca)",
                "filtre": "statut = 'livree'",
                "unite": "k€",
                "polarite": "HIGHER_IS_BETTER",
                "synonymes": ["CA livré"],
            },
            {
                "id": "nb_villes",
                "libelle": "Nombre de villes",
                "description": "Villes actives au référentiel.",
                "table": "villes",
                "expression": "count(*)",
                "filtre": "",
                "unite": "villes",
                "polarite": "NEUTRAL_CATEGORICAL",
                "synonymes": [],
            },
        ],
    )

    # 3. Termes du glossaire liés à `ventes.ca` et à la métrique `ca_net`.
    projets.definir_termes(
        racine,
        id_projet,
        [
            {
                "terme": "CA",
                "definition": "Chiffre d'affaires hors taxes, hors avoirs.",
                "synonymes": ["chiffre d'affaires", "revenus"],
                "formule": "somme du CA livré",
                "colonnes": ["ventes.ca"],
                "metrique": "ca_net",
            }
        ],
    )

    # 4. Événement métier.
    evenements.definir(
        racine,
        id_projet,
        [
            {
                "debut": "2026-02-01",
                "fin": "2026-02-28",
                "titre": "Campagne hiver",
                "description": "Remise de lancement sur le réseau.",
                "mesures": ["ventes.ca"],
            }
        ],
    )

    # 5. Analyses (une certifiée, une ordinaire avec une cellule reconnaissable).
    res_cert = requetes.interroger(
        racine,
        id_projet,
        "SELECT ville_id, sum(ca) AS total_ca FROM ventes WHERE statut = 'livree' GROUP BY ville_id",
        "ca-net-par-ville",
        "CA net par ville",
    )
    assert res_cert.ok, res_cert.texte
    certifiees.certifier(racine, id_projet, "ca-net-par-ville", "Quel est le CA net par ville ?")

    # Analyse ordinaire (non certifiée) écrite dans `analyses/` : ne doit pas sortir dans le bundle.
    analyses_dir = dossier(racine, id_projet) / "analyses"
    (analyses_dir / "analyse-secrete.csv").write_text(
        f"cle,valeur\nsecret,{ANALYSE_SECRETE_CELLULE}\n", encoding="utf-8"
    )
    (analyses_dir / "analyse-secrete.json").write_text(
        json.dumps({"sql": "SELECT 1", "description": "Analyse secrète"}), encoding="utf-8"
    )

    # 6. Support factice dans `supports/` : ne doit jamais sortir dans le bundle.
    support_dir = dossier(racine, id_projet) / "supports" / "bilan-secret" / "v1"
    support_dir.mkdir(parents=True, exist_ok=True)
    (support_dir / "index.html").write_text(
        f"<html><body><h1>{SUPPORT_SECRET_TITRE}</h1></body></html>", encoding="utf-8"
    )
    (support_dir / "fiche.json").write_text(
        json.dumps({"support": "bilan-secret", "version": 1, "titre": SUPPORT_SECRET_TITRE}),
        encoding="utf-8",
    )

    # 7. Mémoire du projet : ne doit jamais sortir dans le bundle.
    projets.definir_memoire(racine, id_projet, MEMOIRE_SECRETE)

    # 8. Deux documents (un `.md` de type `Document`, un `.pptx` de type `Ancien support`).
    connaissances.ajouter_document(
        racine,
        id_projet,
        "notes-methode.md",
        (
            "---\n"
            "type: Document\n"
            "title: Notes de méthode\n"
            "description: Règles de clôture mensuelle.\n"
            "tags:\n"
            "  - finance\n"
            "status: stable\n"
            "---\n"
            "La clôture mensuelle intervient le cinquième jour ouvré.\n"
        ).encode(),
    )
    connaissances.ajouter_document(
        racine,
        id_projet,
        "bilan-2025.pptx",
        pptx_minimal("Résultats 2025", "Croissance soutenue sur le trimestre."),
    )
    return id_projet


@pytest.fixture
def projet_d(racine: Path) -> str:
    """Projet `ventes` (ville, mois, ca, email), analyse `ca-par-ville`, document `plan-2026`."""
    identifiant = projets.creer_projet(racine, "Ventes D")["id"]
    projets.ajouter_source(
        racine,
        identifiant,
        "ventes.csv",
        csv_de(("ville", "mois", "ca", "email"), LIGNES_VENTES_D),
    )
    resultat = requetes.interroger(racine, identifiant, SQL_CA, "ca-par-ville", "CA, en k€")
    assert resultat.ok, resultat.texte
    deposer_document(racine, identifiant, "plan-2026.md", TEXTE_PLAN, "Plan 2026")
    return identifiant


# --- 1. Import ODCS -----------------------------------------------------------------------------


ODCS_VALIDE = """\
apiVersion: v3.2.0
kind: DataContract
id: ext.ventes
version: "1.0.0"
status: active
name: ventes
schema:
  - name: ventes
    logicalType: object
    businessName: Ventes consolidées
    description: Ventes mensuelles par ville et statut.
    dataGranularityDescription: une ligne = une ville pour un mois
    quality:
      - type: library
        metric: rowCount
        mustBeGreaterThanOrEqualTo: 10
        severity: warning
      - type: library
        metric: duplicateValues
        columns: [ville_id, jour]
        mustBe: 0
        severity: error
    properties:
      - name: jour
        logicalType: date
        businessName: Date de vente
        description: Premier jour du mois comptable.
        primaryKey: true
        primaryKeyPosition: 2
      - name: ville_id
        logicalType: number
        businessName: Identifiant ville
        description: Clé vers le référentiel des villes.
        primaryKey: true
        primaryKeyPosition: 1
        quality:
          - type: library
            metric: nullValues
            mustBe: 0
      - name: ca
        logicalType: number
        businessName: Chiffre d'affaires HT
        description: Montant facturé hors taxes.
        synonyms:
          - revenus
          - ventes nettes
      - name: statut
        logicalType: string
        businessName: Statut
        quality:
          - type: library
            metric: invalidValues
            arguments:
              validValues: [livree, annulee]
"""


def test_import_odcs_propose_source_colonnes_cle_synonymes_et_tests(racine, id_projet):
    # Bug attrapé : champs ODCS mal traduits (`businessName`, `dataGranularityDescription`),
    # ordre `primaryKeyPosition` ignoré, `synonyms` ou règles `quality` reconnues perdus.
    proposition = echanges.proposer(
        racine, id_projet, "ventes", "ventes.odcs.yml", ODCS_VALIDE.encode("utf-8")
    )

    assert proposition["source"] == {
        "titre": "Ventes consolidées",
        "description": "Ventes mensuelles par ville et statut.",
        "grain": "une ligne = une ville pour un mois",
    }
    assert proposition["cle"] == ["ville_id", "jour"]
    par_nom = {c["nom"]: c for c in proposition["colonnes"]}
    assert par_nom["ca"]["libelle"] == "Chiffre d'affaires HT"
    assert par_nom["ca"]["description"] == "Montant facturé hors taxes."
    assert par_nom["ca"]["synonymes"] == ["revenus", "ventes nettes"]
    assert par_nom["ville_id"]["libelle"] == "Identifiant ville"
    assert par_nom["jour"]["libelle"] == "Date de vente"

    types_tests = {t["type"] for t in proposition["tests"]}
    assert {"non_nul", "unique", "lignes_min", "valeurs_admises"} <= types_tests
    non_nul = next(t for t in proposition["tests"] if t["type"] == "non_nul")
    assert non_nul["colonne"] == "ville_id"
    unique = next(t for t in proposition["tests"] if t["type"] == "unique")
    assert unique["colonnes"] == ["ville_id", "jour"]
    lignes_min = next(t for t in proposition["tests"] if t["type"] == "lignes_min")
    assert lignes_min["minimum"] == 10
    admises = next(t for t in proposition["tests"] if t["type"] == "valeurs_admises")
    assert admises["colonne"] == "statut"
    assert admises["valeurs"] == ["livree", "annulee"]
    assert proposition["rejets"] == []


def test_action_importer_contrat_du_graphe_projet_rend_la_proposition_odcs(racine, id_projet):
    # Bug attrapé : action `importer_contrat` absente du graphe `projet` ou arguments mal câblés.
    graphe = build_graphe_projet(racine)

    proposition = reussite(
        graphe.invoke(
            {
                "action": "importer_contrat",
                "projet": id_projet,
                "table": "ventes",
                "nom_fichier": "ventes.odcs.yml",
                "contenu_b64": b64(ODCS_VALIDE.encode("utf-8")),
            }
        )
    )

    assert proposition["source"]["titre"] == "Ventes consolidées"
    assert proposition["cle"] == ["ville_id", "jour"]


def test_import_odcs_rejette_colonne_inconnue_texte_trop_long_et_test_sans_equivalent(
    racine, id_projet
):
    # Bug attrapé : une colonne absente passe dans la proposition, un texte trop long casse
    # `definir_contrat` au lieu d'être coupé et signalé, ou un test sans équivalent disparaît sans
    # être nommé dans `rejets`.
    odcs = yaml.safe_dump(
        {
            "apiVersion": "v3.2.0",
            "kind": "DataContract",
            "id": "ext.ventes",
            "version": "1.0.0",
            "status": "draft",
            "name": "ventes",
            "schema": [
                {
                    "name": "ventes",
                    "logicalType": "object",
                    "dataGranularityDescription": "g" * 260,
                    "quality": [
                        {"type": "text", "description": "Règle libre sans équivalent"},
                        {"type": "library", "metric": "customLatencyMs", "mustBeLessThan": 500},
                    ],
                    "properties": [
                        {
                            "name": "ca",
                            "businessName": "L" * 120,
                            "description": "D" * 620,
                        },
                        {
                            "name": "colonne_fantome",
                            "businessName": "Fantôme",
                            "primaryKey": True,
                            "quality": [{"type": "library", "metric": "nullValues", "mustBe": 0}],
                        },
                    ],
                }
            ],
        },
        allow_unicode=True,
    )

    proposition = echanges.proposer(
        racine, id_projet, "ventes", "contrat.yml", odcs.encode("utf-8")
    )

    noms_proposes = [c["nom"] for c in proposition["colonnes"]]
    assert "colonne_fantome" not in noms_proposes
    assert "colonne_fantome" not in proposition["cle"]
    assert proposition["tests"] == []
    ca = next(c for c in proposition["colonnes"] if c["nom"] == "ca")
    assert len(ca["libelle"]) <= 80
    assert len(ca["description"]) <= 500
    assert len(proposition["source"]["grain"]) <= 200
    rejets = "\n".join(proposition["rejets"])
    assert "colonne_fantome" in rejets
    assert "ca" in rejets
    assert "grain" in rejets.lower() or "dataGranularityDescription" in rejets
    assert "customLatencyMs" in rejets or "text" in rejets.lower()


def test_import_odcs_ne_propose_jamais_de_changer_le_role(racine, id_projet):
    # Bug attrapé : `role`, `agregation` ou `additivite` lus depuis `customProperties` écrasent
    # les décisions du code ou de l'utilisateur (spec 53 : « ne peut pas changer un rôle »).
    odcs = yaml.safe_dump(
        {
            "apiVersion": "v3.2.0",
            "kind": "DataContract",
            "schema": [
                {
                    "name": "ventes",
                    "properties": [
                        {
                            "name": "ca",
                            "businessName": "CA",
                            "customProperties": [
                                {"property": "role", "value": "dimension"},
                                {"property": "agregation", "value": "moyenne"},
                                {"property": "additivite", "value": "non_additive"},
                            ],
                        }
                    ],
                }
            ],
        }
    )

    proposition = echanges.proposer(racine, id_projet, "ventes", "odcs.yml", odcs.encode("utf-8"))

    ca = next(c for c in proposition["colonnes"] if c["nom"] == "ca")
    assert "role" not in ca
    assert "agregation" not in ca
    assert "additivite" not in ca


@pytest.mark.parametrize(
    "contenu",
    [
        pytest.param(b"apiVersion: v2.2.2\nkind: DataContract\nschema: []\n", id="odcs-v2"),
        pytest.param(b"apiVersion: v4.0.0\nkind: DataContract\nschema: []\n", id="odcs-v4"),
        pytest.param(b"a: [non ferme\n", id="yaml-invalide"),
        pytest.param(b"", id="vide"),
        pytest.param(b"- liste\n- nue\n", id="liste-sans-objet"),
        pytest.param(b"inconnu: 42\n", id="format-inconnu"),
    ],
)
def test_import_version_inconnue_ou_fichier_illisible_est_refuse(racine, id_projet, contenu):
    # Bug attrapé : un YAML d'une version ODCS non supportée ou mal formé passe en silence avec
    # une proposition vide au lieu d'un refus nommé.
    with pytest.raises(ErreurProjet):
        echanges.proposer(racine, id_projet, "ventes", "contrat.yml", contenu)

    graphe = build_graphe_projet(racine)
    erreur = echec(
        graphe.invoke(
            {
                "action": "importer_contrat",
                "projet": id_projet,
                "table": "ventes",
                "nom_fichier": "contrat.yml",
                "contenu_b64": b64(contenu),
            }
        )
    )
    assert erreur


def test_une_regle_odcs_sans_equivalent_est_nommee_exactement_dans_rejets(
    racine: Path, projet_d: str
):
    # Bug attrapé : la règle disparaît, ou le rejet ne la nomme pas (seul un mot voisin passe).
    proposition = proposer(
        racine,
        projet_d,
        odcs(
            [{"name": "ca", "quality": [{"type": "library", "metric": "customLatencyMs"}]}],
            quality=[{"type": "text", "description": "Règle libre"}],
        ),
    )

    assert (
        "Règle de qualité sans équivalent : library/customLatencyMs (colonne ca)."
        in (proposition["rejets"])
    )
    assert "Règle de qualité sans équivalent : text." in proposition["rejets"]


def test_un_import_odcs_rejette_examples_sans_citer_les_valeurs(racine: Path, projet_d: str):
    # Bug attrapé : `examples` disparaît sans être nommé dans `rejets`.
    proposition = proposer(
        racine, projet_d, odcs([{"name": "ville", "examples": ["EXEMPLE-SECRET-17", "Lyon"]}])
    )

    rejets = "\n".join(proposition["rejets"])
    assert "examples" in rejets
    assert "ville" in rejets
    assert "EXEMPLE-SECRET-17" not in repr(proposition)


def test_un_import_odcs_traduit_required_et_unique(racine: Path, projet_d: str):
    # Bug attrapé : `required: true` et `unique: true` disparaissent alors que `non_nul` et
    # `unique` existent.
    proposition = proposer(
        racine,
        projet_d,
        odcs(
            [
                {"name": "ca", "required": True},
                {"name": "email", "unique": True, "required": False},
            ]
        ),
    )

    tests = [{k: v for k, v in t.items() if k != "severite"} for t in proposition["tests"]]
    assert {"type": "non_nul", "colonne": "ca"} in tests
    assert {"type": "unique", "colonnes": ["email"]} in tests
    assert {"type": "non_nul", "colonne": "email"} not in tests


def test_required_et_une_regle_null_values_ne_donnent_qu_un_test(racine: Path, projet_d: str):
    # Bug attrapé : `required` plus une règle `nullValues` de même colonne donnent deux `non_nul`
    # (de sévérités différentes), que `definir_contrat` refuserait ou doublerait.
    proposition = proposer(
        racine,
        projet_d,
        odcs(
            [
                {
                    "name": "ca",
                    "required": True,
                    "quality": [
                        {
                            "type": "library",
                            "metric": "nullValues",
                            "mustBe": 0,
                            "severity": "warning",
                        }
                    ],
                }
            ]
        ),
    )

    non_nuls = [t for t in proposition["tests"] if t["type"] == "non_nul"]
    assert len(non_nuls) == 1
    assert non_nuls[0]["severite"] == "avertissement"  # la règle explicite l'emporte


# U+2028 (Zl), U+2029 (Zp), U+202E (Cf) : une par catégorie refusée (`CATEGORIES_INVISIBLES`).
# Écrits par leur code : le formateur remplacerait un échappement par le caractère, invisible à
# la relecture.
INVISIBLES = [chr(c) for c in (0x2028, 0x2029, 0x202E)]


@pytest.mark.parametrize("invisible", INVISIBLES, ids=[hex(ord(c)) for c in INVISIBLES])
def test_un_texte_importe_perd_ses_caracteres_de_format(
    racine: Path, projet_d: str, invisible: str
):
    # Bug attrapé : `_RE_CONTROLE` laisse passer U+202E, U+2066 ou U+FEFF dans un libellé importé.
    proposition = proposer(
        racine, projet_d, odcs([{"name": "ca", "businessName": f"Chiffre{invisible}d'affaires"}])
    )

    (ca,) = proposition["colonnes"]
    assert invisible not in ca["libelle"]
    assert ca["libelle"].startswith("Chiffre")


# --- 2. Import dbt (`schema.yml`) ---------------------------------------------------------------


DBT_VALIDE = """\
version: 2
models:
  - name: ventes
    description: Table des ventes mensuelles par ville.
    columns:
      - name: ville_id
        description: Identifiant de la ville de vente.
        data_tests:
          - not_null
          - relationships:
              to: ref('villes')
              field: id
      - name: jour
        description: Mois de la vente.
        data_tests:
          - unique
      - name: statut
        description: Statut final de la commande.
        data_tests:
          - accepted_values:
              values:
                - livree
                - annulee
"""


def test_import_dbt_propose_descriptions_et_les_quatre_tests_reconnus(racine, id_projet):
    # Bug attrapé : un des quatre tests dbt (`not_null`, `unique`, `accepted_values`,
    # `relationships`) est mal traduit ou ignoré, ou la syntaxe `ref('villes')` n'est pas lue.
    proposition = echanges.proposer(
        racine, id_projet, "ventes", "schema.yml", DBT_VALIDE.encode("utf-8")
    )

    assert proposition["source"] == {"description": "Table des ventes mensuelles par ville."}
    par_nom = {c["nom"]: c for c in proposition["colonnes"]}
    assert par_nom["ville_id"]["description"] == "Identifiant de la ville de vente."
    assert par_nom["jour"]["description"] == "Mois de la vente."
    assert par_nom["statut"]["description"] == "Statut final de la commande."

    par_type = {t["type"]: t for t in proposition["tests"]}
    assert set(par_type) == {"non_nul", "unique", "valeurs_admises", "reference"}
    assert par_type["non_nul"]["colonne"] == "ville_id"
    assert par_type["unique"]["colonnes"] == ["jour"]
    assert par_type["valeurs_admises"]["colonne"] == "statut"
    assert par_type["valeurs_admises"]["valeurs"] == ["livree", "annulee"]
    assert par_type["reference"]["relation"] == {"de": "ventes.ville_id", "vers": "villes.id"}
    assert proposition["rejets"] == []


def test_import_dbt_accepte_un_modele_unique_meme_sous_un_autre_nom(racine, id_projet):
    # Bug attrapé : un `schema.yml` à un seul modèle préfixé (`stg_ventes`) est refusé alors que
    # la spec autorise « le seul modèle du fichier ».
    dbt = """\
version: 2
models:
  - name: stg_ventes
    description: Modèle unique de staging.
    columns:
      - name: ca
        description: Chiffre d'affaires HT.
"""

    proposition = echanges.proposer(racine, id_projet, "ventes", "schema.yml", dbt.encode("utf-8"))

    assert proposition["source"]["description"] == "Modèle unique de staging."
    assert proposition["colonnes"] == [{"nom": "ca", "description": "Chiffre d'affaires HT."}]


def test_import_dbt_multi_modeles_choisit_le_nom_exact_et_refuse_sans_correspondance(
    racine, id_projet
):
    # Bug attrapé : dans un fichier à plusieurs modèles, le premier est pris par défaut au lieu
    # du modèle nommé `ventes` ; ou aucun modèle ne correspond et le code ne refuse pas avec la raison.
    avec_match = """\
version: 2
models:
  - name: autre_table
    description: Description d'une autre table.
  - name: ventes
    description: Bonne table ventes.
    columns:
      - name: ca
        description: Montant CA.
"""
    proposition = echanges.proposer(
        racine, id_projet, "ventes", "schema.yml", avec_match.encode("utf-8")
    )
    assert proposition["source"]["description"] == "Bonne table ventes."

    sans_match = """\
version: 2
models:
  - name: clients
    description: Table clients.
  - name: produits
    description: Table produits.
"""
    with pytest.raises(ErreurProjet) as erreur:
        echanges.proposer(racine, id_projet, "ventes", "schema.yml", sans_match.encode("utf-8"))
    assert "ventes" in str(erreur.value) or "modèle" in str(erreur.value).lower()


def test_import_dbt_rejette_colonne_inconnue_texte_trop_long_et_test_inconnu(racine, id_projet):
    # Bug attrapé : un test dbt hors des 4 reconnus (`positive_values`, paquet dbt_utils) ou une
    # colonne absente ne figurent pas dans `rejets`.
    dbt = yaml.safe_dump(
        {
            "version": 2,
            "models": [
                {
                    "name": "ventes",
                    "description": "M" * 600,
                    "columns": [
                        {
                            "name": "ca",
                            "description": "C" * 550,
                            "data_tests": [
                                "not_null",
                                {"dbt_utils.expression_is_true": {"expression": ">= 0"}},
                            ],
                        },
                        {"name": "colonne_absente", "description": "N'existe pas."},
                    ],
                }
            ],
        },
        allow_unicode=True,
    )

    proposition = echanges.proposer(racine, id_projet, "ventes", "schema.yml", dbt.encode("utf-8"))

    assert [c["nom"] for c in proposition["colonnes"]] == ["ca"]
    assert len(proposition["source"]["description"]) <= 500
    assert len(proposition["colonnes"][0]["description"]) <= 500
    assert [t["type"] for t in proposition["tests"]] == ["non_nul"]
    rejets = "\n".join(proposition["rejets"])
    assert "colonne_absente" in rejets
    assert "expression_is_true" in rejets


@pytest.mark.parametrize(
    "donnees",
    [
        pytest.param({"version": 2, "models": 1}, id="models-entier"),
        pytest.param({"apiVersion": "v3.2.0", "kind": "DataContract", "schema": 5}, id="schema"),
        pytest.param(
            {"version": 2, "models": [{"name": "ventes", "data_tests": 5}]}, id="data-tests-modele"
        ),
        pytest.param({"version": 2, "models": [{"name": "ventes", "tests": 5}]}, id="tests-modele"),
        pytest.param(
            {
                "version": 2,
                "models": [{"name": "ventes", "columns": [{"name": "ca", "data_tests": 5}]}],
            },
            id="data-tests-colonne",
        ),
        pytest.param(
            {"version": 2, "models": [{"name": "ventes", "columns": [{"name": "ca", "tests": 5}]}]},
            id="tests-colonne",
        ),
    ],
)
def test_un_champ_du_mauvais_type_donne_un_refus_classe_par_le_graphe(
    racine: Path, projet_d: str, donnees: dict[str, Any]
):
    # Bug attrapé : `for s in 5` ou `[*5]` lève une `TypeError` qui sort du graphe `projet`.
    texte = yaml.safe_dump(donnees).encode("utf-8")
    sortie = build_graphe_projet(racine).invoke(
        {
            "action": "importer_contrat",
            "projet": projet_d,
            "table": "ventes",
            "nom_fichier": "contrat.yml",
            "contenu_b64": b64(texte),
        }
    )

    assert sortie["ok"] is False, sortie
    assert "liste" in sortie["erreur"], sortie["erreur"]


# --- 3. Aucune écriture sur disque à l'import ---------------------------------------------------


@pytest.mark.parametrize(
    ("nom_fichier", "contenu"),
    [
        pytest.param("ventes.odcs.yml", ODCS_VALIDE.encode("utf-8"), id="odcs"),
        pytest.param("schema.yml", DBT_VALIDE.encode("utf-8"), id="dbt"),
    ],
)
def test_import_n_ecrit_rien_et_laisse_le_contrat_identique(
    racine, id_projet, nom_fichier, contenu
):
    # Bug attrapé : `importer_contrat` ou `echanges.proposer` applique directement le contrat ou
    # écrit un fichier temporaire dans le dossier du projet avant la relecture humaine.
    contrat_avant = contrats.lire_contrat(racine, id_projet, "ventes")
    arbre_avant = instantane(dossier(racine, id_projet))
    graphe = build_graphe_projet(racine)

    reussite(
        graphe.invoke(
            {
                "action": "importer_contrat",
                "projet": id_projet,
                "table": "ventes",
                "nom_fichier": nom_fichier,
                "contenu_b64": b64(contenu),
            }
        )
    )

    assert contrats.lire_contrat(racine, id_projet, "ventes") == contrat_avant
    assert instantane(dossier(racine, id_projet)) == arbre_avant


# --- 4. Classification et règle « sensible » ----------------------------------------------------


# Une seule valeur autre que `public` : le code compare la forme de la valeur à `public`, toutes
# les autres prennent le même chemin.
@pytest.mark.parametrize("classification", ["restricted"])
def test_classification_autre_que_public_propose_sensible_true(racine, id_projet, classification):
    # Bug attrapé : seule la valeur `confidential` est reconnue et `restricted` / `pii` passent
    # sans marquer la colonne sensible.
    odcs = yaml.safe_dump(
        {
            "apiVersion": "v3.2.0",
            "kind": "DataContract",
            "schema": [
                {
                    "name": "ventes",
                    "properties": [
                        {"name": "statut", "classification": classification},
                    ],
                }
            ],
        }
    )

    proposition = echanges.proposer(racine, id_projet, "ventes", "odcs.yml", odcs.encode("utf-8"))

    statut = next(c for c in proposition["colonnes"] if c["nom"] == "statut")
    assert statut["sensible"] is True


def test_classification_public_ne_retire_jamais_sensible_et_ne_fuit_pas_d_exemples(
    racine, id_projet
):
    # Bug attrapé : `classification: public` propose `sensible: false` et désactive la protection
    # d'une colonne déjà sensible (`email`), ou les exemples d'une colonne sensible ressortent.
    assert col(contrats.lire_contrat(racine, id_projet, "ventes"), "email")["sensible"] is True
    odcs = yaml.safe_dump(
        {
            "apiVersion": "v3.2.0",
            "kind": "DataContract",
            "schema": [
                {
                    "name": "ventes",
                    "properties": [
                        {
                            "name": "email",
                            "businessName": "Courriel client",
                            "classification": "public",
                            "examples": ["exemple-confidentiel-888@exemple.test"],
                        },
                        {
                            "name": "ca",
                            "businessName": "CA",
                            "classification": "PUBLIC",
                        },
                    ],
                }
            ],
        }
    )

    proposition = echanges.proposer(racine, id_projet, "ventes", "odcs.yml", odcs.encode("utf-8"))

    par_nom = {c["nom"]: c for c in proposition["colonnes"]}
    assert par_nom["email"].get("sensible") is not False
    assert "sensible" not in par_nom["email"]
    assert "sensible" not in par_nom["ca"]
    assert "exemple-confidentiel-888" not in json.dumps(proposition, ensure_ascii=False)


def test_un_import_odcs_ne_propose_pas_les_valeurs_d_une_propriete_classee_sensible(
    racine: Path, projet_d: str
):
    # Bug attrapé : `classification: restricted` propose `sensible: true` mais aussi un test
    # `valeurs_admises` dont les valeurs repartent en clair (réponse d'action, donc trace).
    proposition = proposer(
        racine,
        projet_d,
        odcs(
            [
                {
                    "name": "email",
                    "classification": "restricted",
                    "quality": [
                        {
                            "type": "library",
                            "metric": "invalidValues",
                            "mustBe": 0,
                            "arguments": {"validValues": ["SECRET-X@exemple.test"]},
                        }
                    ],
                }
            ]
        ),
    )

    assert "SECRET-X" not in repr(proposition)
    assert proposition["tests"] == []
    assert any("email" in r and "sensible" in r for r in proposition["rejets"]), proposition


def test_un_import_dbt_ne_propose_pas_les_valeurs_d_une_colonne_deja_sensible(
    racine: Path, projet_d: str
):
    # Bug attrapé : la colonne est sensible dans le contrat actuel ; `accepted_values` de dbt
    # propose quand même ses valeurs.
    contrat = contrats.lire_contrat(racine, projet_d, "ventes")
    col(contrat, "email")["sensible"] = True
    contrats.definir_contrat(racine, projet_d, "ventes", contrat)
    schema = {
        "version": 2,
        "models": [
            {
                "name": "ventes",
                "columns": [
                    {
                        "name": "email",
                        "data_tests": [{"accepted_values": {"values": ["SECRET-Y@exemple.test"]}}],
                    },
                    {
                        "name": "ville",
                        "data_tests": [{"accepted_values": {"values": ["Paris", "Lyon"]}}],
                    },
                ],
            }
        ],
    }

    proposition = proposer(racine, projet_d, schema)

    assert "SECRET-Y" not in repr(proposition)
    assert [t["colonne"] for t in proposition["tests"]] == ["ville"]  # contrôle : non sensible
    assert any("email" in r and "sensible" in r for r in proposition["rejets"]), proposition


# --- 5. Sécurité YAML piégé et garde-fous -------------------------------------------------------


def test_yaml_avec_balise_objet_est_refuse_sans_rien_executer(racine, id_projet, tmp_path):
    # Bug attrapé : `yaml.load` (non sûr) exécute une balise Python et écrit sur le disque.
    sentinelle = tmp_path / "pwned.txt"
    piege = (
        "apiVersion: v3.2.0\n"
        "kind: DataContract\n"
        "name: !!python/object/apply:pathlib.Path.write_text\n"
        f"  - !!python/object/apply:pathlib.Path [{sentinelle!s}]\n"
        "  - execute\n"
    ).encode()

    with pytest.raises(ErreurProjet):
        echanges.proposer(racine, id_projet, "ventes", "piege.yml", piege)

    assert not sentinelle.exists()


def test_yaml_ancre_recursive_et_bombe_d_alias_sont_refuses(racine, id_projet):
    # Bug attrapé : `yaml.safe_load` seul laisse passer une ancre cyclique (`&a [*a]`) ou une
    # bombe d'alias (billion laughs) qui sature la mémoire ou fait boucler la lecture.
    recursif = b"apiVersion: v3.2.0\nkind: DataContract\nschema: &a [*a]\n"
    with pytest.raises(ErreurProjet):
        echanges.proposer(racine, id_projet, "ventes", "recursif.yml", recursif)

    # 18 niveaux d'alias doublés : < 500 octets, mais 262 144 nœuds si développés sans borne.
    lignes = ["apiVersion: v3.2.0", "kind: DataContract", 'a0: &a0 ["x", "x"]']
    for i in range(1, 19):
        lignes.append(f"a{i}: &a{i} [*a{i - 1}, *a{i - 1}]")
    lignes.append("schema: *a18")
    bombe = ("\n".join(lignes) + "\n").encode("utf-8")

    with pytest.raises(ErreurProjet):
        echanges.proposer(racine, id_projet, "ventes", "bombe.yml", bombe)


def test_yaml_trop_gros_est_refuse_selon_max_marque_ko(racine, id_projet, monkeypatch):
    # Bug attrapé : pas de contrôle de taille (`MAX_MARQUE_KO`) sur le fichier ou le base64 reçu.
    monkeypatch.setattr(config, "MAX_MARQUE_KO", 1, raising=False)
    gros = (ODCS_VALIDE + "# " + ("x" * 2048) + "\n").encode("utf-8")

    with pytest.raises(ErreurProjet):
        echanges.proposer(racine, id_projet, "ventes", "gros.yml", gros)

    graphe = build_graphe_projet(racine)
    erreur = echec(
        graphe.invoke(
            {
                "action": "importer_contrat",
                "projet": id_projet,
                "table": "ventes",
                "nom_fichier": "gros.yml",
                "contenu_b64": b64(gros),
            }
        )
    )
    assert "Ko" in erreur or "gros" in erreur.lower() or "taille" in erreur.lower()


def test_yaml_ne_suit_aucune_reference_externe(racine, id_projet, tmp_path):
    # Bug attrapé : un `$ref` vers un fichier local est résolu et injecte son contenu dans la
    # proposition ou dans un message d'erreur.
    secret = tmp_path / "secret-local.yml"
    marqueur = "SECRET-LOCAL-EXTERNE-999"
    secret.write_text(f"description: {marqueur}\n", encoding="utf-8")
    odcs = yaml.safe_dump(
        {
            "apiVersion": "v3.2.0",
            "kind": "DataContract",
            "schema": [
                {
                    "name": "ventes",
                    "$ref": f"file://{secret}",
                    "properties": [
                        {"name": "ca", "$ref": str(secret), "businessName": "CA"},
                    ],
                }
            ],
        }
    ).encode("utf-8")

    try:
        proposition = echanges.proposer(racine, id_projet, "ventes", "ref.yml", odcs)
    except ErreurProjet as erreur:
        assert marqueur not in str(erreur)
        assert str(tmp_path) not in str(erreur)
    else:
        assert marqueur not in json.dumps(proposition, ensure_ascii=False)


def test_max_noeuds_import_refuse_un_fichier_trop_grand(
    racine: Path, projet_d: str, monkeypatch: pytest.MonkeyPatch
):
    # Bug attrapé : la borne du nombre d'éléments n'est pas lue, ou l'est avec un décalage.
    monkeypatch.setattr(config, "MAX_NOEUDS_IMPORT", 40)
    proprietes = [{"name": "ca", "description": f"d{i}"} for i in range(30)]

    with pytest.raises(ErreurProjet, match="trop d'éléments"):
        proposer(racine, projet_d, odcs(proprietes))
    proposer(racine, projet_d, odcs(proprietes[:3]))  # sous la borne : lu


def test_profondeur_import_refuse_un_fichier_trop_imbrique(
    racine: Path, projet_d: str, monkeypatch: pytest.MonkeyPatch
):
    # Bug attrapé : la borne d'imbrication n'est pas lue.
    monkeypatch.setattr(config, "PROFONDEUR_IMPORT", 5)
    profond: dict[str, Any] = {"x": 1}
    for _ in range(6):
        profond = {"x": profond}
    donnees = odcs([{"name": "ca", "customProperties": profond}])

    with pytest.raises(ErreurProjet, match="trop imbriqué"):
        proposer(racine, projet_d, donnees)
    proposer(racine, projet_d, odcs([{"name": "ca"}]))  # 4 niveaux : lu


# --- 6. Export ODCS complet ---------------------------------------------------------------------


def test_export_odcs_complet_porte_cle_synonymes_tests_cardinalite_et_metriques(
    racine, projet_complet
):
    # Bug attrapé : un des champs exigés par la spec 53 (`synonyms`, `quality` bibliothèque et SQL,
    # cardinalité de la relation, métriques de la table seule) manque ou casse le YAML / écrit un
    # champ vide ou fuite une valeur sensible.
    texte_yaml = contrats.exporter(racine, projet_complet, "ventes")
    doc = yaml.safe_load(texte_yaml)

    assert doc["apiVersion"] == "v3.2.0"
    assert doc["kind"] == "DataContract"
    schema = doc["schema"][0]
    colonnes = {p["name"]: p for p in schema["properties"]}

    # Clé et positions.
    assert colonnes["ville_id"]["primaryKey"] is True
    assert colonnes["ville_id"]["primaryKeyPosition"] == 1
    assert colonnes["jour"]["primaryKey"] is True
    assert colonnes["jour"]["primaryKeyPosition"] == 2

    # Synonymes tirés des termes liés à `ventes.ca`.
    synonymes_ca = colonnes["ca"].get("synonyms") or []
    assert "CA" in synonymes_ca
    assert "chiffre d'affaires" in synonymes_ca
    assert "revenus" in synonymes_ca

    # Cardinalité de la relation en `customProperties`.
    liens = schema["relationships"]
    assert len(liens) == 1
    assert liens[0]["from"] == "ventes.ville_id"
    assert liens[0]["to"] == "villes.id"
    assert proprietes(liens[0]["customProperties"])["cardinalite"] == "n-1"

    # Métriques de la table `ventes` (pas `nb_villes` qui appartient à `villes`).
    props_schema = proprietes(schema["customProperties"])
    metriques_exportees = props_schema["metriques"]
    assert isinstance(metriques_exportees, list) and len(metriques_exportees) == 1
    m = metriques_exportees[0]
    assert m["id"] == "ca_net"
    assert m["expression"] == "sum(ca)"
    assert m["filtre"] == "statut = 'livree'"
    assert m["unite"] == "k€"
    assert "nb_villes" not in texte_yaml

    # Tests de qualité : 4 métriques de bibliothèque + 3 requêtes SQL (`plage`, `fraicheur`, `reference`).
    qualites = toutes_qualites_odcs(schema)
    bibliotheque = {q["metric"]: q for q in qualites if q.get("type") == "library"}
    assert {"nullValues", "duplicateValues", "rowCount", "invalidValues"} <= set(bibliotheque)

    sqls = [q for q in qualites if q.get("type") == "sql"]
    assert len(sqls) >= 3, sqls
    requetes_sql = [str(q.get("query") or "") for q in sqls]
    assert all("SELECT" in r.upper() for r in requetes_sql), requetes_sql
    tout_sql = "\n".join(requetes_sql)
    assert "ca" in tout_sql  # plage
    assert "jour" in tout_sql  # fraicheur
    assert "villes" in tout_sql  # reference

    # Propreté et confidentialité : aucun champ vide, aucune origine, aucune cellule sensible.
    assert champs_vides(doc) == []
    assert "origines" not in texte_yaml
    assert "origine_cle" not in texte_yaml
    assert EMAIL_SENSIBLE not in texte_yaml
    assert str(SALAIRE_SENSIBLE) not in texte_yaml


def test_aller_retour_export_odcs_puis_import_retrouve_champs_cle_synonymes_et_tests(
    racine, projet_complet
):
    # Bug attrapé : l'export ODCS et l'import ODCS ne parlent pas le même dialecte (noms de clés
    # divergents pour `quality`, `synonyms` ou `primaryKey`).
    texte_yaml = contrats.exporter(racine, projet_complet, "ventes")

    proposition = echanges.proposer(
        racine, projet_complet, "ventes", "export.odcs.yml", texte_yaml.encode("utf-8")
    )

    assert proposition["source"]["titre"] == "Ventes mensuelles"
    assert proposition["source"]["grain"] == "une ligne = une ville et un mois"
    assert proposition["cle"] == ["ville_id", "jour"]
    ca = next(c for c in proposition["colonnes"] if c["nom"] == "ca")
    assert ca["libelle"] == "Chiffre d'affaires"
    assert "chiffre d'affaires" in (ca.get("synonymes") or [])
    email = next(c for c in proposition["colonnes"] if c["nom"] == "email")
    assert email["sensible"] is True
    types_tests = {t["type"] for t in proposition["tests"]}
    assert {"non_nul", "unique", "lignes_min", "valeurs_admises"} <= types_tests


# --- 7. Export : aucune valeur d'une colonne sensible -------------------------------------------

SECRET_A = "CODE-SECRET-A1"
SECRET_B = "CODE-SECRET-B2"
SECRET_C = "SEGMENT-SECRET-C3"
BORNE_MIN = 12345
BORNE_MAX = 98765
SECRETS = (SECRET_A, SECRET_B, SECRET_C, str(BORNE_MIN), str(BORNE_MAX))


@pytest.fixture
def projet_sensible_apres_coup(racine: Path) -> str:
    """Source `clients` : un test `valeurs_admises` sur `code`, un test `plage` sur `salaire`,
    une métrique filtrée sur `code`, une requête certifiée qui compare `code` à une constante ;
    `code` et `salaire` deviennent sensibles ensuite (contrat du moment).

    Une métrique dont une colonne devient sensible n'est plus valide, donc plus exportée en ODCS :
    la métrique `ca_segment` filtre sur `segment`, sensible dans `prospects` seulement (la garde
    de l'export compare les noms de colonnes de toutes les sources)."""
    identifiant = projets.creer_projet(racine, "Clients")["id"]
    projets.ajouter_source(
        racine,
        identifiant,
        "clients.csv",
        csv_de(
            ("id", "code", "salaire", "ca", "segment"),
            [
                (1, SECRET_A, 40000, 10, SECRET_C),
                (2, SECRET_B, 50000, 20, "autre"),
                (3, SECRET_A, 45000, 30, "autre"),
            ],
        ),
    )
    projets.ajouter_source(
        racine, identifiant, "prospects.csv", csv_de(("id", "segment"), [(1, SECRET_C), (2, "x")])
    )
    prospects = contrats.lire_contrat(racine, identifiant, "prospects")
    col(prospects, "segment")["sensible"] = True
    contrats.definir_contrat(racine, identifiant, "prospects", prospects)
    contrat = contrats.lire_contrat(racine, identifiant, "clients")
    contrat["tests"] = [
        {
            "type": "valeurs_admises",
            "severite": "avertissement",
            "colonne": "code",
            "valeurs": [SECRET_A, SECRET_B],
        },
        {
            "type": "plage",
            "severite": "avertissement",
            "colonne": "salaire",
            "min": BORNE_MIN,
            "max": BORNE_MAX,
        },
    ]
    contrats.definir_contrat(racine, identifiant, "clients", contrat)
    metriques.definir(
        racine,
        identifiant,
        [
            {
                "id": "ca_code_a",
                "libelle": "CA du code A",
                "description": "Chiffre d'affaires d'un code.",
                "table": "clients",
                "expression": "sum(ca)",
                "filtre": f"code = '{SECRET_A}'",
                "unite": "k€",
                "polarite": "HIGHER_IS_BETTER",
                "synonymes": [],
            },
            {
                "id": "ca_segment",
                "libelle": "CA du segment C",
                "description": "Chiffre d'affaires d'un segment.",
                "table": "clients",
                "expression": "sum(ca)",
                "filtre": f"segment = '{SECRET_C}'",
                "unite": "k€",
                "polarite": "HIGHER_IS_BETTER",
                "synonymes": [],
            },
        ],
    )
    resultat = requetes.interroger(
        racine,
        identifiant,
        f"SELECT count(*) AS n FROM clients WHERE code = '{SECRET_A}'",
        "nb-code-a",
        "Nombre de clients du code A",
    )
    assert resultat.ok, resultat.texte
    certifiees.certifier(racine, identifiant, "nb-code-a", "Combien de clients du code A ?")
    contrat = contrats.lire_contrat(racine, identifiant, "clients")
    col(contrat, "code")["sensible"] = True
    col(contrat, "salaire")["sensible"] = True
    contrats.definir_contrat(racine, identifiant, "clients", contrat)
    return identifiant


def test_l_export_odcs_ne_porte_aucune_valeur_d_une_colonne_devenue_sensible(
    racine: Path, projet_sensible_apres_coup: str
):
    # Bug attrapé : `_regle_odcs` exporte les valeurs admises ou les bornes d'une colonne sensible,
    # ou la métrique part avec un filtre qui compare une colonne sensible à une constante.
    texte = contrats.exporter(racine, projet_sensible_apres_coup, "clients")

    for secret in SECRETS:
        assert secret not in texte, secret
    assert "ca_segment" in texte  # la métrique sort, sans son filtre


def test_le_bundle_okf_ne_porte_aucune_valeur_d_une_colonne_devenue_sensible(
    racine: Path, projet_sensible_apres_coup: str
):
    # Bug attrapé : la fiche de la source liste les valeurs admises ou les bornes d'une colonne
    # sensible, la fiche de la métrique son filtre, la fiche de la requête certifiée son SQL.
    fichiers = ouvrir_bundle(echanges.bundle_okf(racine, projet_sensible_apres_coup))

    for nom, texte in fichiers.items():
        for secret in SECRETS:
            assert secret not in texte, (nom, secret)
    tout = "\n".join(fichiers.values())
    assert "CA du code A" in tout
    assert "CA du segment C" in tout
    assert "Combien de clients du code A" in tout


# --- 8. Export du projet en bundle OKF ----------------------------------------------------------


def test_bundle_okf_contient_une_fiche_par_objet_et_index_avec_entetes_okf(racine, projet_complet):
    # Bug attrapé : un type d'objet manque dans le bundle, `index.md` est absent, un en-tête YAML
    # est illisible ou oublie `type` / `generated` (`process:constat/<version>` vs `human:utilisateur`).
    octets = echanges.bundle_okf(racine, projet_complet)
    fichiers = ouvrir_bundle(octets)

    index_chemins = [c for c in fichiers if posixpath.basename(c) == "index.md"]
    assert len(index_chemins) == 1, list(fichiers)
    index_chemin = index_chemins[0]

    par_type: dict[str, list[tuple[str, dict[str, Any], str]]] = {}
    for chemin, contenu in fichiers.items():
        if chemin == index_chemin:
            continue
        assert chemin.endswith(".md"), chemin
        entete, corps = lire_frontmatter(contenu)
        for cle in ("type", "title", "description", "tags", "status", "generated"):
            assert cle in entete, (chemin, cle, entete)
        assert isinstance(entete["tags"], list), (chemin, entete)
        genere = entete["generated"]
        assert isinstance(genere, dict), (chemin, entete)
        date_heure_avec_decalage(genere.get("at"))
        type_ = entete["type"]
        par_type.setdefault(type_, []).append((chemin, entete, corps))

    assert len(par_type.get("Dataset", [])) == 2
    assert len(par_type.get("Metric", [])) == 2
    assert len(par_type.get("Glossary Term", [])) == 1
    assert len(par_type.get("Event", [])) == 1
    assert len(par_type.get("Attested Computation", [])) == 1
    assert len(par_type.get("Document", [])) == 1
    assert len(par_type.get("Ancien support", [])) == 1

    # Provenance `generated.by` : `process:constat/<version>` pour le code, `human:utilisateur`
    # pour les documents (spec 22 partie D et spec 53).
    for type_genere in ("Dataset", "Metric", "Glossary Term", "Event", "Attested Computation"):
        for chemin, entete, _ in par_type[type_genere]:
            auteur = str(entete["generated"].get("by") or "")
            assert re.fullmatch(r"process:constat/\S+", auteur), (chemin, auteur)
    for type_doc in ("Document", "Ancien support"):
        for chemin, entete, _ in par_type[type_doc]:
            assert entete["generated"].get("by") == "human:utilisateur", (chemin, entete)

    # Vérification du contenu attendu de chaque type de fiche.
    fiche_ventes = next(
        (entete, corps)
        for _, entete, corps in par_type["Dataset"]
        if "Ventes mensuelles" in str(entete.get("title")) or "ventes" in corps.lower()
    )
    assert fiche_ventes[0].get("sources"), fiche_ventes[0]
    for attendu in (
        "une ligne = une ville et un mois",
        "ville_id",
        "jour",
        "Chiffre d'affaires",
        "k€",
    ):
        assert attendu in fiche_ventes[1], attendu

    fiche_ca_net = next(
        corps for _, entete, corps in par_type["Metric"] if "CA net" in str(entete.get("title"))
    )
    for attendu in ("sum(ca)", "statut = 'livree'", "k€"):
        assert attendu in fiche_ca_net, attendu

    _, _, corps_terme = par_type["Glossary Term"][0]
    assert "Chiffre d'affaires hors taxes" in corps_terme
    assert "revenus" in corps_terme

    _, _, corps_evt = par_type["Event"][0]
    assert "2026-02-01" in corps_evt
    assert "Campagne hiver" in corps_evt
    assert "ventes.ca" in corps_evt

    _, _, corps_cert = par_type["Attested Computation"][0]
    assert "Quel est le CA net par ville ?" in corps_cert
    assert "SELECT ville_id" in corps_cert
    assert "ventes" in corps_cert

    _, _, corps_doc = par_type["Document"][0]
    assert "cinquième jour ouvré" in corps_doc

    _, _, corps_pptx = par_type["Ancien support"][0]
    assert "Résultats 2025" in corps_pptx
    assert "Croissance soutenue" in corps_pptx


def test_bundle_okf_ne_contient_aucune_donnee_aucun_chemin_du_poste_ni_la_memoire(
    racine, projet_complet, tmp_path
):
    # Bug attrapé : fuite d'exemples de colonnes (ou de valeurs sensibles), de cellules d'analyse,
    # d'un support, de `memoire.md`, ou d'un chemin absolu du poste dans le ZIP.
    octets = echanges.bundle_okf(racine, projet_complet)
    fichiers = ouvrir_bundle(octets)

    interdits = [
        CELLULE_VILLE_SECRETE,
        "Lyon-882",
        "Lille-883",
        EMAIL_SENSIBLE,
        EMAIL_SENSIBLE_2,
        str(SALAIRE_SENSIBLE),
        "876543210",
        MEMOIRE_SECRETE,
        ANALYSE_SECRETE_CELLULE,
        "analyse-secrete",
        SUPPORT_SECRET_TITRE,
        "bilan-secret",
        str(racine),
        str(racine.resolve()),
        str(tmp_path),
        str(tmp_path.resolve()),
        str(Path.home()),
    ]
    for chemin, contenu in fichiers.items():
        assert not chemin.startswith("/")
        assert ".." not in chemin.split("/")
        assert "\\" not in chemin
        for secret in interdits:
            assert secret not in chemin, (chemin, secret)
            assert secret not in contenu, (chemin, secret)


def test_bundle_okf_tous_les_liens_pointent_des_fichiers_presents_dans_l_archive(
    racine, projet_complet
):
    # Bug attrapé : liens cassés, chemins absolus, ou aucun lien émis entre fiches liées et `index.md`.
    octets = echanges.bundle_okf(racine, projet_complet)
    fichiers = ouvrir_bundle(octets)
    present = set(fichiers)

    index_chemin = next(c for c in fichiers if posixpath.basename(c) == "index.md")
    liens_par_fichier: dict[str, set[str]] = {}
    for chemin, contenu in fichiers.items():
        dossier_courant = posixpath.dirname(chemin)
        cibles: set[str] = set()
        for brut in RE_LIEN_MD.findall(contenu):
            if brut.startswith(("http://", "https://", "#")):
                continue
            sans_ancre = brut.split("#", 1)[0]
            assert not sans_ancre.startswith("/"), (chemin, brut)
            assert not sans_ancre.startswith("file:"), (chemin, brut)
            resolu = posixpath.normpath(posixpath.join(dossier_courant, sans_ancre))
            assert not resolu.startswith(".."), (chemin, brut, resolu)
            assert resolu in present, f"lien cassé dans {chemin} : {brut} -> {resolu}"
            cibles.add(resolu)
        liens_par_fichier[chemin] = cibles

    # `index.md` doit pointer vers toutes les fiches du bundle.
    toutes_fiches = present - {index_chemin}
    assert toutes_fiches <= liens_par_fichier[index_chemin], (
        toutes_fiches - liens_par_fichier[index_chemin]
    )

    # Les liens croisés attendus par la spec existent vraiment (non vides) :
    # Dataset -> Metric, Metric -> Dataset, Glossary Term -> Dataset & Metric.
    par_type: dict[str, list[str]] = {}
    for chemin in toutes_fiches:
        entete, _ = lire_frontmatter(fichiers[chemin])
        par_type.setdefault(entete["type"], []).append(chemin)

    datasets = set(par_type["Dataset"])
    metrics = set(par_type["Metric"])
    terme = par_type["Glossary Term"][0]
    assert any(liens_par_fichier[d] & metrics for d in datasets), "Dataset doit lier ses Metric"
    assert all(liens_par_fichier[m] & datasets for m in metrics), "Metric doit lier sa Dataset"
    assert liens_par_fichier[terme] & datasets, "Glossary Term doit lier sa source/colonne"
    assert liens_par_fichier[terme] & metrics, "Glossary Term doit lier sa métrique"


def test_bundle_okf_assainit_les_noms_et_supporte_un_projet_vide_ou_inconnu(racine):
    # Bug attrapé : un titre contenant `../`, `/` ou des caractères spéciaux fabrique un chemin
    # dangereux dans le ZIP, deux titres qui se normalisent pareil s'écrasent, ou un projet vide
    # plante.
    identifiant = projets.creer_projet(racine, "Projet minimal")["id"]

    # Projet vide : bundle valide avec `index.md`.
    fichiers_vides = ouvrir_bundle(echanges.bundle_okf(racine, identifiant))
    assert any(posixpath.basename(c) == "index.md" for c in fichiers_vides)

    # Titres pièges et collisions de slugs.
    evenements.definir(
        racine,
        identifiant,
        [
            {"debut": "2026-01-01", "titre": "../Été / Hiver : 2026?", "description": "Un."},
            {"debut": "2026-01-02", "titre": "Ete - Hiver 2026", "description": "Deux."},
        ],
    )
    projets.definir_termes(
        racine,
        identifiant,
        [
            {
                "terme": "../CA / net?",
                "definition": "Premier.",
                "synonymes": [],
                "formule": "",
                "colonnes": [],
            },
            {
                "terme": "CA net",
                "definition": "Second.",
                "synonymes": [],
                "formule": "",
                "colonnes": [],
            },
        ],
    )

    fichiers = ouvrir_bundle(echanges.bundle_okf(racine, identifiant))
    types = [
        lire_frontmatter(contenu)[0]["type"]
        for chemin, contenu in fichiers.items()
        if posixpath.basename(chemin) != "index.md"
    ]
    assert types.count("Event") == 2
    assert types.count("Glossary Term") == 2
    for chemin in fichiers:
        assert not chemin.startswith("/")
        assert ".." not in chemin.split("/")
        assert "?" not in chemin and ":" not in chemin

    # Projet inconnu refusé.
    with pytest.raises(ErreurProjet):
        echanges.bundle_okf(racine, "projet-inexistant")


def test_max_bundle_ko_refuse_un_export_trop_gros(
    racine: Path, projet_d: str, monkeypatch: pytest.MonkeyPatch
):
    # Bug attrapé : la borne de taille du bundle n'est pas lue.
    deposer_document(racine, projet_d, "long.md", "Une longue phrase de méthode. " * 200, "Long")
    assert echanges.bundle_okf(racine, projet_d)  # borne par défaut : exporté

    monkeypatch.setattr(config, "MAX_BUNDLE_KO", 2)
    with pytest.raises(ErreurProjet, match="Export trop gros"):
        echanges.bundle_okf(racine, projet_d)


def test_action_exporter_projet_et_masquage_de_sa_trace(racine, projet_complet):
    # Bug attrapé : `exporter_projet` absent du graphe `projet`, ou renvoie le ZIP sous une clé
    # autre que `contenu_b64` qui échappe au masquage LangSmith (`traces.masquer`).
    graphe = build_graphe_projet(racine)

    sortie = graphe.invoke({"action": "exporter_projet", "projet": projet_complet})
    resultat = reussite(sortie)

    assert "contenu_b64" in resultat
    brut_b64 = resultat["contenu_b64"]
    assert isinstance(brut_b64, str) and brut_b64
    fichiers = ouvrir_bundle(base64.b64decode(brut_b64, validate=True))
    assert any(posixpath.basename(c) == "index.md" for c in fichiers)

    trace_masquee = traces.masquer(sortie)
    masque = trace_masquee["resultat"]["contenu_b64"]
    assert masque.startswith("[masqué : ")
    assert brut_b64[:24] not in json.dumps(trace_masquee, ensure_ascii=False)

    # L'entrée de `importer_contrat` est également masquée dans les traces.
    entree_import = {
        "action": "importer_contrat",
        "projet": projet_complet,
        "table": "ventes",
        "nom_fichier": "odcs.yml",
        "contenu_b64": b64(ODCS_VALIDE.encode("utf-8")),
    }
    trace_entree = traces.masquer(entree_import)
    assert trace_entree["contenu_b64"].startswith("[masqué : ")
    assert "Ventes" not in json.dumps(trace_entree, ensure_ascii=False)
