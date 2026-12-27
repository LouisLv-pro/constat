"""Spec 89 (décision 0027) : éditer la mise en scène d'un support depuis l'interface.

Une édition en cours est une liste ordonnée de changements typés (`texte`, `gabarit`,
`composition`, `mesure`, `mise_en_avant`, `ordre`, `supprimer`, `annexe`, `cle`, `ajouter`),
appliqués à la recette (`rejeu.json`) et aux données figées d'une version. Chaque chemin désigne
l'état laissé par les changements précédents (celui du dernier aperçu).

L'état est une liste de sections ; chaque diapositive porte ses champs, ses choix (cartes de
`rejeu.json` par suffixe de chemin) et ses textes saisis. Les chemins ne sont calculés qu'à la
fin : déplacer, supprimer ou ajouter une diapositive remappe ainsi tous ses choix.

`apercu` rend le support sans rien écrire ; `publier` publie une seule version (origine
`edition`) par `supports.recomposer`. Aucun appel au modèle ni à Jev.
"""

import contextlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from constat import chiffres, config, rendu, requetes, supports
from constat.marque import LOGOS
from constat.projets import RE_PROJET, ErreurProjet, projet_existant, sous, versions_support
from constat.requetes import Copie
from constat.resultat import Resultat

CARTES = (
    "compositions",
    "origines",
    "mesures",
    "origines_mesures",
    "gabarits",
    "origines_gabarits",
    "mises_en_avant",
)
RE_DIAPOSITIVE = re.compile(r"sections\[(\d+)\]\.diapositives\[(\d+)\]")
RE_SOUS_DIAPOSITIVE = re.compile(r"sections\[(\d+)\]\.diapositives\[(\d+)\](.*)")
RE_GRAPHIQUE = re.compile(r"(sections\[\d+\]\.diapositives\[\d+\])(\.graphiques\[(\d+)\])")
RE_SECTION = re.compile(r"sections\[(\d+)\]")
RE_TITRE_SECTION = re.compile(r"sections\[(\d+)\]\.titre")
UTILISATEUR = "utilisateur"
MOTEUR = "moteur"

# Le nom lisible de chaque gabarit et ce qu'il demande : une phrase, sans colonne ni valeur.
NOMS_GABARITS = {
    "synthese": "synthèse",
    "chiffre_heros": "chiffre héros",
    "preuve": "preuve",
    "comparaison": "comparaison",
    "recommandation": "recommandation",
}
DEMANDES_GABARITS = {
    "synthese": "il faut trois ou quatre chiffres clés et deux ou trois messages, sans analyse.",
    "chiffre_heros": "il faut une seule valeur à montrer, sans encadré.",
    "preuve": "il faut une analyse et au plus deux chiffres clés.",
    "comparaison": "il faut deux analyses de même unité.",
    "recommandation": "il faut une analyse lisible et un chiffre clé par action, une à trois.",
}
AUCUN_CHANGEMENT = "Aucune modification reçue."
VERSION_DEPASSEE = "Une version plus récente existe : rouvre le support."
SANS_EFFET = "Aucun changement : l'édition laisse le support tel qu'il est publié."


@dataclass(eq=False)
class _Diapo:
    """Une diapositive de l'édition : ses champs (JSON de la demande), ses choix par carte de
    `rejeu.json` (`{carte: {suffixe: valeur}}`, suffixe vide pour la diapositive elle-même) et
    ce que l'édition doit retrouver dans le support résolu."""

    champs: dict[str, Any]
    cartes: dict[str, dict[str, Any]] = field(default_factory=dict)
    neuve: bool = False
    gabarit_choisi: bool = False
    exigences: dict[str, dict[str, Any]] = field(default_factory=dict)

    def choisir(self, carte: str, suffixe: str, valeur: Any) -> None:
        self.cartes.setdefault(carte, {})[suffixe] = valeur

    def exiger(self, suffixe: str, quoi: str, valeur: Any) -> None:
        self.exigences.setdefault(suffixe, {})[quoi] = valeur


@dataclass(eq=False)
class _Section:
    titre: str
    diapositives: list[_Diapo]


@dataclass(eq=False)
class _Etat:
    tete: dict[str, Any]
    sections: list[_Section]
    # `(propriétaire, suffixe)` dans l'ordre de saisie ; le propriétaire est l'état (textes du
    # support), une section ou une diapositive.
    saisis: list[tuple[object, str]] = field(default_factory=list)
    # Spec 85 : le gabarit `synthese` d'une synthèse construite (hors demande) et son origine.
    construite: tuple[str, Any] | None = None


