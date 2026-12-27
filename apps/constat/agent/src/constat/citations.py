"""Un nombre repris d'un document de la base de connaissances (spec 51, décision 0012).

Un chiffre d'un support reste interdit sans preuve. La seule preuve de plus : un passage d'un
document du projet, cité dans le texte par son repère `@id`. Le code vérifie que le nombre est
écrit dans un passage du document (même lecture des nombres que `chiffres`) ; sinon le nombre
reste `absent`. Aucun appel à un modèle : le texte du document est une donnée, jamais une consigne.

Le repère vaut pour sa phrase (entre `.`, `;`, `!`, `?` ou deux retours à la ligne), dans le
commentaire, le sous-titre d'une diapositive, la conclusion et le sous-titre du support seulement.
"""

import contextlib
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from constat import chiffres, connaissances
from constat.projets import ErreurProjet

# Le repère est la mention de la spec 17 : une seule lecture.
RE_REPERE = connaissances.RE_MENTION
# Fin d'une phrase : un point décimal (`4.2`) n'en est pas une.
RE_FIN_PHRASE = re.compile(r"[;!?]|\.(?!\d)|(?<!\d)\.|\n[ \t]*\n")
RE_CHEMIN_CITABLE = re.compile(
    r"sous_titre|conclusion\[\d+\]|sections\[\d+\]\.diapositives\[\d+\]\."
    r"(?:sous_titre|commentaire|points\[\d+\])"
)
RE_CONTROLE = re.compile(r"[\x00-\x1f\x7f<>]+")
LONGUEUR_TITRE = 60


def est_citable(chemin: str) -> bool:
    """Vrai pour un texte où un repère peut couvrir un nombre : jamais un titre ni la mesure."""
    return RE_CHEMIN_CITABLE.fullmatch(chemin) is not None


def _id(brut: str) -> str:
    return brut.lower().rstrip("-")


def masquer(texte: str, documents: "Documents") -> str:
    """`texte` où chaque repère qui désigne un document citable (`documents.designe`) devient
    des blancs de même longueur : les chiffres d'un identifiant (`@plan-2026`, `@note-500`) ne
    sont pas des nombres, les positions restent. Un `@` sans document (`@15 %`, `@4,2 M€`) reste
    tel quel : ses chiffres vont au contrôle des nombres."""

    def blanc(trouve: re.Match[str]) -> str:
        return " " * len(trouve.group(0)) if documents.designe(_id(trouve[1])) else trouve.group(0)

    return RE_REPERE.sub(blanc, texte)


def _reperes_de_la_phrase(texte: str, position: int) -> list[str]:
    """Les ids des repères de la phrase qui porte `position`, dans l'ordre, sans doublon."""
    debut, fin = 0, len(texte)
    for separateur in RE_FIN_PHRASE.finditer(texte):
        if separateur.end() <= position:
            debut = separateur.end()
        elif separateur.start() >= position:
            fin = separateur.start()
            break
    ids = (_id(t[1]) for t in RE_REPERE.finditer(texte, debut, fin))
    return list(dict.fromkeys(ids))


def titre_court(titre: str) -> str:
    """Le titre d'un document tel qu'il entre dans le diaporama : une ligne, sans chevrons ni
    caractères de contrôle, sans nombre que rien ne prouve (années et dates gardées : le texte
    réécrit n'est plus contrôlé), 60 caractères au plus."""
    propre = chiffres.sans_nombres_a_prouver(" ".join(RE_CONTROLE.sub(" ", titre).split()))
    return propre[:LONGUEUR_TITRE].strip()


def reecrire(texte: str, titres: Mapping[str, str]) -> str:
    """`texte` où chaque repère d'un document connu devient son titre entre parenthèses
    (`(@plan-2026)` donne `(Plan 2026)`, pas deux paires). Un repère inconnu reste tel quel."""

    def remplacer(trouve: re.Match[str]) -> str:
        titre = titres.get(_id(trouve[1]))
        if titre is None:
            return trouve.group(0)
        entoure = (
            trouve.start() > 0
            and texte[trouve.start() - 1] == "("
            and texte[trouve.end() : trouve.end() + 1] == ")"
        )
        return titre if entoure else f"({titre})"

    return RE_REPERE.sub(remplacer, texte)


class _Document(NamedTuple):
    id: str
    titre: str
    perime: bool
    depose_le: str
    passages: list[tuple[int, set[tuple[str, str, str]]]]


