"""Spec 44 : les questions de départ d'un projet, fabriquées par le code.

`suggerer` lit ce que le projet porte (requêtes certifiées, métriques, contrats, profils, skills
intégrés) et rend au plus `config.MAX_SUGGESTIONS` propositions `{texte, nature}`. Aucun modèle,
aucun classifieur, aucun SQL : tout vient de fichiers déjà écrits au dépôt. La liste est stable
pour un projet inchangé.

Les libellés (contrat, métriques) et les questions certifiées sont des données de l'utilisateur :
une ligne, sans chevron ni caractère de contrôle. Une colonne sensible n'est jamais nommée.

Limite des articles : la règle est uniforme, sans dictionnaire de genre. « le » devant une
consonne, « l' » devant une voyelle ou un h (« le Marge brute », « l'horaire ») ; « du » ou
« de l' » pour « de ». Un libellé qui porte déjà son article (« la marge ») est gardé tel quel.
"""

import contextlib
import re
from pathlib import Path
from typing import Any

from constat import certifiees, config, contrats, metriques, skills
from constat.projets import (
    ErreurProjet,
    profils_des_sources,
    projet_existant,
    sources_archivees,
)
from constat.valeurs import forme

LONGUEUR_LIBELLE = 40
DISTINCTS_MIN, DISTINCTS_MAX = 2, 30
GRAINS = {"annee": "année"}
SKILLS_PROPOSES = ("bilan", "comparer")

_CHEVRONS = str.maketrans(
    {
        "<": "\N{SINGLE LEFT-POINTING ANGLE QUOTATION MARK}",
        ">": "\N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}",
    }
)
_RE_CONTROLE = re.compile(
    r"[\x00-\x1f\x7f\x85\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}"
    r"\N{ZERO WIDTH SPACE}-\N{RIGHT-TO-LEFT MARK}]+"
)
_RE_ARTICLE = re.compile(r"(le|la|les|l)(?:\s|')")
_VOYELLES = "aeiouyh"


def _propre(texte: object) -> str:
    """Donnée non fiable mise sur une ligne, sans chevron."""
    return _RE_CONTROLE.sub(" ", str(texte).translate(_CHEVRONS)).strip()


def _libelle(colonne: dict[str, Any], suivi: dict[str, Any]) -> str:
    """Le libellé du contrat, sinon le nom de la colonne ; `""` s'il dépasse la limite. Un libellé
    posé par le préremplissage du type sémantique (« Montant ») ne dit rien de la colonne : il vaut
    absent."""
    libelle = _propre(colonne.get("libelle") or "")
    if libelle and libelle == contrats.LIBELLES_DES_TYPES.get(suivi.get("type_semantique") or ""):
        libelle = ""
    libelle = libelle or _propre(colonne.get("nom") or "")
    return libelle if 0 < len(libelle) <= LONGUEUR_LIBELLE else ""


def _definie(libelle: str) -> str:
    """« le CA », « l'encours » ; un libellé déjà précédé d'un article reste tel quel."""
    brut = contrats.normaliser(libelle)
    if _RE_ARTICLE.match(brut):
        return libelle
    return f"l'{libelle}" if brut[:1] in _VOYELLES else f"le {libelle}"


def _de(libelle: str) -> str:
    """« du CA », « de l'encours » ; « le X » donne « du X », « les X » « des X »."""
    brut = contrats.normaliser(libelle)
    trouve = _RE_ARTICLE.match(brut)
    if trouve is None:
        return f"de l'{libelle}" if brut[:1] in _VOYELLES else f"du {libelle}"
    reste = libelle[trouve.end() :]
    return {
        "le": f"du {reste}",
        "les": f"des {reste}",
        "la": f"de la {reste}",
        "l": f"de l'{reste}",
    }[trouve[1]]


class _Source:
    """Ce que le contrat et le profil d'une table donnent aux gabarits."""

    def __init__(
        self,
        table: str,
        profil: dict[str, Any],
        contrat: dict[str, Any],
        sensibles: set[str],
    ) -> None:
        self.table = table
        self.depose_le = str(profil.get("depose_le") or "")
        profils = {c.get("nom"): c for c in profil.get("colonnes") or [] if isinstance(c, dict)}
        self.mesure: str | None = None
        self.nom_mesure: str | None = None
        self.nom_date: str | None = None
        self.grain: str | None = None
        self.dimensions: list[tuple[str, str, list[str]]] = []  # (libellé, nom, exemples)
        candidates: list[tuple[int, int, str, str, list[str]]] = []
        for rang, colonne in enumerate(contrat.get("colonnes") or []):
            if not isinstance(colonne, dict) or colonne.get("sensible") is not False:
                continue  # sensible (ou non décidé comme tel) : jamais nommée
            nom = colonne.get("nom")
            if not isinstance(nom, str) or nom.lower() in sensibles:
                continue  # sensible ailleurs dans le projet : la garde de `requetes` la juge par nom
            role, suivi = colonne.get("role"), profils.get(nom, {})
            if role == "mesure" and self.mesure is None:
                self.mesure, self.nom_mesure = _libelle(colonne, suivi), nom
            elif role == "date" and self.nom_date is None:
                self.nom_date = nom
                grain = suivi.get("grain_temps")
                self.grain = GRAINS.get(grain, grain) if isinstance(grain, str) else None
            elif role == "dimension":
                distincts, libelle = suivi.get("distincts"), _libelle(colonne, suivi)
                if (
                    isinstance(distincts, int)
                    and DISTINCTS_MIN <= distincts <= DISTINCTS_MAX
                    and libelle
                ):
                    exemples = [v for v in suivi.get("exemples") or [] if isinstance(v, str)]
                    candidates.append((distincts, rang, libelle, nom, exemples))
        self.dimensions = [(lib, nom, ex) for _, _, lib, nom, ex in sorted(candidates)[:2]]

    def evolution(self, libelle: str) -> str | None:
        if self.nom_date is None or not self.grain:
            return None
        return f"Comment évolue {_definie(libelle)} par {self.grain} ?"

    def par_dimension(self, libelle: str) -> str | None:
        if not self.dimensions:
            return None
        return f"Quel est {_definie(libelle)} par {self.dimensions[0][0]} ?"