@dataclass
class _Preparation:
    """Ce que `supports.recomposer` reçoit, et les choix à retrouver dans le support résolu."""

    dossier: Path
    dossier_version: Path
    demande: supports.DemandeSupport
    saisis: list[str]
    contenus: dict[str, bytes]
    requetes: list[dict[str, Any]]
    sources: dict[str, Any]
    provenance: dict[str, Any]
    cartes: dict[str, dict[str, Any]]
    exigences: dict[str, dict[str, Any]]
    rattaches: dict[str, bytes]  # spec 101 : les CSV figés des analyses rattachées
    comptages: dict[str, list[chiffres.Comptage]]  # spec 101 : figés avec la version
    copies: dict[str, Copie]  # spec 110 : les analyses reprises de la version
    # Faux si aucun changement n'a modifié la demande, les choix ou les textes saisis.
    modifie: bool = True


# --- Charger l'état ----------------------------------------------------------------------------


def _charger(demande: supports.DemandeSupport, rejeu: dict[str, Any]) -> _Etat:
    brute = demande.model_dump(mode="json", exclude_none=True)
    etat = _Etat(
        {k: v for k, v in brute.items() if k != "sections"},
        [
            _Section(s["titre"], [_Diapo(dict(d)) for d in s["diapositives"]])
            for s in brute["sections"]
        ],
    )
    gabarits = supports._par_chemin(rejeu.get("gabarits"))
    if supports._synthese_a_reconstruire(demande, gabarits):
        chemins = {c for c, _ in supports._diapositives(demande)}
        chemin = next(c for c, g in gabarits.items() if g == "synthese" and c not in chemins)
        origine = supports._par_chemin(rejeu.get("origines_gabarits")).get(chemin)
        etat.construite = ("synthese", origine)
    for carte in CARTES:
        valeurs = rejeu.get(carte)
        for chemin, valeur in (valeurs if isinstance(valeurs, dict) else {}).items():
            trouve = RE_SOUS_DIAPOSITIVE.fullmatch(chemin) if isinstance(chemin, str) else None
            diapo = _a(etat, int(trouve[1]), int(trouve[2])) if trouve else None
            if diapo is not None and trouve is not None:
                diapo.choisir(carte, trouve[3], valeur)
    anciens = rejeu.get("textes_saisis")
    for chemin in anciens if isinstance(anciens, list) else []:
        if isinstance(chemin, str):
            proprietaire = _proprietaire(etat, chemin)
            if proprietaire is not None:
                etat.saisis.append(proprietaire)
    return etat


def _a(etat: _Etat, i: int, j: int) -> _Diapo | None:
    if i >= len(etat.sections) or j >= len(etat.sections[i].diapositives):
        return None
    return etat.sections[i].diapositives[j]


def _proprietaire(etat: _Etat, chemin: str) -> tuple[object, str] | None:
    """Le propriétaire d'un chemin de texte et son suffixe, `None` hors du support."""
    trouve = RE_SOUS_DIAPOSITIVE.fullmatch(chemin)
    if trouve is not None:
        diapo = _a(etat, int(trouve[1]), int(trouve[2]))
        return None if diapo is None else (diapo, trouve[3])
    trouve = RE_TITRE_SECTION.fullmatch(chemin)
    if trouve is not None:
        i = int(trouve[1])
        return (etat.sections[i], ".titre") if i < len(etat.sections) else None
    return etat, chemin


def _diapositive(etat: _Etat, chemin: Any) -> tuple[_Section, _Diapo]:
    trouve = RE_DIAPOSITIVE.fullmatch(chemin) if isinstance(chemin, str) else None
    diapo = _a(etat, int(trouve[1]), int(trouve[2])) if trouve else None
    if trouve is None or diapo is None:
        raise ErreurProjet(f"Diapositive inconnue : {chemin!r}.")
    return etat.sections[int(trouve[1])], diapo


def _graphique(etat: _Etat, chemin: Any) -> tuple[_Diapo, str, str]:
    """`(diapositive, suffixe du graphique, id de son analyse)`."""
    trouve = RE_GRAPHIQUE.fullmatch(chemin) if isinstance(chemin, str) else None
    if trouve is None:
        raise ErreurProjet(f"Graphique inconnu : {chemin!r}.")
    _, diapo = _diapositive(etat, trouve[1])
    ids = _ids(diapo.champs)
    k = int(trouve[3])
    if k >= len(ids):
        raise ErreurProjet(f"Graphique inconnu : {chemin!r}.")
    return diapo, trouve[2], ids[k]


def _ids(champs: dict[str, Any]) -> list[str]:
    if isinstance(champs.get("analyse"), str):
        return [champs["analyse"]]
    return [i for i in champs.get("analyses") or [] if isinstance(i, str)]


# --- Aplatir l'état ----------------------------------------------------------------------------


def _demande(etat: _Etat) -> supports.DemandeSupport:
    brute = {
        **etat.tete,
        "sections": [
            {"titre": s.titre, "diapositives": [d.champs for d in s.diapositives]}
            for s in etat.sections
        ],
    }
    try:
        return supports.DemandeSupport.model_validate(brute)
    except ValidationError as erreur:
        raise ErreurProjet(supports._refus_forme(erreur)) from None


