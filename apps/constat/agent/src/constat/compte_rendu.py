"""Spec 93 (décision 0029) : le compte rendu, un support mis en page en A4 portrait.

`paginer` place le contenu d'un support lu (`rendu.lisible`) dans des pages. Rien n'est stocké ni
recopié : un bloc désigne sa diapositive par son `chemin`, sans aucune valeur. Python fixe la
hauteur de chaque bloc et le nombre de lignes de chaque texte ; le web dessine et coupe le surplus.

Les mesures sont en pixels logiques d'une page de 1240 sur 1754, imprimée en A4 à 64 %. Les tailles
de texte sont celles des jetons `slide-*` et `display-md` de `DESIGN.md`, reprises par
`web/src/features/visionneuse/CompteRendu.tsx`.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

FORMES = ("diaporama", "compte_rendu")
MAX_PAGES = 20

LARGEUR_PAGE = 1240
HAUTEUR_PAGE = 1754
MARGE_COTE = 80
MARGE_HAUT = 72
# Pied (20) avec son écart au-dessus et la marge du bas.
BAS_DE_PAGE = 96
LARGEUR_UTILE = LARGEUR_PAGE - 2 * MARGE_COTE
HAUTEUR_UTILE = HAUTEUR_PAGE - MARGE_HAUT - BAS_DE_PAGE
ECART_RANGEES = 28
ECART_COLONNES = 40
ECART = 16
ECART_TITRE = 4  # entre un titre et son sous-titre
ECART_POINTS = 8
PERIODE = 300  # largeur réservée à la période, à droite du sous-titre
DEMI = (LARGEUR_UTILE - ECART_COLONNES) // 2
COLONNE = 304  # commentaire et encadrés à côté d'un graphique

# Hauteur d'une ligne et largeur moyenne d'un caractère, prises larges : un texte estimé trop court
# serait coupé, un texte estimé trop long laisse seulement du blanc.
TITRE_SUPPORT, TITRE, CORPS, SOUS_TITRE = (48, 19.5), (32, 12.6), (30, 10.6), (28, 10.6)
ENCADRE = 121
LEVIER = 64  # le chiffre face à une action, en plus petit
ECART_ANNOTE = 20
REPERE = 24
TABLEAU_ENTETE, TABLEAU_LIGNE, TABLEAU_NOTE = 56, 36, 32
AGRANDISSEMENT = 120

PLEINE_LARGEUR = frozenset(
    {"tableau", "petits_multiples", "carte_chaleur", "rangee_kpi", "cascade"}
)


@dataclass(frozen=True)
class Densite:
    """Une façon de serrer : hauteur d'un graphique et d'un tableau, deux constats par rangée ou un
    seul, lignes d'un sous-titre en demi-largeur."""

    graphique: int
    tableau: int
    deux_colonnes: bool = False
    sous_titre: int = 3


AEREE = Densite(320, 488)
DENSITES = (
    Densite(360, 488),
    Densite(260, 344),
    Densite(260, 344, deux_colonnes=True),
    Densite(200, 272, deux_colonnes=True),
    # Dernier essai avant de laisser un constat hors page.
    Densite(180, 236, deux_colonnes=True, sous_titre=1),
)


def _lignes(texte: object, largeur: int, mesure: tuple[int, float], maximum: int) -> int:
    """Lignes que prend `texte` dans `largeur`, de 0 (vide) à `maximum`. Au-delà d'une ligne, la
    marge de 8 % compte les mots renvoyés à la suivante."""
    longueur = len(texte.strip()) if isinstance(texte, str) else 0
    par_ligne = max(1, int(largeur / mesure[1]))
    if longueur <= par_ligne:
        return min(1, longueur)
    return min(maximum, math.ceil(longueur * 1.08 / par_ligne))


def _empiler(*hauteurs: int, ecart: int = ECART) -> int:
    """Hauteur de morceaux posés l'un sous l'autre ; un morceau vide ne prend pas d'écart."""
    presents = [h for h in hauteurs if h > 0]
    return sum(presents) + ecart * max(0, len(presents) - 1)


def _liste(diapo: Mapping[str, Any], champ: str) -> list[Any]:
    valeur = diapo.get(champ)
    return list(valeur) if isinstance(valeur, Sequence) and not isinstance(valeur, str) else []


