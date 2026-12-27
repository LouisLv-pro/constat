"""Génère les neuf sources de l'exemple riche « Orvane » dans un dossier temporaire.

Tout est déterministe : une graine fixe, une connexion DuckDB en mémoire à un seul fil, et un
`ORDER BY` sur la clé à chaque écriture. Les faits plantés (saisonnalité, ouvertures, hausse de
prix, campagnes, rupture fournisseur, écarts entre régions, retours plus forts sur une catégorie,
défauts de qualité) se retrouvent dans les tables.
"""

from pathlib import Path

import duckdb

GRAINE = 0.84
NB_MAGASINS = 60
NB_FOURNISSEURS = 80
NB_PRODUITS = 1_200
NB_CLIENTS = 80_000
NB_COMMANDES = 400_000
NB_LIGNES = 1_000_000
NB_RETOURS = 40_000
NB_CAMPAGNES = 150
FOURNISSEUR_RUPTURE = 6  # fournisseur principal des thés, en rupture de juin à septembre 2024

VILLES = [
    ("Paris", "Île-de-France"),
    ("Versailles", "Île-de-France"),
    ("Lyon", "Auvergne-Rhône-Alpes"),
    ("Grenoble", "Auvergne-Rhône-Alpes"),
    ("Clermont-Ferrand", "Auvergne-Rhône-Alpes"),
    ("Toulouse", "Occitanie"),
    ("Montpellier", "Occitanie"),
    ("Bordeaux", "Nouvelle-Aquitaine"),
    ("Limoges", "Nouvelle-Aquitaine"),
    ("Strasbourg", "Grand Est"),
    ("Nancy", "Grand Est"),
    ("Lille", "Hauts-de-France"),
    ("Amiens", "Hauts-de-France"),
    ("Marseille", "Provence-Alpes-Côte d'Azur"),
    ("Nice", "Provence-Alpes-Côte d'Azur"),
    ("Rennes", "Bretagne"),
    ("Brest", "Bretagne"),
    ("Nantes", "Pays de la Loire"),
    ("Angers", "Pays de la Loire"),
    ("Dijon", "Bourgogne-Franche-Comté"),
    ("Besançon", "Bourgogne-Franche-Comté"),
    ("Rouen", "Normandie"),
    ("Caen", "Normandie"),
    ("Tours", "Centre-Val de Loire"),
]

PAYS = [
    "France",
    "France",
    "Chine",
    "Sri Lanka",
    "Inde",
    "Maroc",
    "Japon",
    "Allemagne",
    "Italie",
    "Espagne",
]
CATEGORIES = ["Thés", "Infusions", "Accessoires", "Épicerie fine", "Coffrets"]
REGIONS = [
    "Île-de-France",
    "Auvergne-Rhône-Alpes",
    "Occitanie",
    "Nouvelle-Aquitaine",
    "Grand Est",
    "Hauts-de-France",
    "Provence-Alpes-Côte d'Azur",
    "Bretagne",
]
SEGMENTS = ["Particulier", "Fidèle", "Professionnel"]
CANAUX_ACQUISITION = ["Site web", "Magasin", "Recommandation", "Publicité"]
TRANCHES_AGE = ["18-24", "25-34", "35-44", "45-54", "55-64", "65 et plus"]
MOTIFS_RETOUR = [
    "Goût décevant",
    "Produit abîmé",
    "Ne correspond pas à la description",
    "Changement d'avis",
    "Erreur de commande",
]


def _litteral(texte: str) -> str:
    return "'" + texte.replace("'", "''") + "'"


def _valeurs(lignes: list[tuple[object, ...]]) -> str:
    return ",\n".join("(" + ", ".join(_lit(v) for v in ligne) + ")" for ligne in lignes)


def _lit(valeur: object) -> str:
    if isinstance(valeur, int):
        return str(valeur)
    return _litteral(str(valeur))


def _copier_csv(con: duckdb.DuckDBPyConnection, table: str, chemin: Path, cle: str) -> None:
    con.execute(
        f"COPY (SELECT * FROM {table} ORDER BY {cle}) TO {_litteral(str(chemin))} "
        "(FORMAT csv, HEADER true)"
    )


def _copier_parquet(con: duckdb.DuckDBPyConnection, table: str, chemin: Path, cle: str) -> None:
    con.execute(
        f"COPY (SELECT * FROM {table} ORDER BY {cle}) TO {_litteral(str(chemin))} "
        "(FORMAT parquet, COMPRESSION zstd)"
    )