def _chemins(etat: _Etat) -> dict[int, str]:
    """Chemin de chaque section et diapositive (par identité), après les changements."""
    chemins: dict[int, str] = {}
    for i, section in enumerate(etat.sections):
        chemins[id(section)] = f"sections[{i}]"
        for j, diapo in enumerate(section.diapositives):
            chemins[id(diapo)] = f"sections[{i}].diapositives[{j}]"
    return chemins


def _cartes(etat: _Etat) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """`(cartes de rejeu.json, exigences)` aux chemins finaux. La synthèse construite est
    réémise hors de la demande, pour que `recomposer` la reconstruise."""
    chemins = _chemins(etat)
    cartes: dict[str, dict[str, Any]] = {carte: {} for carte in CARTES}
    exigences: dict[str, dict[str, Any]] = {}
    for section in etat.sections:
        for diapo in section.diapositives:
            base = chemins[id(diapo)]
            for carte, valeurs in diapo.cartes.items():
                for suffixe, valeur in valeurs.items():
                    cartes[carte][base + suffixe] = valeur
            for suffixe, exigence in diapo.exigences.items():
                exigences[base + suffixe] = exigence
    if etat.construite is not None and etat.sections:
        derniere = etat.sections[-1]
        chemin = f"sections[{len(etat.sections) - 1}].diapositives[{len(derniere.diapositives)}]"
        cartes["gabarits"][chemin] = etat.construite[0]
        if isinstance(etat.construite[1], str):
            cartes["origines_gabarits"][chemin] = etat.construite[1]
    return cartes, exigences


def _saisis(etat: _Etat) -> list[str]:
    chemins = _chemins(etat)
    sortie: list[str] = []
    for proprietaire, suffixe in etat.saisis:
        if proprietaire is etat:
            sortie.append(suffixe)
        elif id(proprietaire) in chemins:
            sortie.append(chemins[id(proprietaire)] + suffixe)
    return sortie


# --- Le contexte de rendu ----------------------------------------------------------------------

# Tables, contrats, métriques et masquage, tels que `rendu.analyse` les lit.
type Contexte = tuple[
    dict[str, rendu.Table], dict[str, Any], list[dict[str, Any]], requetes.Masquage
]


@dataclass
class _Donnees:
    """Le projet, les CSV de l'édition (figés, plus les analyses ajoutées) et leur recette.
    `rattaches` (spec 101) : ceux des analyses rattachées à un texte, figés aussi."""

    racine: Path
    dossier: Path
    contenus: dict[str, bytes]
    recettes: list[dict[str, Any]]
    rattaches: dict[str, bytes]
    # Spec 110 : les analyses reprises de la version ; une analyse ajoutée, à jour, n'y est pas.
    copies: dict[str, Copie]
    ajoutees: list[str] = field(default_factory=list)
    sources: dict[str, Any] = field(default_factory=dict)

    def contexte(self) -> Contexte:
        contenus = {**self.rattaches, **self.contenus}
        regles = supports._masquage(
            self.dossier, {"requetes": self.recettes}, contenus, self.copies
        )
        contrats_, metriques_ = supports._contexte_rendu(self.racine, self.dossier)
        return supports._tables_rendu(contenus), contrats_, metriques_, regles

    def analyse(self, id_analyse: str) -> rendu.Analyse:
        tables, contrats_, metriques_, regles = self.contexte()
        return rendu.analyse(id_analyse, tables[id_analyse], contrats_, metriques_, regles)


def raison_gabarit(gabarit: str) -> str:
    """Spec 89 : pourquoi un gabarit n'est pas possible, en une phrase sans colonne ni valeur."""
    return f"{NOMS_GABARITS[gabarit]} : {DEMANDES_GABARITS[gabarit]}"


def _gabarits(
    d: supports.Diapositive,
    contexte: Contexte,
    ids_support: set[str],
) -> list[dict[str, Any]]:
    """Les cinq gabarits, possibles ou non (avec la raison) pour le contenu de `d`."""
    tables, contrats_, metriques_, regles = contexte
    sans_composition = d.model_copy(update={"composition": None})
    valides = supports._gabarits_valides(
        sans_composition, tables, contrats_, metriques_, regles, ids_support
    )
    return [
        {"gabarit": g, "possible": True}
        if g in valides
        else {"gabarit": g, "possible": False, "raison": raison_gabarit(g)}
        for g in rendu.GABARITS
    ]


# --- Appliquer les changements -----------------------------------------------------------------