def _graphiques(diapo: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [g for g in _liste(diapo, "graphiques") if isinstance(g, Mapping)][:2]


# --- Blocs ---------------------------------------------------------------------------------------


def _entete(support: Mapping[str, Any]) -> dict[str, Any]:
    couverture = next(
        (d for d in _liste(support, "diapositives") if d.get("gabarit") == "couverture"), {}
    )
    marque = support.get("marque")
    logo = isinstance(marque, Mapping) and bool(marque.get("logo"))
    largeur = LARGEUR_UTILE - (240 if logo else 0)  # à droite du titre
    periode = bool(couverture.get("periode"))
    lignes = {
        "titre": _lignes(support.get("titre"), largeur, TITRE_SUPPORT, 3),
        # La période est sur la même ligne, à droite.
        "sous_titre": _lignes(
            support.get("sous_titre"), largeur - (PERIODE if periode else 0), SOUS_TITRE, 2
        ),
    }
    hauteur = _empiler(
        lignes["titre"] * TITRE_SUPPORT[0],
        max(lignes["sous_titre"], int(periode)) * SOUS_TITRE[0],
        ecart=ECART_TITRE,
    )
    return _bloc("entete", "couverture", LARGEUR_UTILE, max(hauteur, 56) + 24, lignes=lignes)


def _bloc(type_: str, chemin: str, largeur: int, hauteur: int, **champs: Any) -> dict[str, Any]:
    return {"type": type_, "chemin": chemin, "largeur": largeur, "hauteur": hauteur, **champs}


def _points(textes: Sequence[Any], largeur: int, maximum: int) -> tuple[list[int], int]:
    lignes = [_lignes(t, largeur, CORPS, maximum) for t in textes]
    return lignes, _empiler(*(n * CORPS[0] for n in lignes), ecart=ECART_POINTS)


def _synthese(diapo: Mapping[str, Any]) -> dict[str, Any]:
    points, hauteur_points = _points(_liste(diapo, "points"), LARGEUR_UTILE - 28, 3)
    lignes = {
        "titre": _lignes(diapo.get("titre"), LARGEUR_UTILE, TITRE, 2),
        "commentaire": _lignes(diapo.get("commentaire"), LARGEUR_UTILE, CORPS, 6),
        "points": points,
    }
    hauteur = _empiler(
        lignes["titre"] * TITRE[0],
        lignes["commentaire"] * CORPS[0],
        ENCADRE if _liste(diapo, "encadres") else 0,
        ECART_ANNOTE if diapo.get("ecart_encadres") else 0,
        hauteur_points,
    )
    return _bloc("synthese", str(diapo.get("chemin")), LARGEUR_UTILE, hauteur, lignes=lignes)


def _suites(diapo: Mapping[str, Any]) -> dict[str, Any]:
    points, hauteur = _points(_liste(diapo, "actions"), LARGEUR_UTILE - 48, 4)
    return _bloc(
        "suites",
        str(diapo.get("chemin")),
        LARGEUR_UTILE,
        _empiler(TITRE[0], hauteur),
        lignes={"points": points},
    )


def _pleine_largeur(diapo: Mapping[str, Any]) -> bool:
    graphiques = _graphiques(diapo)
    return (
        len(graphiques) > 1
        # Le chiffre, sa période et sa variation tiennent côte à côte sur 600 px environ.
        or diapo.get("gabarit") in ("recommandation", "chiffre_heros")
        or any(g.get("composition") in PLEINE_LARGEUR for g in graphiques)
    )


def _hauteur_tableau(graphique: Mapping[str, Any], maximum: int) -> int:
    donnees = graphique.get("donnees")
    donnees = donnees if isinstance(donnees, Mapping) else {}
    note = TABLEAU_NOTE if donnees.get("restantes") else 0
    voulue = TABLEAU_ENTETE + TABLEAU_LIGNE * max(1, len(_liste(donnees, "lignes"))) + note
    return min(voulue, maximum)


def _hauteur_minimale(graphique: Mapping[str, Any]) -> int:
    """Sous cette hauteur, le dessin se chevauche : une ligne de texte par catégorie pour des barres
    couchées, les quatre lignes de texte d'un indicateur au-dessus de sa courbe."""
    composition = graphique.get("composition")
    if composition == "kpi_tendance":
        return 260
    if composition in ("barres", "barres_classees", "contributions", "realise_objectif"):
        donnees = graphique.get("donnees")
        categories = _liste(donnees, "categories") if isinstance(donnees, Mapping) else []
        return 48 + 20 * len(categories)
    return 0


def _hauteur_graphique(graphiques: Sequence[Mapping[str, Any]], densite: Densite) -> int:
    compositions = {g.get("composition") for g in graphiques}
    if compositions == {"tableau"}:
        return max(_hauteur_tableau(g, densite.tableau) for g in graphiques)
    if compositions <= {"rangee_kpi", "chiffre_cle"}:
        return 200
    return max(densite.graphique, *(_hauteur_minimale(g) for g in graphiques))


def _constat(diapo: Mapping[str, Any], densite: Densite, demi: bool) -> dict[str, Any]:
    """Un constat, en pleine largeur ou en demi-largeur. Le commentaire et les encadrés se mettent
    à côté du graphique s'ils y tiennent, sinon au-dessus et dessous."""
    largeur = DEMI if demi else LARGEUR_UTILE
    graphiques = _graphiques(diapo)
    encadres = len(_liste(diapo, "encadres"))
    annotation = ECART_ANNOTE if diapo.get("ecart_encadres") else 0
    lignes: dict[str, Any] = {
        "titre": _lignes(diapo.get("titre"), largeur, TITRE, 4 if demi else 2),
        "sous_titre": _lignes(
            diapo.get("sous_titre"), largeur, SOUS_TITRE, densite.sous_titre if demi else 2
        ),
    }
    # « Point clé » n'est pas repris : la synthèse le dit déjà.
    repere = REPERE if diapo.get("annexe") or diapo.get("modalite") else 0
    titres = _empiler(
        repere,
        lignes["titre"] * TITRE[0],
        lignes["sous_titre"] * SOUS_TITRE[0],
        ecart=ECART_TITRE,
    )
    champs: dict[str, Any] = {
        "lignes": lignes,
        "titres": titres,
        "graphique": None,
        "a_cote": None,
    }

    if diapo.get("gabarit") == "recommandation":
        lignes["points"] = [
            _lignes(p, LARGEUR_UTILE - 400, CORPS, 4) for p in _liste(diapo, "points")
        ]
        rangs = [
            max(n * CORPS[0], LEVIER if i < encadres else 0) for i, n in enumerate(lignes["points"])
        ]
        lignes["commentaire"] = _lignes(diapo.get("commentaire"), largeur, CORPS, 6)
        corps = [*rangs, annotation, lignes["commentaire"] * CORPS[0]]
    elif diapo.get("gabarit") == "chiffre_heros":
        lignes["commentaire"] = _lignes(diapo.get("commentaire"), largeur, CORPS, 10)
        corps = [112, lignes["commentaire"] * CORPS[0]]
    else:
        hauteur = _hauteur_graphique(graphiques, densite) if graphiques else 0
        colonne = _lignes(diapo.get("commentaire"), COLONNE, CORPS, 40)
        chiffres = _empiler(*([ENCADRE] * encadres), annotation)
        tout = _empiler(chiffres, colonne * CORPS[0])
        seul = len(graphiques) == 1 and graphiques[0].get("composition") != "tableau"
        if seul and not demi and 0 < tout <= hauteur:
            champs["a_cote"] = "tout"
        elif seul and not demi and encadres:
            # Le commentaire passe dessous ; le graphique prend au moins la hauteur des chiffres.
            champs["a_cote"] = "encadres"
            hauteur = max(hauteur, chiffres)
        large = largeur - (COLONNE + ECART_COLONNES if champs["a_cote"] else 0)
        if champs["a_cote"] == "tout":
            lignes["commentaire"] = colonne
            corps = [hauteur]
        else:
            lignes["commentaire"] = _lignes(diapo.get("commentaire"), largeur, CORPS, 12)
            rangee = 0 if champs["a_cote"] or not encadres else ENCADRE
            corps = [
                rangee,
                annotation if rangee else 0,
                hauteur,
                lignes["commentaire"] * CORPS[0],
            ]
        if graphiques:
            nombre = len(graphiques)
            champs["graphique"] = {
                "largeur": (large - ECART_COLONNES * (nombre - 1)) // nombre,
                "hauteur": hauteur,
            }
    if "repetition" in diapo:
        champs["repetition"] = diapo["repetition"]
    total = _empiler(titres, *corps)
    return _bloc("constat", str(diapo.get("chemin")), largeur, total, **champs)


# --- Rangées et pages ----------------------------------------------------------------------------


def _rangee(*blocs: dict[str, Any]) -> dict[str, Any]:
    return {"hauteur": max(b["hauteur"] for b in blocs), "blocs": list(blocs)}


def _rangees(
    support: Mapping[str, Any],
    diapositives: Sequence[Mapping[str, Any]],
    densite: Densite,
    sections: bool,
) -> list[dict[str, Any]]:
    rangees = [_rangee(_entete(support))]
    attente: Mapping[str, Any] | None = None

    def vider() -> None:
        nonlocal attente
        if attente is not None:  # seul sur sa rangée : il prend toute la largeur
            rangees.append(_rangee(_constat(attente, densite, demi=False)))
            attente = None

    for diapo in diapositives:
        gabarit = diapo.get("gabarit")
        if gabarit in ("couverture", "sommaire"):
            continue
        if gabarit in ("synthese", "conclusion", "intercalaire"):
            vider()
            if gabarit == "synthese":
                rangees.append(_rangee(_synthese(diapo)))
            elif gabarit == "conclusion":
                rangees.append(_rangee(_suites(diapo)))
            elif sections:
                titre = _bloc("section", str(diapo.get("chemin")), LARGEUR_UTILE, 40)
                rangees.append(_rangee(titre))
            continue
        if not densite.deux_colonnes or _pleine_largeur(diapo):
            vider()
            rangees.append(_rangee(_constat(diapo, densite, demi=False)))
        elif attente is None:
            attente = diapo
        else:
            paire = [_constat(d, densite, demi=True) for d in (attente, diapo)]
            # Mêmes hauteurs de titres : les deux graphiques commencent à la même ligne.
            titres = max(bloc["titres"] for bloc in paire)
            for bloc in paire:
                bloc["hauteur"] += titres - bloc["titres"]
                bloc["titres"] = titres
            rangees.append(_rangee(*paire))
            attente = None
    vider()
    return rangees


def _hauteur(rangees: Sequence[Mapping[str, Any]]) -> int:
    return _empiler(*(r["hauteur"] for r in rangees), ecart=ECART_RANGEES)


def _remplir(rangees: Sequence[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Les rangées dans l'ordre, page après page. Un titre de section reste avec la suivante."""
    pages: list[list[dict[str, Any]]] = [[]]
    for rang, rangee in enumerate(rangees):
        groupe = [rangee]
        if rangee["blocs"][0]["type"] == "section" and rang + 1 < len(rangees):
            groupe.append(rangees[rang + 1])
        if pages[-1] and _hauteur([*pages[-1], *groupe]) > HAUTEUR_UTILE:
            pages.append([])
        pages[-1].append(rangee)
    return pages


def _agrandir(page: list[dict[str, Any]]) -> None:
    """Donne le blanc du bas aux graphiques de la page, à parts égales."""
    rangees = [r for r in page if all(b.get("graphique") and b.get("etirable") for b in r["blocs"])]
    if not rangees:
        return
    plus = min(AGRANDISSEMENT, (HAUTEUR_UTILE - _hauteur(page)) // len(rangees))
    for rangee in rangees if plus > 0 else ():
        for bloc in rangee["blocs"]:
            bloc["graphique"]["hauteur"] += plus
            bloc["hauteur"] += plus
        rangee["hauteur"] += plus


def _est_constat(diapo: Mapping[str, Any]) -> bool:
    structure = ("couverture", "sommaire", "intercalaire", "synthese", "conclusion")
    return diapo.get("gabarit") not in structure


def _ordre_de_sortie(diapositives: Sequence[Mapping[str, Any]]) -> list[int]:
    """Rangs des constats, le premier à sortir d'abord : les annexes, puis les constats ordinaires,
    puis les points clés, chaque fois en commençant par le dernier."""

    def priorite(rang: int) -> tuple[int, int]:
        diapo = diapositives[rang]
        famille = 0 if diapo.get("annexe") is True else 2 if diapo.get("cle") is True else 1
        return famille, -rang

    return sorted((i for i, d in enumerate(diapositives) if _est_constat(d)), key=priorite)


def _marquer_etirables(
    pages: Sequence[Sequence[dict[str, Any]]], diapositives: Sequence[Mapping[str, Any]]
) -> None:
    fixes = {"tableau", "rangee_kpi", "chiffre_cle"}
    par_cle = {(str(d.get("chemin")), d.get("repetition")): d for d in diapositives}
    for page in pages:
        for rangee in page:
            for bloc in rangee["blocs"]:
                diapo = par_cle.get((bloc["chemin"], bloc.get("repetition")), {})
                bloc["etirable"] = not any(
                    g.get("composition") in fixes for g in _graphiques(diapo)
                )


def _titre(diapo: Mapping[str, Any]) -> str:
    """Le titre d'un constat, suivi de sa modalité s'il est répété (« une page par ville »)."""
    titre, modalite = str(diapo.get("titre") or ""), diapo.get("modalite")
    return f"{titre} ({modalite})" if modalite else titre


def paginer(support: Mapping[str, Any], pages: int | None = None) -> dict[str, Any]:
    """Les pages du compte rendu de `support` (lu, donc masqué) et ses constats hors page.

    `pages` : nombre à ne pas dépasser, de 1 à `MAX_PAGES` (ramené dans ces bornes) ; `None` :
    autant qu'il en faut."""
    diapositives = [d for d in _liste(support, "diapositives") if isinstance(d, Mapping)]
    hors_page: list[dict[str, str]] = []
    if pages is None:
        intercalaires = sum(d.get("gabarit") == "intercalaire" for d in diapositives)
        placees = _remplir(_rangees(support, diapositives, AEREE, sections=intercalaires > 1))
    else:
        limite = min(MAX_PAGES, max(1, pages))

        def essayer(rangs: Sequence[int]) -> list[list[dict[str, Any]]] | None:
            contenu = [diapositives[i] for i in sorted(rangs)]
            essais = (_remplir(_rangees(support, contenu, d, sections=False)) for d in DENSITES)
            return next((p for p in essais if len(p) <= limite), None)

        ordre = _ordre_de_sortie(diapositives)

        def sans(nombre: int) -> list[int]:
            retires = set(ordre[:nombre])
            return [i for i in range(len(diapositives)) if i not in retires]

        # Le plus petit nombre de constats à sortir, par dichotomie : un support peut en avoir des
        # centaines, et cette lecture est refaite à chaque ouverture.
        bas, haut = 0, len(ordre)
        while bas < haut:
            milieu = (bas + haut) // 2
            if essayer(sans(milieu)) is None:
                bas = milieu + 1
            else:
                haut = milieu
        gardes, sortis = sans(bas), ordre[:bas]
        trouvee = essayer(gardes)
        # Un grand constat sorti en dernier a pu libérer la place d'un plus petit sorti avant lui ; le
        # plus important revient d'abord.
        for rang in reversed(list(sortis)) if trouvee else ():
            mieux = essayer([*gardes, rang])
            if mieux is not None:
                trouvee = mieux
                gardes = sorted([*gardes, rang])
                sortis.remove(rang)
        placees = trouvee or _remplir(
            _rangees(support, [diapositives[i] for i in gardes], DENSITES[-1], sections=False)
        )
        hors_page = [
            {"chemin": str(diapositives[i].get("chemin")), "titre": _titre(diapositives[i])}
            for i in sorted(sortis)
        ]
    _marquer_etirables(placees, diapositives)
    # La dernière page d'un compte rendu long garde son blanc : ses graphiques resteraient plus
    # hauts que ceux des autres pages.
    for page in placees if len(placees) == 1 else placees[:-1]:
        _agrandir(page)
    for page in placees:
        for rangee in page:
            for bloc in rangee["blocs"]:
                del bloc["etirable"]
    return {
        "pages": [{"rangees": page} for page in placees],
        "hors_page": hors_page,
    }


def lectures(support: Mapping[str, Any], pages: int | None) -> dict[str, Any]:
    """Ce que rend `lire_support` : la pagination demandée, sur une page, et sans limite."""
    toutes = paginer(support)
    une_page = toutes if len(toutes["pages"]) == 1 else paginer(support, 1)
    demandee = toutes if pages is None else une_page if pages == 1 else paginer(support, pages)
    return {"demandee": demandee, "une_page": une_page, "toutes": toutes}


def valide(mise_en_page: Any) -> dict[str, Any] | None:
    """`{forme, pages}` bien formé, ou `None` (absent, illisible ou d'une forme inconnue)."""
    if not isinstance(mise_en_page, Mapping) or mise_en_page.get("forme") not in FORMES:
        return None
    pages = mise_en_page.get("pages")
    connu = isinstance(pages, int) and not isinstance(pages, bool) and 1 <= pages <= MAX_PAGES
    forme = str(mise_en_page["forme"])
    return {"forme": forme, "pages": pages if connu and forme == "compte_rendu" else None}