def _creer_magasins(con: duckdb.DuckDBPyConnection) -> None:
    villes = _valeurs([(i, ville, region) for i, (ville, region) in enumerate(VILLES, 1)])
    con.execute(
        f"""
        CREATE TABLE magasins AS
        WITH villes(idx, ville, region) AS (VALUES {villes})
        SELECT
            CAST(t.id AS INTEGER) AS magasin_id,
            v.ville || ' ' || CASE WHEN t.id > 24 THEN 'Centre' ELSE 'Rive' END AS nom,
            v.ville AS ville,
            v.region AS region,
            CASE
                WHEN t.id % 5 = 0 THEN 'Flagship'
                WHEN t.id % 2 = 0 THEN 'Standard'
                ELSE 'Boutique'
            END AS format,
            CAST(90 + floor(random() * 210) AS INTEGER) AS surface_m2,
            CAST(
                CASE
                    WHEN t.id <= 50
                    THEN DATE '2010-01-01' + CAST(floor(random() * 4200) AS INTEGER)
                    ELSE DATE '2023-02-15' + CAST((t.id - 51) * 110 AS INTEGER)
                END AS DATE
            ) AS date_ouverture
        FROM range(1, {NB_MAGASINS + 1}) t(id)
        JOIN villes v ON v.idx = ((t.id - 1) % {len(VILLES)}) + 1
        ORDER BY t.id
        """
    )


def _creer_fournisseurs(con: duckdb.DuckDBPyConnection) -> None:
    pays = _valeurs([(i, p) for i, p in enumerate(PAYS, 1)])
    categories = _valeurs([(i, c) for i, c in enumerate(CATEGORIES, 1)])
    con.execute(
        f"""
        CREATE TABLE fournisseurs AS
        WITH pays(idx, nom) AS (VALUES {pays}),
             categories(idx, nom) AS (VALUES {categories})
        SELECT
            CAST(t.id AS INTEGER) AS fournisseur_id,
            'Fournisseur ' || lpad(CAST(t.id AS VARCHAR), 2, '0') AS nom,
            p.nom AS pays,
            c.nom AS categorie_principale,
            CAST(3 + floor(random() * 28) AS INTEGER) AS delai_moyen_jours
        FROM range(1, {NB_FOURNISSEURS + 1}) t(id)
        JOIN pays p ON p.idx = ((t.id - 1) % {len(PAYS)}) + 1
        JOIN categories c ON c.idx = ((t.id - 1) % {len(CATEGORIES)}) + 1
        ORDER BY t.id
        """
    )


def _creer_produits(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        f"""
        CREATE TABLE produits AS
        WITH base AS (
            SELECT
                CAST(id AS INTEGER) AS id,
                CAST((id - 1) % {len(CATEGORIES)} AS INTEGER) AS cat_idx,
                random() AS r_prix,
                random() AS r_cout,
                random() AS r_sup,
                CAST(floor(random() * 16) AS INTEGER) AS r_m
            FROM range(1, {NB_PRODUITS + 1}) t(id)
        ),
        calc AS (
            SELECT
                *,
                (
                    CASE cat_idx
                        WHEN 0 THEN 9 + r_prix * 24
                        WHEN 1 THEN 5 + r_prix * 12
                        WHEN 2 THEN 6 + r_prix * 28
                        WHEN 3 THEN 4 + r_prix * 22
                        ELSE 24 + r_prix * 46
                    END
                ) * (
                    CASE id % 4
                        WHEN 0 THEN 0.9
                        WHEN 1 THEN 1.1
                        WHEN 2 THEN 1.35
                        ELSE 1.7
                    END
                ) AS prix_brut
            FROM base
        )
        SELECT
            id AS produit_id,
            'Produit ' || lpad(CAST(id AS VARCHAR), 4, '0') AS nom,
            CASE cat_idx
                WHEN 0 THEN 'Thés'
                WHEN 1 THEN 'Infusions'
                WHEN 2 THEN 'Accessoires'
                WHEN 3 THEN 'Épicerie fine'
                ELSE 'Coffrets'
            END AS categorie,
            'Sous-catégorie ' || CAST((id % 4) + 1 AS VARCHAR) AS sous_categorie,
            CASE id % 4
                WHEN 0 THEN 'Essentiel'
                WHEN 1 THEN 'Signature'
                WHEN 2 THEN 'Prestige'
                ELSE 'Collection'
            END AS gamme,
            CAST(round(prix_brut, 2) AS DECIMAL(9,2)) AS prix_catalogue,
            CAST(round(prix_brut * (0.35 + r_cout * 0.25), 2) AS DECIMAL(9,2)) AS cout_unitaire,
            CAST(
                CASE
                    WHEN cat_idx = 0 AND r_sup < 0.5 THEN {FOURNISSEUR_RUPTURE}
                    ELSE cat_idx + 1 + 5 * (
                        CASE WHEN cat_idx = 0 AND r_m = 1 THEN 2 ELSE r_m END
                    )
                END AS INTEGER
            ) AS fournisseur_id
        FROM calc
        ORDER BY produit_id
        """
    )