def _inserer(etat: _Etat, diapo: _Diapo, vers: Any) -> None:
    """Place `diapo` juste avant la diapositive `vers`, ou à la fin de la section `vers`.
    `vers` est lu avant que `diapo` quitte sa place ; une section vidée disparaît."""
    if isinstance(vers, str) and RE_DIAPOSITIVE.fullmatch(vers):
        section, avant = _diapositive(etat, vers)
        if avant is diapo:
            return
        _retirer(etat, diapo)
        rang = next(k for k, x in enumerate(section.diapositives) if x is avant)
        section.diapositives.insert(rang, diapo)
    else:
        trouve = RE_SECTION.fullmatch(vers) if isinstance(vers, str) else None
        if trouve is None or int(trouve[1]) >= len(etat.sections):
            raise ErreurProjet(f"Destination inconnue : {vers!r}.")
        section = etat.sections[int(trouve[1])]
        _retirer(etat, diapo)
        section.diapositives.append(diapo)
    etat.sections = [s for s in etat.sections if s.diapositives]


def _retirer(etat: _Etat, diapo: _Diapo) -> None:
    for section in etat.sections:
        section.diapositives = [x for x in section.diapositives if x is not diapo]


def _texte(etat: _Etat, changement: dict[str, Any]) -> None:
    chemin, texte = changement.get("chemin"), changement.get("texte")
    if not isinstance(chemin, str):
        raise ErreurProjet("Changement de texte invalide : `{chemin, texte}` attendu.")
    if not isinstance(texte, str):
        raise ErreurProjet(f"{chemin} : texte attendu.")
    demande = _demande(etat)
    # Mêmes refus que la spec 15 (chemin, titre vide, longueur), avant de rien changer.
    nouvelle = supports.remplacer_textes(demande, {chemin: texte})
    en_place = {c: t for c, t, _ in supports._entrees(demande, mesures=True)}
    if texte.strip() == en_place.get(chemin, "").strip():
        return
    brute = nouvelle.model_dump(mode="json", exclude_none=True)
    etat.tete = {k: v for k, v in brute.items() if k != "sections"}
    for section, lue in zip(etat.sections, brute["sections"], strict=True):
        section.titre = lue["titre"]
        for diapo, champs in zip(section.diapositives, lue["diapositives"], strict=True):
            diapo.champs = dict(champs)
    proprietaire = _proprietaire(etat, chemin)
    if proprietaire is not None:
        etat.saisis.append(proprietaire)


def _titre_d_analyse(dossier: Path, id_analyse: str) -> str:
    """La description de l'analyse si elle passe les limites bloquantes d'un titre, sinon l'id.
    Revue de sécurité : la description passe par le masquage du projet (SQL de l'analyse) ; des
    règles illisibles, ou un masquage qui change le texte (valeur sensible citée), donnent l'id."""
    meta = supports._meta(dossier, id_analyse)
    description = meta.get("description")
    brute = description.strip() if isinstance(description, str) else ""
    sql = meta.get("sql")
    try:
        contenu = sous(dossier, "analyses", f"{id_analyse}.csv").read_bytes()
    except (OSError, ErreurProjet):
        return id_analyse
    # Spec 110 : une analyse déjà figée avec la version se reprend, même périmée dans le projet.
    copies = {id_analyse: requetes.copie_d_analyse(contenu, meta)}
    regles = requetes.masquage(dossier, {id_analyse: sql if isinstance(sql, str) else None}, copies)
    titre = regles.texte(brute) if brute else ""
    if regles.illisible or titre != brute:
        return id_analyse
    depasse = supports._trop_long("sections[0].diapositives[0].titre", titre)
    if (
        not titre
        or len(titre) > supports.LONGUEUR_TEXTE
        or (depasse is not None and depasse[0] in config.REGLES_BLOQUANTES)
    ):
        return id_analyse
    return titre


def _a_jour(dossier: Path, id_analyse: str, perimees: dict[str, list[str]]) -> bool:
    """Spec 110 : l'analyse dit quel dépôt de ses sources elle a lu, et c'est celui du jour."""
    dite = isinstance(supports._meta(dossier, id_analyse).get("sources"), dict)
    return dite and id_analyse not in perimees


