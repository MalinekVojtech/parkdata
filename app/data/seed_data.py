"""Testová parkoviště v Praze. NÁVRH – musí odsouhlasit všichni čtyři (stejná data i pro B)."""

LOTS = [
    # id (slug),        název,                       lat,      lon,     kapacita, adresa,                     typ provozu
    ("palladium",       "OC Palladium",              50.0893, 14.4290, 200, "náměstí Republiky 1078/1",  "mall"),
    ("quadrio",         "OC Quadrio",                50.0817, 14.4196, 150, "Spálená 2121/22",           "mall"),
    ("novy-smichov",    "OC Nový Smíchov",           50.0716, 14.4027, 300, "Plzeňská 8",                "mall"),
    ("hlavni-nadrazi",  "Hlavní nádraží",            50.0830, 14.4350, 120, "Wilsonova 300/8",           "office"),
    ("forum-karlin",    "Forum Karlín",              50.0920, 14.4520,  80, "Pernerova 51",              "office"),
    ("ip-pavlova",      "Parkoviště I. P. Pavlova",  50.0753, 14.4307,  60, "Legerova",                  "office"),
    ("dejvicka",        "Parkoviště Dejvická",       50.1003, 14.3924,  90, "Vítězné náměstí",           "office"),
]


def seed_lots(conn) -> None:
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO lots (id, name, lat, lon, capacity, address, occupied) "
            "VALUES (?, ?, ?, ?, ?, ?, 0)",
            [lot[:6] for lot in LOTS],
        )


def lot_kind(lot_id: str) -> str:
    """Typ provozu ('mall' / 'office') – jen pro simulátor."""
    for lot in LOTS:
        if lot[0] == lot_id:
            return lot[6]
    return "office"