def _creer_campagnes(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        f"""
        CREATE TABLE campagnes AS
        SELECT
            CAST(id AS INTEGER) AS campagne_id,
            'PROMO' || lpad(CAST(id AS VARCHAR), 3, '0') AS code_promo,
            'Campagne ' || CAST(id AS VARCHAR) ||
                CASE WHEN id % 2 = 0 THEN ' web' ELSE ' magasin' END AS nom,
            CASE WHEN id % 2 = 0 THEN 'web' ELSE 'magasin' END AS canal,
            CAST(
                DATE '2023-01-09' + CAST(((id - 1) // 2) * 14 AS INTEGER) AS DATE
            ) AS date_debut,
            CAST(
                DATE '2023-01-09' +
                CAST(((id - 1) // 2) * 14 + 5 + (id % 5) AS INTEGER) AS DATE
            ) AS date_fin,
            CAST(round(3000 + random() * 22000, 2) AS DECIMAL(10,2)) AS budget
        FROM range(1, {NB_CAMPAGNES + 1}) t(id)
        ORDER BY campagne_id
        """
    )
    con.execute(
        """
        CREATE TABLE campagnes_jours AS
        SELECT CAST(j.d AS DATE) AS date, c.canal, c.code_promo
        FROM campagnes c
        JOIN (
            SELECT CAST(x AS DATE) AS d
            FROM range(DATE '2023-01-01', DATE '2026-01-01', INTERVAL 1 DAY) t(x)
        ) j ON j.d BETWEEN c.date_debut AND c.date_fin
        """
    )


def _creer_clients(con: duckdb.DuckDBPyConnection) -> None:
    regions = _valeurs([(i, r) for i, r in enumerate(REGIONS, 1)])
    segments = _valeurs([(i, s) for i, s in enumerate(SEGMENTS, 1)])
    canaux = _valeurs([(i, c) for i, c in enumerate(CANAUX_ACQUISITION, 1)])
    tranches = _valeurs([(i, t) for i, t in enumerate(TRANCHES_AGE, 1)])
    con.execute(
        f"""
        CREATE TABLE clients AS
        WITH regions(idx, nom) AS (VALUES {regions}),
             segments(idx, nom) AS (VALUES {segments}),
             canaux(idx, nom) AS (VALUES {canaux}),
             tranches(idx, nom) AS (VALUES {tranches})
        SELECT
            CAST(t.id AS INTEGER) AS client_id,
            seg.nom AS segment,
            reg.nom AS region,
            CAST(
                DATE '2018-01-01' + CAST(floor(random() * 2900) AS INTEGER) AS DATE
            ) AS date_inscription,
            can.nom AS canal_acquisition,
            tr.nom AS tranche_age,
            'client' || CAST(t.id AS VARCHAR) || '@exemple.test' AS email
        FROM range(1, {NB_CLIENTS + 1}) t(id)
        JOIN regions reg ON reg.idx = ((t.id - 1) % {len(REGIONS)}) + 1
        JOIN segments seg ON seg.idx = ((t.id - 1) % {len(SEGMENTS)}) + 1
        JOIN canaux can ON can.idx = ((t.id - 1) % {len(CANAUX_ACQUISITION)}) + 1
        JOIN tranches tr ON tr.idx = ((t.id - 1) % {len(TRANCHES_AGE)}) + 1
        ORDER BY t.id
        """
    )