def _ajouter(etat: _Etat, donnees: _Donnees, changement: dict[str, Any]) -> None:
    id_analyse = changement.get("analyse")
    if not isinstance(id_analyse, str) or not RE_PROJET.fullmatch(id_analyse):
        raise ErreurProjet(f"Id d'analyse invalide : {id_analyse!r}.")
    if id_analyse in donnees.rattaches:
        # Spec 101 : déjà figée avec la version, sa requête aussi ; une seule copie par version.
        donnees.contenus.setdefault(id_analyse, donnees.rattaches[id_analyse])
    if id_analyse not in donnees.contenus:
        fichier = sous(donnees.dossier, "analyses", f"{id_analyse}.csv")
        if not fichier.is_file():
            raise ErreurProjet(f"Analyse inconnue : {id_analyse}.")
        if not _a_jour(donnees.dossier, id_analyse, requetes.perimees(donnees.dossier)):
            # Spec 110, comme à la composition : la version noterait ses sources comme à jour.
            raise ErreurProjet(f"Analyse périmée : {id_analyse}. Recalcule-la, puis ajoute-la.")
        recette = supports._recette(donnees.dossier, _demande_d_une_analyse(id_analyse))
        if recette is None:
            raise ErreurProjet(f"Analyse sans requête lisible : {id_analyse}. Recalcule-la.")
        donnees.contenus[id_analyse] = fichier.read_bytes()
        donnees.recettes.extend(recette["requetes"])
        donnees.sources = {**recette["sources"], **donnees.sources}
        donnees.ajoutees.append(id_analyse)
    diapo = _Diapo(
        {"analyse": id_analyse, "titre": _titre_d_analyse(donnees.dossier, id_analyse)},
        neuve=True,
    )
    if not etat.sections:
        raise ErreurProjet(f"Destination inconnue : {changement.get('vers')!r}.")
    # Placée d'abord en fin de support, puis à sa destination.
    etat.sections[-1].diapositives.append(diapo)
    _inserer(etat, diapo, changement.get("vers"))
    etat.saisis.append((diapo, ".titre"))


def _appliquer(etat: _Etat, donnees: _Donnees, changement: Any) -> None:
    if not isinstance(changement, dict) or not isinstance(changement.get("type"), str):
        raise ErreurProjet("Changement invalide : `{type, …}` attendu.")
    genre = changement["type"]
    if genre == "texte":
        _texte(etat, changement)
    elif genre == "gabarit":
        _, diapo = _diapositive(etat, changement.get("chemin"))
        gabarit = changement.get("gabarit")
        if gabarit not in rendu.GABARITS:
            raise ErreurProjet(f"Gabarit inconnu : {gabarit!r}.")
        diapo.choisir("gabarits", "", gabarit)
        diapo.choisir("origines_gabarits", "", UTILISATEUR)
        diapo.gabarit_choisi = True
        # Ses graphiques changent ou disparaissent : leurs choix restent des préférences.
        diapo.exigences.clear()
    elif genre == "composition":
        diapo, suffixe, _ = _graphique(etat, changement.get("chemin"))
        composition = rendu.composition_canonique(changement.get("composition"))
        if composition is None:
            raise ErreurProjet(f"Composition inconnue : {changement.get('composition')!r}.")
        diapo.choisir("compositions", suffixe, composition)
        diapo.choisir("origines", suffixe, UTILISATEUR)
        if composition == rendu.TABLEAU:
            # Un tableau ne dessine pas une mesure seule : la mesure choisie reste une
            # préférence, reprise si le graphique revient à une composition qui la dessine.
            diapo.exigences.get(suffixe, {}).pop("mesure", None)
        diapo.exiger(suffixe, "composition", composition)
    elif genre == "mesure":
        diapo, suffixe, id_analyse = _graphique(etat, changement.get("chemin"))
        mesure = changement.get("mesure")
        if mesure not in _mesures(donnees.analyse(id_analyse)):
            raise ErreurProjet(
                "Mesure refusée : elle n'est pas une mesure lisible de ce graphique."
            )
        diapo.choisir("mesures", suffixe, [mesure])
        diapo.choisir("origines_mesures", suffixe, UTILISATEUR)
        # La composition choisie avant reste une préférence : la règle la remplace si elle ne
        # convient plus à la mesure.
        diapo.exigences.get(suffixe, {}).pop("composition", None)
        diapo.exiger(suffixe, "mesure", mesure)
    elif genre == "mise_en_avant":
        diapo, suffixe, _ = _graphique(etat, changement.get("chemin"))
        modalite = changement.get("modalite")
        if modalite is not None and not isinstance(modalite, str):
            raise ErreurProjet("Mise en avant invalide : une modalité ou `null` attendu.")
        diapo.choisir("mises_en_avant", suffixe, modalite)
        diapo.exiger(suffixe, "mise_en_avant", modalite)
    elif genre == "ordre":
        _, diapo = _diapositive(etat, changement.get("chemin"))
        _inserer(etat, diapo, changement.get("vers"))
    elif genre == "supprimer":
        _, diapo = _diapositive(etat, changement.get("chemin"))
        if sum(len(s.diapositives) for s in etat.sections) <= 1:
            raise ErreurProjet("Un support garde au moins une diapositive.")
        _retirer(etat, diapo)
        etat.sections = [s for s in etat.sections if s.diapositives]
    elif genre in ("annexe", "cle"):
        _, diapo = _diapositive(etat, changement.get("chemin"))
        valeur = changement.get("valeur")
        if not isinstance(valeur, bool):
            raise ErreurProjet(f"{genre} : `valeur` booléenne attendue.")
        diapo.champs[genre] = valeur
        cles = sum(d.champs.get("cle") is True for s in etat.sections for d in s.diapositives)
        if (
            genre == "cle"
            and valeur
            and cles > config.MAX_CLES
            and "TROP_DE_CLES" in config.REGLES_BLOQUANTES
            and supports._actif_avert("TROP_DE_CLES")
        ):
            raise ErreurProjet(f"Diapositives clés : {cles}, {config.MAX_CLES} au plus.")
    elif genre == "ajouter":
        _ajouter(etat, donnees, changement)
    else:
        raise ErreurProjet(f"Changement inconnu : {genre!r}.")


