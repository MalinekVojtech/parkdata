"""Seznam parkovišť s filtrem podle okolí, řazením a stránkováním (A2).

Data bere z list_lots() od A1, tady se jen filtruje, řadí a dělí na stránky.
"""
import math
import sqlite3

from app.services.api_inputs import invalid_param
from app.services.geo import haversine_m
from app.services.occupancy import list_lots

DEFAULT_RADIUS_M = 1500
SORTS = ("distance", "free", "name")


def search_lots(conn: sqlite3.Connection, *, near: tuple[float, float] | None = None,
                radius: int | None = None, sort: str | None = None,
                page: int = 1, page_size: int = 20) -> dict:
    if near is None and radius is not None:
        raise invalid_param("radius", "radius jde použít jen společně s near.")
    if near is None and sort == "distance":
        raise invalid_param("sort", "Řazení podle vzdálenosti vyžaduje near.")

    lots = list_lots(conn)
    if near is not None:
        radius = radius or DEFAULT_RADIUS_M
        for lot in lots:
            lot["_dist"] = haversine_m(near[0], near[1], lot["lat"], lot["lon"])
        lots = [lot for lot in lots if lot["_dist"] <= radius]
    sort = sort or ("distance" if near is not None else "name")

    if sort == "distance":
        lots.sort(key=lambda lot: (lot["_dist"], lot["name"]))
    elif sort == "free":
        lots.sort(key=lambda lot: (-lot["freeSpots"], lot["name"]))
    else:
        lots.sort(key=lambda lot: lot["name"])

    for lot in lots:
        lot["distanceM"] = round(lot.pop("_dist")) if near is not None else None

    total = len(lots)
    start = (page - 1) * page_size
    return {
        "items": lots[start:start + page_size],
        "page": page,
        "pageSize": page_size,
        "total": total,
        "totalPages": math.ceil(total / page_size),
    }