def _creer_commandes(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        CREATE TABLE calendrier AS
        WITH jours AS (
            SELECT CAST(d AS DATE) AS d
            FROM range(DATE '2023-01-01', DATE '2026-01-01', INTERVAL 1 DAY) t(d)
        )
        SELECT
            j.d,
            (CASE
                WHEN month(j.d) = 11 THEN 1.7
                WHEN month(j.d) = 12 THEN 1.9
                ELSE 1.0
            END)
            * (CASE
                WHEN month(j.d) = 12 AND day(j.d) BETWEEN 15 AND 24 THEN 1.4
                ELSE 1.0
            END)
            * (CASE
                WHEN month(j.d) = 5 AND day(j.d) BETWEEN 20 AND 31 THEN 1.5
                ELSE 1.0
            END)
            * (CASE WHEN month(j.d) = 8 THEN 0.85 ELSE 1.0 END)
            * (CASE
                WHEN EXISTS (
                    SELECT 1 FROM campagnes_jours cj WHERE cj.date = j.d
                ) THEN 1.3
                ELSE 1.0
            END) AS poids
        FROM jours j
        """
    )
    con.execute(
        """
        CREATE TABLE creneaux_jours AS
        SELECT CAST(row_number() OVER (ORDER BY d, k) - 1 AS BIGINT) AS slot, d
        FROM (
            SELECT d, unnest(range(1, CAST(round(poids * 100) AS INTEGER) + 1)) AS k
            FROM calendrier
        ) s
        """
    )
    con.execute(
        """
        CREATE TABLE creneaux_magasins AS
        SELECT
            CAST(row_number() OVER (ORDER BY magasin_id, k) - 1 AS BIGINT) AS slot,
            magasin_id,
            date_ouverture
        FROM (
            SELECT
                m.magasin_id AS magasin_id,
                m.date_ouverture,
                unnest(range(1, CAST(round(m.poids * 50) AS INTEGER) + 1)) AS k
            FROM (
                SELECT
                    magasin_id,
                    date_ouverture,
                    (CASE region
                        WHEN 'Île-de-France' THEN 1.7
                        WHEN 'Auvergne-Rhône-Alpes' THEN 1.25
                        WHEN 'Occitanie' THEN 1.1
                        WHEN 'Nouvelle-Aquitaine' THEN 1.0
                        WHEN 'Provence-Alpes-Côte d''Azur' THEN 1.05
                        WHEN 'Bretagne' THEN 0.95
                        WHEN 'Grand Est' THEN 0.9
                        WHEN 'Hauts-de-France' THEN 0.7
                        ELSE 0.9
                    END) * (0.6 + surface_m2 / 300.0) AS poids
                FROM magasins
            ) m
        ) s
        """
    )
    con.execute(
        f"""
        CREATE TABLE commandes_pre AS
        WITH aleas AS (
            SELECT
                CAST(id AS INTEGER) AS id,
                random() AS r_date,
                random() AS r_canal,
                random() AS r_client,
                random() AS r_mag,
                random() AS r_promo,
                random() AS r_statut
            FROM range(1, {NB_COMMANDES + 1}) t(id)
        ),
        bornes AS (
            SELECT
                (SELECT count(*) FROM creneaux_jours) AS nj,
                (SELECT count(*) FROM creneaux_magasins) AS nm
        )
        SELECT
            a.id AS commande_id,
            cj.d AS date,
            CASE
                WHEN a.r_canal < 0.55 AND cj.d >= cm.date_ouverture THEN 'magasin'
                ELSE 'web'
            END AS canal,
            CAST(floor(a.r_client * {NB_CLIENTS}) + 1 AS INTEGER) AS client_id,
            CASE
                WHEN a.r_canal < 0.55 AND cj.d >= cm.date_ouverture
                THEN CAST(cm.magasin_id AS INTEGER)
                ELSE NULL
            END AS magasin_id,
            a.r_promo,
            a.r_statut
        FROM aleas a
        CROSS JOIN bornes b
        JOIN creneaux_jours cj ON cj.slot = CAST(floor(a.r_date * b.nj) AS BIGINT)
        JOIN creneaux_magasins cm ON cm.slot = CAST(floor(a.r_mag * b.nm) AS BIGINT)
        """
    )
    con.execute(
        """
        CREATE TABLE commandes AS
        SELECT
            p.commande_id AS commande_id,
            CAST(p.date AS DATE) AS date,
            p.client_id,
            p.magasin_id,
            p.canal,
            CASE
                WHEN p.r_statut < 0.04 THEN 'annulee'
                WHEN p.r_statut < 0.07 THEN 'expediee'
                ELSE 'livree'
            END AS statut,
            CASE WHEN p.r_promo < 0.45 THEN cj.code_promo ELSE NULL END AS code_promo,
            CAST(0 AS DECIMAL(12,2)) AS montant_ht
        FROM commandes_pre p
        LEFT JOIN campagnes_jours cj ON cj.date = p.date AND cj.canal = p.canal
        ORDER BY p.commande_id
        """
    )
    # Défauts plantés : quelques commandes hors de la période (avant 2023 et après 2025).
    con.execute(
        """
        UPDATE commandes
        SET date = CAST(DATE '2022-12-20' + CAST(commande_id - 11 AS INTEGER) AS DATE),
            canal = 'web',
            magasin_id = NULL,
            code_promo = NULL
        WHERE commande_id BETWEEN 11 AND 16
        """
    )
    con.execute(
        """
        UPDATE commandes
        SET date = CAST(DATE '2026-01-02' + CAST(commande_id - 17 AS INTEGER) AS DATE),
            code_promo = NULL
        WHERE commande_id BETWEEN 17 AND 20
        """
    )
    con.execute("DROP TABLE commandes_pre")
    con.execute("DROP TABLE creneaux_jours")
    con.execute("DROP TABLE creneaux_magasins")
    con.execute("DROP TABLE calendrier")


def _creer_lignes(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        f"""
        CREATE TABLE lignes_base AS
        SELECT
            CAST(id AS INTEGER) AS id,
            CAST(floor((id - 1) / 2.5) + 1 AS INTEGER) AS commande_id,
            random() AS r_prod,
            random() AS r_qte,
            random() AS r_remise
        FROM range(1, {NB_LIGNES + 1}) t(id)
        """
    )
    con.execute(
        """
        CREATE TABLE lignes_choisies AS
        WITH tirage AS (
            SELECT
                b.*,
                c.date,
                c.code_promo,
                CAST(floor(b.r_prod * 1200) + 1 AS INTEGER) AS prod_brut
            FROM lignes_base b
            JOIN commandes c ON c.commande_id = b.commande_id
        ),
        corrige AS (
            SELECT
                t.*,
                CASE
                    WHEN t.date BETWEEN DATE '2024-06-01' AND DATE '2024-09-30'
                        AND p0.fournisseur_id = 6
                    THEN CASE WHEN t.prod_brut = 1200 THEN 1 ELSE t.prod_brut + 1 END
                    ELSE t.prod_brut
                END AS produit_id
            FROM tirage t
            JOIN produits p0 ON p0.produit_id = t.prod_brut
        )
        SELECT
            c.id,
            c.commande_id,
            c.produit_id,
            c.date,
            c.code_promo,
            p.gamme,
            p.prix_catalogue,
            p.cout_unitaire,
            c.r_qte,
            c.r_remise,
            p.categorie
        FROM corrige c
        JOIN produits p ON p.produit_id = c.produit_id
        ORDER BY c.id
        """
    )
    con.execute(
        """
        CREATE TABLE lignes_commande AS
        WITH calc AS (
            SELECT
                *,
                least(
                    0.50,
                    CASE
                        WHEN r_remise < 0.15 THEN 0.05
                        WHEN r_remise < 0.22 THEN 0.10
                        ELSE 0.0
                    END + CASE WHEN code_promo IS NOT NULL THEN 0.15 ELSE 0.0 END
                ) AS remise_calc,
                CASE
                    WHEN gamme = 'Signature' AND date >= DATE '2024-09-01' THEN 1.08
                    ELSE 1.0
                END AS hausse
            FROM lignes_choisies
        )
        SELECT
            CAST(id AS INTEGER) AS ligne_commande_id,
            CAST(commande_id AS INTEGER) AS commande_id,
            CAST(produit_id AS INTEGER) AS produit_id,
            CAST(
                1 + floor(r_qte * (CASE WHEN code_promo IS NOT NULL THEN 5 ELSE 4 END))
                AS INTEGER
            ) AS quantite,
            CAST(
                round(CAST(prix_catalogue AS DOUBLE) * hausse * (1 - remise_calc), 2)
                AS DECIMAL(9,2)
            ) AS prix_unitaire,
            CAST(cout_unitaire AS DECIMAL(9,2)) AS cout_unitaire,
            CAST(round(remise_calc, 2) AS DECIMAL(4,2)) AS remise,
            CAST(0 AS INTEGER) AS retourne
        FROM calc
        ORDER BY ligne_commande_id
        """
    )
    con.execute("DROP TABLE lignes_choisies")
    con.execute("DROP TABLE lignes_base")
    # Défauts plantés : quelques quantités négatives.
    con.execute(
        """
        UPDATE lignes_commande
        SET quantite = -1
        WHERE ligne_commande_id IN (500, 15000, 250000, 450000, 650000, 850000, 999000)
        """
    )
    # Retours : tirage pondéré par la catégorie (« Accessoires » retourne le plus).
    con.execute(
        """
        CREATE TABLE candidats_retour AS
        SELECT
            l.ligne_commande_id AS ligne_id,
            -ln(greatest(random(), 1e-12)) / (CASE p.categorie
                WHEN 'Accessoires' THEN 0.11
                WHEN 'Coffrets' THEN 0.06
                WHEN 'Épicerie fine' THEN 0.035
                WHEN 'Infusions' THEN 0.025
                ELSE 0.015
            END) AS score
        FROM lignes_commande l
        JOIN produits p ON p.produit_id = l.produit_id
        WHERE l.quantite > 0
        """
    )
    con.execute(
        f"""
        CREATE TABLE retours_lignes AS
        SELECT ligne_id
        FROM candidats_retour
        ORDER BY score, ligne_id
        LIMIT {NB_RETOURS}
        """
    )
    con.execute(
        """
        UPDATE lignes_commande
        SET retourne = 1
        WHERE ligne_commande_id IN (SELECT ligne_id FROM retours_lignes)
        """
    )
    con.execute("DROP TABLE candidats_retour")
    motifs = _valeurs([(i, m) for i, m in enumerate(MOTIFS_RETOUR, 1)])
    con.execute(
        f"""
        CREATE TABLE retours AS
        WITH base AS (
            SELECT
                row_number() OVER (ORDER BY rl.ligne_id) AS n,
                rl.ligne_id,
                c.date,
                random() AS r_jour,
                CAST(floor(random() * {len(MOTIFS_RETOUR)}) + 1 AS INTEGER) AS motif_idx
            FROM retours_lignes rl
            JOIN lignes_commande l ON l.ligne_commande_id = rl.ligne_id
            JOIN commandes c ON c.commande_id = l.commande_id
        ),
        motifs(idx, nom) AS (VALUES {motifs})
        SELECT
            CAST(b.n AS INTEGER) AS retour_id,
            CAST(b.ligne_id AS INTEGER) AS ligne_commande_id,
            CAST(b.date + CAST(1 + floor(b.r_jour * 30) AS INTEGER) AS DATE) AS date,
            m.nom AS motif
        FROM base b
        JOIN motifs m ON m.idx = b.motif_idx
        ORDER BY b.n
        """
    )
    con.execute("DROP TABLE retours_lignes")
    # Défauts plantés : quelques lignes en double, avec un id neuf.
    con.execute(
        """
        CREATE TABLE doublons AS
        SELECT *
        FROM lignes_commande
        WHERE retourne = 0 AND ligne_commande_id % 100000 = 12345
        ORDER BY ligne_commande_id
        LIMIT 10
        """
    )
    con.execute(
        """
        INSERT INTO lignes_commande
        SELECT
            CAST(1000000 + row_number() OVER (ORDER BY ligne_commande_id) AS INTEGER)
                AS ligne_commande_id,
            commande_id,
            produit_id,
            quantite,
            prix_unitaire,
            cout_unitaire,
            remise,
            retourne
        FROM doublons
        """
    )
    con.execute("DROP TABLE doublons")
    con.execute(
        """
        CREATE TABLE montants AS
        SELECT
            commande_id,
            CAST(round(sum(quantite * CAST(prix_unitaire AS DOUBLE)), 2) AS DECIMAL(12,2)) AS montant
        FROM lignes_commande
        GROUP BY commande_id
        """
    )
    con.execute(
        """
        UPDATE commandes
        SET montant_ht = m.montant
        FROM montants m
        WHERE commandes.commande_id = m.commande_id
        """
    )
    con.execute("DROP TABLE montants")


def _creer_objectifs(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        CREATE TABLE mois AS
        SELECT CAST(d AS DATE) AS mois
        FROM range(DATE '2023-01-01', DATE '2026-01-01', INTERVAL 1 MONTH) t(d)
        """
    )
    con.execute(
        """
        CREATE TABLE realises AS
        SELECT
            magasin_id,
            CAST(date_trunc('month', date) AS DATE) AS mois,
            sum(CAST(montant_ht AS DOUBLE)) AS realise
        FROM commandes
        WHERE magasin_id IS NOT NULL
        GROUP BY 1, 2
        """
    )
    con.execute(
        """
        CREATE TABLE objectifs AS
        WITH grille AS (
            SELECT
                m.magasin_id AS magasin_id,
                m.date_ouverture,
                m.surface_m2,
                m.region,
                mo.mois
            FROM magasins m
            CROSS JOIN mois mo
        ),
        base AS (
            SELECT
                row_number() OVER (ORDER BY g.magasin_id, g.mois) AS n,
                g.*,
                coalesce(r.realise, 0) AS realise,
                CASE
                    WHEN g.mois < CAST(date_trunc('month', g.date_ouverture) AS DATE) THEN 0.0
                    ELSE round(
                        g.surface_m2 * 45.0
                        * (CASE g.region
                            WHEN 'Île-de-France' THEN 1.6
                            WHEN 'Auvergne-Rhône-Alpes' THEN 1.2
                            WHEN 'Occitanie' THEN 1.05
                            WHEN 'Nouvelle-Aquitaine' THEN 1.0
                            WHEN 'Provence-Alpes-Côte d''Azur' THEN 1.0
                            WHEN 'Bretagne' THEN 0.9
                            WHEN 'Grand Est' THEN 0.9
                            WHEN 'Hauts-de-France' THEN 0.75
                            ELSE 0.9
                        END)
                        * (CASE
                            WHEN month(g.mois) = 11 THEN 1.25
                            WHEN month(g.mois) = 12 THEN 1.45
                            WHEN month(g.mois) = 8 THEN 0.85
                            ELSE 1.0
                        END)
                        * (1 + (random() - 0.5) * 0.12),
                        2
                    )
                END AS objectif_ca
            FROM grille g
            LEFT JOIN realises r ON r.magasin_id = g.magasin_id AND r.mois = g.mois
        )
        SELECT
            CAST(n AS INTEGER) AS objectif_id,
            CAST(magasin_id AS INTEGER) AS magasin_id,
            CAST(mois AS DATE) AS mois,
            CAST(objectif_ca AS DECIMAL(12,2)) AS objectif_ca,
            CAST(round(realise, 2) AS DECIMAL(12,2)) AS realise_ca
        FROM base
        ORDER BY objectif_id
        """
    )
    con.execute("DROP TABLE realises")
    con.execute("DROP TABLE mois")