def _mesures(a: rendu.Analyse) -> list[str]:
    """Les colonnes nombre lisibles (ni sensibles ni masquées) d'une analyse."""
    if a.verrouillee:
        return []
    return [
        c.nom
        for c in a.colonnes
        if c.type == "nombre" and not c.sensible and c.nom not in a.masquees
    ]


# --- Préparer, contrôler -----------------------------------------------------------------------


def _demande_d_une_analyse(id_analyse: str) -> supports.DemandeSupport:
    """Une demande minimale qui cite `id_analyse` (pour `supports._recette`)."""
    diapositive = supports.Diapositive(analyse=id_analyse, titre=id_analyse)
    return supports.DemandeSupport(
        titre=id_analyse,
        sections=[supports.Section(titre=id_analyse, diapositives=[diapositive])],
        conclusion=[id_analyse],
    )


def _provenance(dossier: Path, figee: Any, ids: list[str]) -> dict[str, Any]:
    """La provenance figée de la version, plus celle des analyses ajoutées."""
    base = figee if isinstance(figee, dict) else {"sources": [], "analyses": []}
    if not ids:
        return base
    ajout = supports._provenance(dossier, ids)
    sources = [s for s in base.get("sources") or [] if isinstance(s, dict)]
    tables = {s.get("table") for s in sources}
    return {
        **base,
        "sources": [*sources, *(s for s in ajout["sources"] if s.get("table") not in tables)],
        "analyses": [*(base.get("analyses") or []), *ajout["analyses"]],
    }


def _preparer(
    racine: Path, projet: str, support: str, version: int, changements: list[Any]
) -> tuple[_Preparation, _Donnees]:
    dossier = projet_existant(racine, projet)
    dossier_version, rejeu = supports.lire_rejeu(racine, projet, support, version)
    en_place = supports._demande_de(rejeu)
    requetes_ = [r for r in rejeu.get("requetes") or [] if isinstance(r, dict)]
    contenus = supports._contenus_figes(dossier_version, en_place)
    rattaches = supports.contenus_rattaches(dossier_version / supports.DOSSIER_DONNEES, rejeu)
    figee = supports._fiche_de(dossier_version).get("provenance")
    copies = supports.copies_figees(rejeu, figee, {**rattaches, **contenus})
    donnees = _Donnees(racine, dossier, contenus, requetes_, rattaches, copies)
    etat = _charger(en_place, rejeu)
    avant = _empreinte(etat)
    for changement in changements:
        _appliquer(etat, donnees, changement)
    demande = _demande(etat)
    ids = list(dict.fromkeys(i for _, d in supports._diapositives(demande) for i in d.ids()))
    cartes, exigences = _cartes(etat)
    contexte = donnees.contexte()
    ids_support = set(ids)
    chemins = _chemins(etat)
    neuves = [d for s in etat.sections for d in s.diapositives if d.neuve and not d.gabarit_choisi]
    if neuves:
        # Spec 85 : la forme d'une diapositive ajoutée vient de la table du moteur.
        tables, contrats_, metriques_, regles = contexte
        du_moteur, _ = supports._gabarits_du_moteur(demande, tables, contrats_, metriques_, regles)
        for diapo in neuves:
            chemin = chemins[id(diapo)]
            cartes["gabarits"][chemin] = du_moteur.get(chemin, "preuve")
            cartes["origines_gabarits"][chemin] = MOTEUR
    lues = dict(supports._diapositives(demande))
    for section in etat.sections:
        for diapo in section.diapositives:
            if not diapo.gabarit_choisi:
                continue
            chemin = chemins[id(diapo)]
            gabarit = cartes["gabarits"].get(chemin)
            possibles = _gabarits(lues[chemin], contexte, ids_support)
            refus = next(
                (g for g in possibles if g["gabarit"] == gabarit and not g["possible"]), None
            )
            if refus is not None:
                raise ErreurProjet(f"Gabarit refusé pour {chemin} : {refus['raison']}")
    sources = rejeu.get("sources")
    preparation = _Preparation(
        dossier=dossier,
        dossier_version=dossier_version,
        demande=demande,
        saisis=_saisis(etat),
        # Données figées de la version entières (un texte du support peut citer une analyse dont
        # la diapositive est supprimée), plus les analyses ajoutées.
        contenus=dict(donnees.contenus),
        requetes=donnees.recettes,
        sources={**donnees.sources, **(sources if isinstance(sources, dict) else {})},
        provenance=_provenance(dossier, figee, donnees.ajoutees),
        cartes=cartes,
        exigences=exigences,
        rattaches=donnees.rattaches,
        comptages=supports.comptages_figes(rejeu),
        copies=donnees.copies,
        modifie=_empreinte(etat) != avant,
    )
    return preparation, donnees