class Documents:
    """Les documents d'un projet qu'un texte peut citer.

    `charges` : les ids chargés pour le tour (spec 17) ; `None` hors de tout tour (rejeu,
    édition, relecture d'une fiche) : la condition « chargé » est levée, le document doit
    seulement exister. Tout est lu à la demande et gardé le temps d'un contrôle."""

    def __init__(self, racine: Path, projet: str, charges: Sequence[str] | None = None) -> None:
        self.racine = racine
        self.projet = projet
        self.charges = None if charges is None else {c for c in charges if isinstance(c, str)}
        self._lus: dict[str, _Document | None] = {}

    @classmethod
    def du_dossier(cls, dossier: Path, charges: Sequence[str] | None = None) -> "Documents":
        """Pour le dossier d'un projet (`<racine>/projets/<id>`)."""
        return cls(dossier.parent.parent, dossier.name, charges)

    def _lire(self, id_doc: str) -> _Document | None:
        if id_doc not in self._lus:
            lu: _Document | None = None
            with contextlib.suppress(ErreurProjet, OSError, UnicodeDecodeError, ValueError):
                fiche = connaissances.lire_document(self.racine, self.projet, id_doc)
                passages = connaissances.passages(self.racine, self.projet, id_doc)
                lu = _Document(
                    id_doc,
                    str(fiche["titre"]),
                    bool(fiche["perime"]),
                    connaissances.date_depot(self.racine, self.projet, id_doc),
                    [(int(p["n"]), chiffres.ecritures(str(p["texte"]))) for p in passages],
                )
            self._lus[id_doc] = lu
        return self._lus[id_doc]

    def designe(self, id_doc: str) -> bool:
        """Vrai si `@id_doc` désigne un document citable : il existe et, dans un tour, il est
        chargé. Seul un tel repère est masqué avant la lecture des nombres."""
        return self._lire(id_doc) is not None and (self.charges is None or id_doc in self.charges)

    def verifier(self, id_doc: str, nombre: str) -> tuple[int | None, str | None]:
        """`(passage, None)` si le nombre (tel qu'écrit dans le support) est écrit dans un passage
        du document, le premier. Sinon `(None, motif)` : le document est inconnu, n'est pas
        chargé, ou ne porte pas le nombre. Ne lève jamais."""
        document = self._lire(id_doc)
        if document is None:
            return None, f"le document {id_doc} est inconnu dans ce projet"
        if self.charges is not None and id_doc not in self.charges:
            return None, f"le document {id_doc} n'est pas chargé pour ce tour"
        ecrit = chiffres.RE_NOMBRE.fullmatch(nombre)
        if ecrit is not None:
            cle = chiffres.ecriture(ecrit)
            for numero, cles in document.passages:
                if cle in cles:
                    return numero, None
        return None, f"le nombre {nombre} ne figure pas dans le document {id_doc}"

    def tient(self, id_doc: str, nombre: str, passage: int) -> bool:
        """Vrai si le document existe encore et porte le nombre dans ce passage (relu à la lecture
        d'une fiche : un document supprimé, modifié ou redécoupé ne prouve plus rien)."""
        document = self._lire(id_doc)
        ecrit = chiffres.RE_NOMBRE.fullmatch(nombre)
        if document is None or ecrit is None:
            return False
        cle = chiffres.ecriture(ecrit)
        return any(n == passage and cle in cles for n, cles in document.passages)

    def provenance(self, ids: Iterable[str]) -> list[dict[str, Any]]:
        """`{id, titre, depose_le, perime}` des documents `ids` qui existent."""
        sortie: list[dict[str, Any]] = []
        for id_doc in dict.fromkeys(ids):
            document = self._lire(id_doc)
            if document is not None:
                sortie.append(
                    {
                        "id": id_doc,
                        "titre": document.titre,
                        "depose_le": document.depose_le,
                        "perime": document.perime,
                    }
                )
        return sortie

    def titres(self, textes: Iterable[str]) -> dict[str, str]:
        """Le titre court de chaque document connu que `textes` citent par un repère."""
        titres: dict[str, str] = {}
        for texte in textes:
            for trouve in RE_REPERE.finditer(texte):
                id_doc = _id(trouve[1])
                document = self._lire(id_doc)
                if document is not None and id_doc not in titres:
                    titres[id_doc] = titre_court(document.titre) or "document"
        return titres


def preuves(
    texte: str,
    perimetre: Mapping[str, Sequence[Mapping[str, Any]]],
    documents: Documents,
    cachee: chiffres.Cachee | None = None,
    citable: bool = False,
    contexte: chiffres.Contexte = chiffres.SANS_CONTEXTE,
) -> list[dict[str, Any]]:
    """`chiffres.preuves` de `texte`, avec la citation en plus pour un texte `citable`.

    Les repères des documents citables sont masqués avant la lecture des nombres ; un `@` sans
    document garde ses chiffres, lus comme des nombres. Un nombre `absent` des analyses dont
    la phrase porte un repère valide (document connu, chargé, nombre écrit dans un passage) prend
    l'état `cite`, avec `document` et `passage`. Sinon il reste `absent` ; si un repère le
    couvrait, `refus` dit la condition qui manque. Un nombre retrouvé ou exempté ne change pas."""
    if not citable or RE_REPERE.search(texte) is None:
        return chiffres.preuves(texte, perimetre, cachee, contexte=contexte)
    entrees = chiffres.preuves(
        masquer(texte, documents), perimetre, cachee, positions=True, contexte=contexte
    )
    for entree in entrees:
        debut = entree.pop("debut")
        entree.pop("fin")
        if entree["etat"] != "absent":
            continue
        for id_doc in _reperes_de_la_phrase(texte, debut):
            passage, motif = documents.verifier(id_doc, entree["nombre"])
            if motif is None:
                entree.update(etat="cite", document=id_doc, passage=passage)
                entree.pop("refus", None)
                break
            entree.setdefault("refus", f"Citation refusée : {motif}.")
    return entrees


def separer(chemin: str, entrees: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Retire de `entrees` (rendues par `preuves`) `document`, `passage` et `refus`, et rend les
    citations `{chemin, nombre, document, passage, tient}` de ce texte."""
    trouvees: list[dict[str, Any]] = []
    for entree in entrees:
        document = entree.pop("document", None)
        passage = entree.pop("passage", None)
        entree.pop("refus", None)
        if entree["etat"] == "cite":
            trouvees.append(
                {
                    "chemin": chemin,
                    "nombre": entree["nombre"],
                    "document": document,
                    "passage": passage,
                    "tient": True,
                }
            )
    return trouvees