def generer(dossier: Path) -> None:
    """Écrit les neuf fichiers de l'exemple riche dans `dossier`."""
    dossier.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    try:
        con.execute("SET threads = 1")
        con.execute(f"SELECT setseed({GRAINE})")
        _creer_magasins(con)
        _creer_fournisseurs(con)
        _creer_produits(con)
        _creer_campagnes(con)
        _creer_clients(con)
        _creer_commandes(con)
        _creer_lignes(con)
        _creer_objectifs(con)
        _copier_csv(con, "magasins", dossier / "magasins.csv", "magasin_id")
        _copier_csv(con, "fournisseurs", dossier / "fournisseurs.csv", "fournisseur_id")
        _copier_csv(con, "produits", dossier / "produits.csv", "produit_id")
        _copier_parquet(con, "clients", dossier / "clients.parquet", "client_id")
        _copier_parquet(con, "commandes", dossier / "commandes.parquet", "commande_id")
        _copier_parquet(
            con, "lignes_commande", dossier / "lignes_commande.parquet", "ligne_commande_id"
        )
        _copier_parquet(con, "retours", dossier / "retours.parquet", "retour_id")
        _copier_csv(con, "campagnes", dossier / "campagnes.csv", "campagne_id")
        _copier_csv(con, "objectifs", dossier / "objectifs.csv", "objectif_id")
    finally:
        con.close()