def _empreinte(etat: _Etat) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[str]]:
    """La demande, les choix et les textes saisis de l'état, pour savoir si l'édition change
    quelque chose."""
    return (
        _demande(etat).model_dump(mode="json", exclude_none=True),
        _cartes(etat)[0],
        _saisis(etat),
    )


def _controle(exigences: dict[str, dict[str, Any]]) -> Callable[[dict[str, Any]], str | None]:
    """Refuse un support résolu où un choix de l'édition n'a pas pris (`exigees` de la spec 55,
    étendu à la mesure et à la mise en avant)."""
    formes = supports._formes_attendues()

    def controler(resolu: dict[str, Any]) -> str | None:
        graphiques = supports._graphiques(resolu)
        for chemin, exigence in exigences.items():
            g = graphiques.get(chemin)
            if "composition" in exigence:
                voulue = exigence["composition"]
                if g is None or g.get("composition") != voulue:
                    forme = formes.get(voulue, "une autre forme de données")
                    return f"Composition refusée pour {chemin} : {voulue} demande {forme}."
            if "mesure" in exigence and (
                g is None or g["encodage"].get("valeurs") != [exigence["mesure"]]
            ):
                return f"Mesure refusée pour {chemin} : ce graphique ne peut pas la montrer seule."
            if "mise_en_avant" in exigence and (
                g is None or g.get("mise_en_avant") != exigence["mise_en_avant"]
            ):
                return (
                    f"Mise en avant refusée pour {chemin} : cette valeur n'est pas une barre ou "
                    "une part de ce graphique."
                )
        return None

    return controler


