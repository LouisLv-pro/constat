"""Ce que l'agent enregistre dans le projet (spec 92, décision 0028) : note, événement, terme,
métrique, documentation d'une source.

`prevoir` juge sans écrire (ajout, modification ou refus, avec avant et après), `appliquer` écrit,
`retirer` annule un ajout. Les contrôles et l'écriture sont ceux des Paramètres ; un verrou par
projet couvre la lecture, la fusion et l'écriture (les outils d'un message tournent en parallèle).
"""

import hashlib
import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from constat import (
    config,
    contrats,
    evenements,
    journal,
    metriques,
    periodes,
    projets,
    requetes,
    supports,
)
from constat.projets import ErreurProjet, projet_existant

RETIRABLES = ("note", "evenement", "terme")
CHAMPS_EVENEMENT = ("debut", "fin", "titre", "description", "mesures")
CHAMPS_TERME = ("terme", "definition", "formule", "synonymes", "colonnes")
CHAMPS_DOC_SOURCE = ("titre", "description", "grain")
CHAMPS_DOC_COLONNE = ("libelle", "description", "unite")
LONGUEUR_LIBELLE = 80
MIN_VALEUR_SENSIBLE = 3
CHAMPS_NON_LIBRES = ("debut", "fin", "id", "table", "polarite")
# Aucun chevron ni saut de ligne dans un libellé : il est recopié dans la queue du tour.
RE_CONTROLE = re.compile(r"[\x00-\x1f\x7f\x85\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}<>]+")
RE_DATE_DE_NOTE = re.compile(r"^\s*(?:-\s+)?(?:\d{4}-\d{2}-\d{2} : )?")
DISPARU = "L'élément à remplacer a changé entre-temps : rien n'est écrit."

_VERROUS: dict[Path, threading.Lock] = {}
_VERROU_REGISTRE = threading.Lock()


@dataclass
class _Plan:
    nature: str  # `ajout` ou `modification`
    cle: str
    avant: dict[str, Any] | None
    apres: dict[str, Any]
    libelle: str
    ecrire: Callable[[], object]


def _verrou(dossier: Path) -> threading.Lock:
    with _VERROU_REGISTRE:
        return _VERROUS.setdefault(dossier, threading.Lock())


def _libelle(texte: str) -> str:
    ligne = RE_CONTROLE.sub(" ", texte).strip()
    return ligne if len(ligne) <= LONGUEUR_LIBELLE else ligne[: LONGUEUR_LIBELLE - 1] + "…"