def _sources(dossier: Path) -> dict[str, _Source]:
    sources: dict[str, _Source] = {}
    profils = profils_des_sources(dossier)
    # Comme `requetes` : une colonne est sensible par son nom, dans tout le projet.
    sensibles: set[str] = set()
    for table in profils:
        with contextlib.suppress(ErreurProjet, OSError, ValueError, KeyError):
            sensibles |= {c.lower() for c in contrats.colonnes_sensibles(dossier, table)}
    archivees = sources_archivees(dossier)  # spec 71 : une source archivée n'est plus proposée
    for table, profil in profils.items():
        if table in archivees:
            continue
        with contextlib.suppress(ErreurProjet, OSError, ValueError, KeyError):
            sources[table] = _Source(table, profil, contrats.contrat_de(dossier, table), sensibles)
    return sources


def _certifiees(racine: Path, id_projet: str) -> list[dict[str, str]]:
    archivees = sources_archivees(projet_existant(racine, id_projet))
    a_jour = [
        r
        for r in certifiees.lister(racine, id_projet)
        if r.get("etat") != "cassee" and not certifiees.lit_une_archivee(r["sql"], archivees)
    ]
    a_jour.sort(key=lambda r: (str(r.get("certifiee_le") or ""), str(r["id"])), reverse=True)
    questions = ((_propre(r["question"]), r) for r in a_jour)
    return [{"texte": q, "nature": "certifiee"} for q, _ in questions if q][:2]


def _metriques(dossier: Path, sources: dict[str, _Source]) -> list[dict[str, str]]:
    propositions: list[dict[str, str]] = []
    for m in metriques.lues_sans_duckdb(dossier):
        libelle = _propre(m.get("libelle") or "")
        source = sources.get(m.get("table"))  # type: ignore[arg-type]
        if source is None or not 0 < len(libelle) <= LONGUEUR_LIBELLE:
            continue
        texte = source.evolution(libelle) or source.par_dimension(libelle)
        if texte:
            propositions.append({"texte": texte, "nature": "metrique"})
        if len(propositions) == 2:
            break
    return propositions


def _gabarits(source: _Source) -> list[dict[str, str]]:
    textes: list[str | None] = []
    if source.mesure:
        textes.append(source.evolution(source.mesure))
        textes.append(source.par_dimension(source.mesure))
        if len(source.dimensions) == 2:
            textes.append(
                f"Quelle est la répartition {_de(source.mesure)} par "
                f"{source.dimensions[0][0]} et {source.dimensions[1][0]} ?"
            )
    return [{"texte": t, "nature": "gabarit"} for t in textes if t]


def _skills_integres(racine: Path, id_projet: str, source: _Source) -> list[dict[str, str]]:
    actifs = {
        s["nom"]
        for s in skills.lister(racine, id_projet)
        if s["actif"] and s["origine"] == "integre" and s["nom"] in SKILLS_PROPOSES
    }
    textes: list[str] = []
    if "bilan" in actifs and source.nom_date and source.nom_mesure:
        textes.append(f"/bilan {_propre(source.nom_mesure)}")
    if "comparer" in actifs and source.dimensions:
        valeurs = [_propre(v) for v in source.dimensions[0][2][:2]]
        if len(valeurs) == 2 and all(valeurs):
            textes.append(f"/comparer {valeurs[0]} et {valeurs[1]}")
    return [{"texte": t, "nature": "skill"} for t in textes]


def suggerer(racine: Path, id_projet: str) -> list[dict[str, str]]:
    """Au plus `MAX_SUGGESTIONS` propositions : requêtes certifiées, métriques, gabarits sur la
    source la plus récente, skills intégrés. Projet sans source : aucune."""
    dossier = projet_existant(racine, id_projet)
    sources = _sources(dossier)
    if not sources:
        return []
    recente = max(sources.values(), key=lambda s: (s.depose_le, s.table))
    propositions = [
        *_certifiees(racine, id_projet),
        *_metriques(dossier, sources),
        *_gabarits(recente),
        *_skills_integres(racine, id_projet, recente),
    ]
    vues: set[str] = set()
    uniques: list[dict[str, str]] = []
    for p in propositions:
        cle = forme(p["texte"])
        if cle not in vues:
            vues.add(cle)
            uniques.append(p)
    return uniques[: max(config.MAX_SUGGESTIONS, 0)]