def _recomposer(
    racine: Path,
    projet: str,
    support: str,
    preparation: _Preparation,
    *,
    apercu: bool,
    exigees: dict[str, str] | None = None,
    suivi: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cartes = preparation.cartes
    return supports.recomposer(
        racine,
        projet,
        support,
        preparation.demande,
        preparation.saisis,
        "edition",
        requetes=preparation.requetes,
        sources=preparation.sources,
        contenus=preparation.contenus,
        provenance=preparation.provenance,
        compositions=cartes["compositions"],
        origines=cartes["origines"],
        exigees=exigees,
        mesures=cartes["mesures"],
        gabarits=cartes["gabarits"],
        origines_gabarits=cartes["origines_gabarits"],
        suivi=suivi,
        origines_mesures=cartes["origines_mesures"],
        mises_en_avant=cartes["mises_en_avant"],
        apercu=apercu,
        controle=_controle(preparation.exigences),
        rattaches=preparation.rattaches,
        comptages=preparation.comptages,
        copies=preparation.copies,
    )


def _liste(changements: Any) -> list[Any]:
    if not isinstance(changements, list):
        raise ErreurProjet("Changements invalides : une liste attendue.")
    return changements


def appliquer(
    racine: Path,
    projet: str,
    support: str,
    version: int,
    changements: list[Any],
    *,
    exigees: dict[str, str] | None = None,
    suivi: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Publie, sans contrôle de la dernière version, la version suivante de `support` avec
    `changements` appliqués à `version` ; rend sa fiche. Cœur de `publier`, de
    `supports.modifier_textes` et de `supports.changer_composition`."""
    preparation, _ = _preparer(racine, projet, support, version, _liste(changements))
    return _recomposer(
        racine, projet, support, preparation, apercu=False, exigees=exigees, suivi=suivi
    )


# --- Fonctions publiques -----------------------------------------------------------------------


def _analyses_du_projet(dossier: Path) -> list[dict[str, str]]:
    """Les analyses du projet qu'on peut ajouter : `{id, description}`, description masquée. Une
    analyse périmée n'en est pas (`_ajouter`)."""
    dossier_analyses = sous(dossier, "analyses")
    if not dossier_analyses.is_dir():
        return []
    metas: dict[str, dict[str, Any]] = {}
    copies: dict[str, Copie] = {}
    perimees = requetes.perimees(dossier)
    for fichier in sorted(dossier_analyses.glob("*.json")):
        if not RE_PROJET.fullmatch(fichier.stem) or not _a_jour(dossier, fichier.stem, perimees):
            continue
        if fichier.with_suffix(".csv").is_file():
            meta = metas[fichier.stem] = supports._meta(dossier, fichier.stem)
            with contextlib.suppress(OSError):
                contenu = fichier.with_suffix(".csv").read_bytes()
                copies[fichier.stem] = requetes.copie_d_analyse(contenu, meta)
    sqls = {i: m.get("sql") if isinstance(m.get("sql"), str) else None for i, m in metas.items()}
    regles = requetes.masquage(dossier, sqls, copies)
    return [
        {
            "id": i,
            "description": regles.texte(d) if isinstance(d := m.get("description"), str) else "",
        }
        for i, m in metas.items()
    ]


def _possibles(
    resolu: dict[str, Any], demande: supports.DemandeSupport, donnees: _Donnees
) -> dict[str, Any]:
    contexte = donnees.contexte()
    tables, contrats_, metriques_, regles = contexte
    ids_support = {i for _, d in supports._diapositives(demande) for i in d.ids()}
    formes = supports._formes_attendues()
    graphiques: dict[str, Any] = {}
    for chemin, g in supports._graphiques(resolu).items():
        candidates = g.get("candidates") or []
        id_analyse = g.get("analyse")
        mesures: list[str] = []
        if isinstance(id_analyse, str) and id_analyse in tables:
            a = rendu.analyse(id_analyse, tables[id_analyse], contrats_, metriques_, regles)
            mesures = _mesures(a)
        graphiques[chemin] = {
            "compositions": [
                {"composition": c, "possible": True}
                if c in candidates
                else {"composition": c, "possible": False, "raison": f"{c} demande {formes[c]}."}
                for c in rendu.COMPOSITIONS
            ],
            "mesures": mesures,
        }
    return {
        "diapositives": {
            chemin: {"gabarits": _gabarits(d, contexte, ids_support)}
            for chemin, d in supports._diapositives(demande)
        },
        "graphiques": graphiques,
        "analyses": _analyses_du_projet(donnees.dossier),
    }


def apercu(
    racine: Path, projet: str, support: str, version: int, changements: list[Any]
) -> dict[str, Any]:
    """Spec 89 : le support de l'édition en cours, sans rien écrire. `{support, logo, possibles,
    textes, textes_non_verifies}` ; `support` a la forme de `supports.lire_support`, `textes`
    celle de `supports.lire_textes`. `changements` peut être vide (entrée en mode édition)."""
    preparation, donnees = _preparer(racine, projet, support, version, _liste(changements))
    sortie = _recomposer(racine, projet, support, preparation, apercu=True)
    resolu: dict[str, Any] = sortie["resolu"]
    marque = resolu.get("marque")
    if isinstance(marque, dict):
        # Comme à la publication : sans fichier de logo, la marque n'en a pas.
        nom = marque.get("logo")
        if nom not in LOGOS or not sous(donnees.dossier, "marque", nom).is_file():
            marque["logo"] = None
    tables, contrats_, metriques_, regles = donnees.contexte()
    descriptions = {
        r["id"]: r["description"]
        for r in preparation.requetes
        if isinstance(r.get("id"), str) and isinstance(r.get("description"), str)
    }
    demande = preparation.demande
    return {
        "support": rendu.lisible(resolu, tables, contrats_, metriques_, regles, descriptions),
        "logo": supports._logo_lisible(preparation.dossier_version, resolu),
        "possibles": _possibles(resolu, demande, donnees),
        "textes": [
            {"chemin": c, "texte": t, "limite": supports.limite_d_edition(c)}
            for c, t, _ in supports._entrees(demande)
        ],
        "textes_non_verifies": sortie["textes_non_verifies"],
    }


def publier(
    racine: Path, projet: str, support: str, version: int, changements: list[Any]
) -> dict[str, Any]:
    """Spec 89 : publie l'édition en cours en une seule version (origine `edition`) sur les
    données figées de `version`, qui doit être la dernière. Rend sa fiche. Refus
    (`ErreurProjet`, rien d'écrit) : liste vide, version dépassée, changement refusé, aucun
    changement qui modifie le support."""
    if not isinstance(changements, list) or not changements:
        raise ErreurProjet(AUCUN_CHANGEMENT)
    dossier = projet_existant(racine, projet)
    if not isinstance(support, str) or not RE_PROJET.fullmatch(support):
        raise ErreurProjet(f"Identifiant de support invalide : {support!r}.")
    dossier_support = sous(dossier, "supports", support)
    versions = versions_support(dossier_support) if dossier_support.is_dir() else {}
    if not versions:
        raise ErreurProjet(f"Support inconnu : {support}.")
    if version != max(versions):
        raise ErreurProjet(VERSION_DEPASSEE)
    preparation, _ = _preparer(racine, projet, support, version, changements)
    if not preparation.modifie:
        raise ErreurProjet(SANS_EFFET)
    suivi: dict[str, Any] = {}
    fiche = _recomposer(racine, projet, support, preparation, apercu=False, suivi=suivi)
    # Une publication de plus : même événement `support` qu'une composition.
    with contextlib.suppress(Exception):  # le journal ne bloque jamais une publication
        supports._noter_composition({"dossier": dossier, **suivi}, Resultat(True, "", fiche))
    return fiche