def _empreinte(element: object) -> str:
    brut = json.dumps(element, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(brut.encode()).hexdigest()[:16]


def _meme(a: object, b: object) -> bool:
    return str(a or "").strip().casefold() == str(b or "").strip().casefold()


def _cites(contenu: dict[str, Any], champs: tuple[str, ...]) -> dict[str, Any]:
    """Les champs donnés : une modification garde les autres."""
    return {c: contenu[c] for c in champs if contenu.get(c) is not None}


def _textes(valeur: object) -> list[str]:
    if isinstance(valeur, str):
        return [valeur]
    if isinstance(valeur, dict):
        return [t for v in valeur.values() for t in _textes(v)]
    if isinstance(valeur, list):
        return [t for v in valeur for t in _textes(v)]
    return []


def _refuser_les_valeurs_sensibles(dossier: Path, contenu: dict[str, Any]) -> None:
    """Règle de la spec 20 : aucune valeur d'une colonne sensible dans un texte écrit. Les dates
    et les noms (id, table, colonne) ne sont pas des textes libres : une valeur numérique sensible
    les refuserait tous."""
    from constat import (
        assistant,
    )  # import différé : `assistant` importe `middleware`, qui importe ceci

    regles = requetes.masquage(dossier, {})
    if regles.illisible:
        raise ErreurProjet("Les valeurs sensibles du projet ne se lisent pas : rien n'est écrit.")
    valeurs = [v.casefold() for v in regles.valeurs if len(v) >= MIN_VALEUR_SENSIBLE]
    for champ, valeur in contenu.items():
        if champ in CHAMPS_NON_LIBRES:
            continue
        if champ == "colonnes" and isinstance(valeur, list):
            valeur = [
                {k: v for k, v in c.items() if k != "nom"} for c in valeur if isinstance(c, dict)
            ]
        texte = " ".join(_textes(valeur)).casefold()
        if any(assistant._cite(v, texte) for v in valeurs):
            raise ErreurProjet(
                f"Le champ {champ} cite une valeur d'une colonne sensible : reformule-le."
            )


def _refuser_un_fichier_illisible(dossier: Path, nom: str) -> None:
    """Les lectures rendent une liste vide pour un fichier illisible : écrire effacerait tout."""
    chemin = projets.sous(dossier, nom)
    if not chemin.is_file():
        return
    try:
        lisible = isinstance(projets.lire_json(chemin), list)
    except (OSError, ValueError):
        lisible = False
    if not lisible:
        raise ErreurProjet(f"Le fichier {nom} du projet est illisible : rien n'est écrit.")


def _texte_de_note(ligne: str) -> str:
    return RE_DATE_DE_NOTE.sub("", ligne).strip()


def _forme(texte: str) -> str:
    """Ni la casse, ni les espaces, ni le point final ne font deux notes."""
    return " ".join(texte.split()).casefold().rstrip(" .")


def _note(racine: Path, projet: str, contenu: dict[str, Any], remplace: str = "") -> _Plan:
    ligne, _ = projets.preparer_note(projet_existant(racine, projet), contenu.get("note"))
    cle = ligne.strip()
    texte = _texte_de_note(cle)
    lignes = projets.lire_memoire(racine, projet).splitlines()
    pareille = next((li for li in lignes if _forme(_texte_de_note(li)) == _forme(texte)), None)
    if pareille is not None:
        connue = _libelle(_texte_de_note(pareille))
        raise ErreurProjet(f"Cette note est déjà retenue : « {connue} »")
    if remplace:
        if remplace not in lignes:
            raise ErreurProjet(DISPARU)
        lignes[lignes.index(remplace)] = cle
        memoire = "\n".join(lignes) + "\n"
        return _Plan(
            "modification",
            cle,
            {"note": _texte_de_note(remplace)},
            {"note": texte},
            _libelle(texte),
            lambda: projets.definir_memoire(racine, projet, memoire),
        )
    return _Plan(
        "ajout",
        cle,
        None,
        {"note": texte},
        _libelle(texte),
        lambda: projets.ajouter_note(racine, projet, texte),
    )


def _sans_id(evenement: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in evenement.items() if k != "id"}


def cle_evenement(debut: object, titre: object) -> str:
    return json.dumps([debut, titre], ensure_ascii=False)


def _evenement(racine: Path, projet: str, contenu: dict[str, Any], remplace: str = "") -> _Plan:
    _refuser_un_fichier_illisible(projet_existant(racine, projet), evenements.FICHIER)
    tous = evenements.lire(racine, projet)
    cites = _cites(contenu, CHAMPS_EVENEMENT)
    rang = next(
        (
            i
            for i, e in enumerate(tous)
            if _meme(e.get("debut"), cites.get("debut"))
            and _meme(e.get("titre"), cites.get("titre"))
        ),
        None,
    )
    ancien = None if rang is None else tous[rang]
    if ancien is not None:
        del cites["titre"]  # même titre : la casse enregistrée reste
    elif remplace:
        # L'empreinte, et non l'`id` : modifié pendant que la carte attend, il n'est plus celui montré.
        ancien = next((e for e in tous if _empreinte(e) == remplace), None)
        if ancien is None:
            raise ErreurProjet(DISPARU)
        # Un début corrigé ne garde pas l'ancienne fin ; tout autre champ non cité est gardé.
        if not _meme(ancien.get("debut"), cites.get("debut")):
            cites = {"fin": None, **cites}
    nouveau = evenements.valider({**(ancien or {}), **cites})
    liste = list(tous)
    if ancien is None:
        if len(tous) >= config.MAX_EVENEMENTS:
            raise ErreurProjet("Le contexte métier est plein.")
        liste.append(nouveau)
    else:
        liste[tous.index(ancien)] = {"id": ancien["id"], **nouveau}
    return _Plan(
        "ajout" if ancien is None else "modification",
        cle_evenement(nouveau["debut"], nouveau["titre"]),
        None if ancien is None else _sans_id(ancien),
        nouveau,
        _libelle(f"{nouveau['debut']}, {nouveau['titre']}"),
        lambda: evenements.definir(racine, projet, liste),
    )


def _refuser_un_synonyme(nouveau: dict[str, Any], tous: list[dict[str, Any]]) -> None:
    """Spec 114 : un nouveau terme déjà connu sous un autre nom."""
    nom, synonymes = nouveau["terme"], nouveau.get("synonymes") or []
    for terme in tous:
        connu = terme.get("terme")
        if any(_meme(nom, s) for s in terme.get("synonymes") or []):
            lien = f"« {_libelle(nom)} » est déjà un synonyme"
        elif any(_meme(connu, s) for s in synonymes):
            lien = f"« {_libelle(nom)} » est donné comme synonyme"
        else:
            continue
        raise ErreurProjet(
            f"{lien} du terme « {_libelle(str(connu))} » : rappelle l'outil avec ce terme pour le "
            "compléter."
        )


def _terme(racine: Path, projet: str, contenu: dict[str, Any]) -> _Plan:
    dossier = projet_existant(racine, projet)
    _refuser_un_fichier_illisible(dossier, "glossaire.json")
    tous = projets._lire_termes(dossier)
    cites = _cites(contenu, CHAMPS_TERME)
    rang = next((i for i, t in enumerate(tous) if _meme(t.get("terme"), cites.get("terme"))), None)
    ancien = None if rang is None else tous[rang]
    if ancien is not None:
        del cites["terme"]
    # Seul l'élément touché est validé : un autre terme, lié à une source supprimée depuis, ne
    # bloque ni un ajout ni une annulation.
    (nouveau,) = projets.valider_termes(dossier, [{**(ancien or {}), **cites}])
    liste = list(tous)
    if ancien is None:
        _refuser_un_synonyme(nouveau, tous)
    if rang is None:
        liste.append(nouveau)
    else:
        liste[rang] = nouveau
    return _Plan(
        "ajout" if ancien is None else "modification",
        nouveau["terme"],
        ancien,
        nouveau,
        _libelle(nouveau["terme"]),
        lambda: projets.ecrire_json(projets.sous(dossier, "glossaire.json"), liste),
    )


def _metrique(racine: Path, projet: str, contenu: dict[str, Any]) -> _Plan:
    _refuser_un_fichier_illisible(projet_existant(racine, projet), metriques.FICHIER)
    tous = metriques._lire_fichier(projet_existant(racine, projet))
    cites = _cites(contenu, metriques.CHAMPS)
    rang = next(
        (i for i, m in enumerate(tous) if isinstance(m, dict) and m.get("id") == cites.get("id")),
        None,
    )
    ancien = None if rang is None else tous[rang]
    liste = list(tous)
    if rang is None:
        liste.append(cites)
        rang = len(tous)
    else:
        liste[rang] = {**tous[rang], **cites}
    nouveau = metriques.verifier(racine, projet, liste)[rang]
    return _Plan(
        "ajout" if ancien is None else "modification",
        nouveau["id"],
        ancien,
        nouveau,
        _libelle(nouveau["libelle"]),
        lambda: metriques.definir(racine, projet, liste),
    )


def _refuser_les_autres(recus: dict[str, Any], permis: tuple[str, ...], ou: str) -> None:
    autres = [c for c in recus if c not in permis]
    if autres:
        raise ErreurProjet(
            f"Champ refusé {ou} : {', '.join(map(str, autres))}. Permis : {', '.join(permis)} ; "
            "le reste se règle dans les Paramètres."
        )


def _ecritures(jour: str) -> list[str]:
    """Une date ISO comme un texte peut l'écrire : ISO, `12/01/2026`, « 12 janvier 2026 »."""
    try:
        d = date.fromisoformat(jour[:10])
    except ValueError:
        return []
    quantieme = "1er" if d.day == 1 else str(d.day)
    return [d.isoformat(), f"{d:%d/%m/%Y}", f"{quantieme} {periodes.MOIS[d.month - 1]} {d.year}"]


def _refuser_l_etendue_du_fichier(dossier: Path, table: str, apres: dict[str, Any]) -> None:
    """Le nombre de lignes et les dates extrêmes changent au dépôt suivant (ou seuls, pour une
    source liée) : la documentation deviendrait fausse. L'agent les lit déjà dans le profil."""
    profil = projets.profils_des_sources(dossier).get(table, {})
    etendue = [f"{profil.get('lignes')} lignes"]
    for colonne in profil.get("colonnes") or []:
        if colonne.get("type") == "date":
            etendue += _ecritures(str(colonne.get("min"))) + _ecritures(str(colonne.get("max")))
    # « 1 250 lignes » : les espaces de milliers sont retirés.
    texte = re.sub(r"(?<=\d)\s(?=\d{3}(?!\d))", "", " ; ".join(_textes(apres)))
    cites = [e for e in etendue if re.search(rf"(?<!\d){re.escape(e)}", texte, re.IGNORECASE)]
    if cites:
        raise ErreurProjet(
            f"À retirer de la documentation : {', '.join(dict.fromkeys(cites))}. Le nombre de "
            "lignes et la période changent quand le fichier est mis à jour."
        )


def _source(racine: Path, projet: str, contenu: dict[str, Any]) -> _Plan:
    dossier = projet_existant(racine, projet)
    table = contenu.get("table")
    if not isinstance(table, str) or not projets.RE_TABLE.fullmatch(table):
        raise ErreurProjet(f"Source inconnue : {str(table)[:60]!r}.")
    _refuser_les_autres(contenu, ("table", *CHAMPS_DOC_SOURCE, "colonnes"), "pour la source")
    contrat = contrats.contrat_de(dossier, table)
    actuelles = {c["nom"]: c for c in contrat.get("colonnes") or []}
    recues = contenu.get("colonnes") or []
    if not isinstance(recues, list) or not all(isinstance(c, dict) for c in recues):
        raise ErreurProjet("`colonnes` : une liste d'objets {nom, libelle, description, unite}.")

    def texte(valeur: object, champ: str, limite: int) -> str:
        if not isinstance(valeur, str):
            raise ErreurProjet(f"{champ} : un texte est attendu.")
        if len(valeur) > limite:
            raise ErreurProjet(f"{champ} trop long : {limite} caractères au plus.")
        return valeur

    apres: dict[str, Any] = {"table": table}
    for champ, valeur in _cites(contenu, CHAMPS_DOC_SOURCE).items():
        apres[champ] = texte(valeur, champ, contrats.CHAMPS_SOURCE[champ])
    avant: dict[str, Any] = {champ: contrat.get(champ) or "" for champ in apres}
    colonnes_avant, colonnes_apres = [], []
    for colonne in recues:
        _refuser_les_autres(colonne, ("nom", *CHAMPS_DOC_COLONNE), "pour une colonne")
        nom = colonne.get("nom")
        if not isinstance(nom, str) or nom not in actuelles:
            raise ErreurProjet(f"Colonne inconnue dans {table} : {str(nom)[:60]!r}.")
        cites = {
            champ: texte(valeur, f"{champ} de {nom}", contrats.CHAMPS_COLONNE[champ])
            for champ, valeur in _cites(colonne, CHAMPS_DOC_COLONNE).items()
        }
        colonnes_apres.append({"nom": nom, **cites})
        # Un libellé prérempli par une règle (sans origine) n'est pas une documentation existante.
        connus = dict(actuelles[nom])
        if "libelle" not in (connus.get("origines") or {}):
            connus["libelle"] = ""
        colonnes_avant.append({"nom": nom, **{c: connus.get(c) or "" for c in cites}})
    if len(apres) == 1 and not colonnes_apres:
        raise ErreurProjet("Rien à enregistrer : titre, description, grain ou colonnes.")
    deja = any(v for c, v in avant.items() if c != "table") or any(
        v for colonne in colonnes_avant for c, v in colonne.items() if c != "nom"
    )
    if colonnes_apres:
        apres["colonnes"], avant["colonnes"] = colonnes_apres, colonnes_avant
    _refuser_l_etendue_du_fichier(dossier, table, apres)
    return _Plan(
        "modification" if deja else "ajout",
        table,
        avant if deja else None,
        apres,
        _libelle(table),
        lambda: contrats.definir_contrat(racine, projet, table, apres, origine="assistant"),
    )


PLANS: dict[str, Callable[[Path, str, dict[str, Any]], _Plan]] = {
    "note": _note,
    "evenement": _evenement,
    "terme": _terme,
    "metrique": _metrique,
    "source": _source,
}


def texte_compare(objet: object, element: dict[str, Any]) -> str:
    """Spec 114 : ce que Jev lit d'une note ou d'un événement."""
    if objet == "note":
        return str(element.get("note"))
    fin = f" au {element['fin']}" if element.get("fin") else ""
    detail = f" : {element['description']}" if element.get("description") else ""
    return f"{element.get('debut')}{fin}, {element.get('titre')}{detail}"


def a_comparer(
    racine: Path, projet: str, objet: object, apres: dict[str, Any]
) -> tuple[str, list[tuple[str, str]]]:
    """Spec 114 : le texte d'une note ou d'un événement à ajouter, et ceux du même type déjà
    enregistrés, `(clé, texte)`. La clé est la ligne d'une note, l'empreinte d'un événement."""
    if objet == "note":
        lignes = projets.lire_memoire(racine, projet).splitlines()
        existants = [(li, _texte_de_note(li)) for li in lignes if _texte_de_note(li)]
    elif objet == "evenement":
        tous = evenements.lire(racine, projet)
        existants = [(_empreinte(e), texte_compare(objet, e)) for e in tous]
    else:
        return "", []
    return texte_compare(objet, apres), existants


def deja_present(texte: str, dans_ce_tour: bool = False) -> str:
    """Ce que le modèle lit quand Jev reconnaît l'information (spec 114) : jamais un refus muet. Un
    ajout du tour n'est pas à annoncer comme un doublon (décision 0039)."""
    if dans_ce_tour:
        return f"Tu viens de l'enregistrer dans ce tour : « {_libelle(texte)} ». Rien à refaire."
    return (
        f"Déjà enregistré : « {_libelle(texte)} ». Rien n'a été écrit. Dis-le à l'utilisateur ; s'il "
        "veut garder les deux, rappelle l'outil après sa réponse."
    )


def _plan(racine: Path, projet: str, objet: object, contenu: object, remplace: str = "") -> _Plan:
    """Le plan d'écriture, ou `ErreurProjet` qui dit quoi corriger. `remplace` (spec 114) : la clé de
    la note ou de l'événement que celui-ci contredit."""
    contenu = supports.objet_json(contenu)
    if not isinstance(objet, str) or objet not in PLANS:
        raise ErreurProjet(f"Objet inconnu : {str(objet)[:40]!r}.")
    if not isinstance(contenu, dict):
        raise ErreurProjet("`contenu` : un objet est attendu.")
    dossier = projet_existant(racine, projet)
    _refuser_les_valeurs_sensibles(dossier, contenu)
    if remplace and objet == "note":
        plan = _note(racine, projet, contenu, remplace)
    elif remplace and objet == "evenement":
        plan = _evenement(racine, projet, contenu, remplace)
    else:
        plan = PLANS[objet](racine, projet, contenu)
    avant = plan.avant
    if avant is not None and not any(
        (avant.get(champ) or "") != (valeur or "")
        for champ, valeur in plan.apres.items()
        if champ in avant or champ in contenu
    ):
        raise ErreurProjet(f"« {plan.libelle} » est déjà enregistré ainsi : rien à changer.")
    return plan


def prevoir(
    racine: Path, projet: str, objet: object, contenu: object, remplace: str = ""
) -> dict[str, Any]:
    """Ce que ferait `appliquer`, sans rien écrire : `{nature, objet, cle, avant, apres, libelle,
    raison}`, `nature` valant `ajout`, `modification` ou `refus`."""
    try:
        plan = _plan(racine, projet, objet, contenu, remplace)
    except (ErreurProjet, duckdb.Error, OSError, ValueError, KeyError, TypeError) as erreur:
        raison = str(erreur) if isinstance(erreur, ErreurProjet) else "Contenu illisible."
        return {
            "nature": "refus",
            "objet": objet,
            "cle": "",
            "avant": None,
            "apres": None,
            "libelle": "",
            "raison": raison,
        }
    return {
        "nature": plan.nature,
        "objet": objet,
        "cle": plan.cle,
        "avant": plan.avant,
        "apres": plan.apres,
        "libelle": plan.libelle,
        "raison": "",
    }


def _element(racine: Path, projet: str, objet: str, cle: str) -> object:
    """L'élément enregistré sous `cle`, tel qu'il est maintenant, ou `None`."""
    if objet == "note":
        return cle if cle in projets.lire_memoire(racine, projet).splitlines() else None
    if objet == "evenement":
        debut, titre = json.loads(cle)
        return next(
            (
                _sans_id(e)
                for e in evenements.lire(racine, projet)
                if e.get("debut") == debut and e.get("titre") == titre
            ),
            None,
        )
    dossier = projet_existant(racine, projet)
    if objet == "terme":
        return next((t for t in projets._lire_termes(dossier) if t.get("terme") == cle), None)
    if objet == "metrique":
        brutes = metriques._lire_fichier(dossier)
        return next((m for m in brutes if isinstance(m, dict) and m.get("id") == cle), None)
    return contrats.contrat_de(dossier, cle)


def appliquer(
    racine: Path,
    projet: str,
    objet: object,
    contenu: object,
    *,
    ajout_seul: bool = False,
    remplace: str = "",
) -> dict[str, Any]:
    """Écrit et rend `{nature, objet, cle, empreinte, libelle}` ; un refus lève `ErreurProjet`.
    `ajout_seul` : l'appel a été jugé comme un ajout, il ne modifie rien d'existant."""
    with _verrou(projet_existant(racine, projet)):
        plan = _plan(racine, projet, objet, contenu, remplace)
        if ajout_seul and plan.nature != "ajout":
            raise ErreurProjet(
                f"« {plan.libelle} » existe déjà : rappelle l'outil pour le modifier."
            )
        plan.ecrire()
        return {
            "nature": plan.nature,
            "objet": objet,
            "cle": plan.cle,
            "empreinte": _empreinte(_element(racine, projet, str(objet), plan.cle)),
            "libelle": plan.libelle,
        }


def retirer(racine: Path, projet: str, objet: str, cle: str, empreinte: str) -> dict[str, str]:
    """Annule un ajout : `retire`, `deja_retire`, ou `modifie` (changé depuis, il reste)."""
    if objet not in RETIRABLES:
        raise ErreurProjet("Seuls une note, un événement ou un terme s'annulent ici.")
    dossier = projet_existant(racine, projet)
    with _verrou(dossier):
        try:
            element = _element(racine, projet, objet, cle)
        except (ValueError, TypeError):
            raise ErreurProjet("Élément inconnu.") from None
        if element is None:
            return {"etat": "deja_retire"}
        if _empreinte(element) != empreinte:
            return {"etat": "modifie"}
        if objet == "note":
            lignes = projets.lire_memoire(racine, projet).splitlines(keepends=True)
            lignes.remove(next(ligne for ligne in lignes if ligne.splitlines() == [cle]))
            projets.definir_memoire(racine, projet, "".join(lignes))
        elif objet == "evenement":
            tous = evenements.lire(racine, projet)
            evenements.definir(racine, projet, [e for e in tous if _sans_id(e) != element])
        else:
            tous = projets._lire_termes(dossier)
            projets.ecrire_json(
                projets.sous(dossier, "glossaire.json"), [t for t in tous if t != element]
            )
    noter(dossier, objet, "ajout", "annule", empreinte)
    return {"etat": "retire"}


def annules(dossier: Path) -> dict[str, list[str]]:
    """Les ajouts directs annulés, `{fil: [id d'appel]}` : une annulation vise la dernière écriture
    de la même empreinte. L'interface les relit après un rechargement ; rien ne va au modèle."""
    ecrits: dict[str, tuple[str, str]] = {}
    trouves: dict[str, list[str]] = {}
    for e in journal.evenements(dossier):
        details = e["details"]
        empreinte = details.get("empreinte")
        if e["type"] != "enregistrement" or not isinstance(empreinte, str):
            continue
        appel, fil = details.get("appel"), e["fil"]
        if details.get("issue") == "direct" and isinstance(appel, str) and fil:
            ecrits[empreinte] = (fil, appel)
        elif details.get("issue") == "annule" and empreinte in ecrits:
            fil_ecrit, appel_ecrit = ecrits.pop(empreinte)
            trouves.setdefault(fil_ecrit, []).append(appel_ecrit)
    return trouves


def noter(
    dossier: Path, objet: str, nature: str, issue: str, empreinte: str = "", appel: str = ""
) -> None:
    """Journal : `issue` vaut `direct`, `approuve`, `refuse` ou `annule`. Jamais le texte ; une
    écriture directe et une annulation portent l'empreinte de l'élément, que `retires` et
    `annules` retrouvent, et l'écriture l'id de son appel."""
    journal.noter(
        dossier,
        "enregistrement",
        {"objet": objet, "nature": nature, "issue": issue}
        | ({"empreinte": empreinte} if empreinte else {})
        | ({"appel": appel} if appel else {}),
        fil=journal.fil_courant(),
    )


def retires(racine: Path, projet: str, suivis: dict[str, dict[str, Any]]) -> list[str]:
    """Les libellés des ajouts directs de ce fil que l'utilisateur a annulés. Un élément reformulé
    ou renommé dans les Paramètres n'en est pas un : seule l'annulation notée au journal compte."""
    directs = [
        s
        for s in suivis.values()
        if s.get("etat") == "fait"
        and not s.get("carte")
        and s.get("nature") == "ajout"
        and s.get("objet") in RETIRABLES
    ]
    if not directs:
        return []
    annulees = {
        details.get("empreinte")
        for e in journal.evenements(projet_existant(racine, projet))
        if e.get("type") == "enregistrement"
        and isinstance(details := e.get("details"), dict)
        and details.get("issue") == "annule"
    }
    absents = []
    for suivi in directs:
        if suivi.get("empreinte") not in annulees:
            continue
        try:
            element = _element(racine, projet, suivi["objet"], suivi["cle"])
        except (ErreurProjet, OSError, ValueError, KeyError, TypeError):
            continue
        if element is None:
            absents.append(str(suivi.get("libelle") or ""))
    return list(dict.fromkeys(absents))
