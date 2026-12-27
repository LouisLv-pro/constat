"""Périodes nommées (spec 50, partie 1) : ce que les autres fichiers ne couvrent pas déjà. La
lecture des périodes et le calendrier sont couverts par les tests gelés."""

from datetime import date

from constat import periodes

JOUR = date(2026, 11, 15)


def test_une_meme_periode_citee_deux_fois_ne_compte_qu_une_fois():
    # Bug attrapé : la queue du tour répète une période écrite deux fois, sous la même forme ou
    # sous une autre ; la première écriture rencontrée est celle qui reste.
    demande = "Compare 2026-03, puis 2026-03 encore, et 2026-03-01..2026-03-31, avec 2026-04."

    trouvees = periodes.reconnues(demande, periodes.DEFAUT, JOUR)

    assert trouvees == [
        ("2026-03", date(2026, 3, 1), date(2026, 3, 31)),
        ("2026-04", date(2026, 4, 1), date(2026, 4, 30)),
    ]
