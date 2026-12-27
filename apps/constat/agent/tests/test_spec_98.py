"""Spec 98 : le masquage ne trie plus les valeurs sensibles à chaque texte ; il masque pareil."""

import dataclasses
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from constat import requetes

MASQUE = requetes.MASQUE
# Peu de lettres : les valeurs se chevauchent, se contiennent et se retrouvent dans les textes.
MORCEAU = st.text(alphabet="ab1.•", min_size=1, max_size=6)


def masquer_comme_avant(texte: str, valeurs: list[str]) -> str:
    """Le masquage d'avant la spec 98, recopié : chaque valeur, des plus longues aux plus courtes."""
    for valeur in valeurs:
        texte = texte.replace(valeur, MASQUE)
    return texte


def nombre(texte: str) -> str | None:
    try:
        return format(Decimal(texte).normalize(), "f")
    except ArithmeticError:
        return None


@given(st.frozensets(MORCEAU, max_size=12), st.lists(MORCEAU, max_size=8))
def test_un_texte_est_masque_comme_avant(valeurs, morceaux):
    # Bug attrapé : le raccourci rend un texte tel quel alors qu'il porte une valeur sensible.
    texte = " ".join(morceaux) + "".join(morceaux)
    longues = sorted((v for v in valeurs if len(v) >= 3), key=len, reverse=True)
    regles = requetes.Masquage(valeurs, frozenset(), {})
    # À longueur égale, l'ordre suit celui de l'ensemble : le même des deux côtés.
    assert regles.texte(texte) == masquer_comme_avant(texte, longues)


@given(st.frozensets(MORCEAU, max_size=12), st.lists(MORCEAU, min_size=1, max_size=8))
def test_les_cellules_sont_masquees_comme_avant(valeurs, ligne):
    # Bug attrapé : `12.50` ne masque plus `12.5`, ou les nombres d'une autre lecture servent.
    nombres = {nombre(v) for v in valeurs} - {None}
    attendu = [MASQUE if c in valeurs or nombre(c) in nombres else c for c in ligne]
    regles = requetes.Masquage(valeurs, frozenset(), {})
    assert regles.masquer("a", [ligne]) == [attendu]


def test_des_regles_modifiees_ne_gardent_pas_les_valeurs_d_avant():
    # Bug attrapé : une copie des règles masque avec les valeurs de l'original.
    avant = requetes.Masquage(frozenset({"Alice"}), frozenset(), {})
    assert avant.texte("Alice et Bruno") == f"{MASQUE} et Bruno"
    apres = dataclasses.replace(avant, valeurs=frozenset({"Bruno"}))
    assert apres.texte("Alice et Bruno") == f"Alice et {MASQUE}"
