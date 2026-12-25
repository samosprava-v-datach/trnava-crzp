"""Numbers behind the charts: topics, comparison with the year before, chart geometry."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from trnava.topics import ALL, OTHER

# The city's invoices start during 2011, so 2012 is the first year to compare with.
FIRST_FULL_YEAR = 2012


def topic_totals(invoices: list[dict]) -> dict[str, dict]:
    found = defaultdict(lambda: {"total": Decimal(0), "n": 0})
    for r in invoices:
        found[r["topic"].id]["total"] += r["amount"] or 0
        found[r["topic"].id]["n"] += 1
    return dict(found)


def hundred(totals: list[Decimal]) -> list[int]:
    """Whole euros out of 100 for each total. They always add up to 100."""
    whole = sum(totals)
    if not whole:
        return [0] * len(totals)
    exact = [value * 100 / whole for value in totals]
    euros = [int(value) for value in exact]
    by_rest = sorted(range(len(totals)), key=lambda i: exact[i] - euros[i], reverse=True)
    for i in by_rest[:100 - sum(euros)]:
        euros[i] += 1
    return euros


def treemap(values: list[float], width: float, height: float) -> list[dict]:
    """Squarified rectangles in percent of the area. Values are positive, largest first."""
    scale = width * height / sum(values) if values else 0
    areas = [value * scale for value in values]
    found = []
    x = y = 0.0
    while areas:
        w, h = width - x, height - y
        side = min(w, h)

        def worst(row: list[float]) -> float:
            depth = sum(row) / side
            return max(max(depth * depth / a, a / (depth * depth)) for a in row)

        count = 1
        while count < len(areas) and worst(areas[:count + 1]) <= worst(areas[:count]):
            count += 1
        row, areas = areas[:count], areas[count:]
        depth = sum(row) / side
        offset = 0.0
        for area in row:
            length = area / depth
            left, top, wide, high = (x, y + offset, depth, length) if w >= h else (x + offset, y, length, depth)
            found.append({"x": left / width * 100, "y": top / height * 100, "w": wide / width * 100, "h": high / height * 100})
            offset += length
        if w >= h:
            x += depth
        else:
            y += depth
    return [{key: round(value, 2) for key, value in box.items()} for box in found]


def _until(invoices: list[dict], last: date) -> list[dict]:
    return [r for r in invoices if r["date"] and (r["date"].month, r["date"].day) <= (last.month, last.day)]


def overview(by_year: dict[int, list[dict]], year: int | None, newest: int | None) -> dict:
    """Invoices of one year, or of all years, by topic.

    The newest year is not over, so it is compared with the same part of the year before.
    """
    invoices = by_year.get(year, []) if year is not None else [r for rows in by_year.values() for r in rows]
    last = max((r["date"] for r in invoices if r["date"]), default=None)
    before = by_year.get(year - 1, []) if year is not None and year > FIRST_FULL_YEAR else []
    if year is not None and year == newest and last:
        before = _until(before, last)
    now, then = topic_totals(invoices), topic_totals(before)
    topics = [
        {"topic": topic, **now[topic.id],
         "change": now[topic.id]["total"] - then.get(topic.id, {"total": Decimal(0)})["total"] if before else None}
        for topic in ALL if topic.id in now
    ]
    topics.sort(key=lambda row: (row["topic"] is OTHER, -row["total"]))
    # Credit notes can push a topic below zero. Such a topic has no area.
    positive = sorted((row for row in topics if row["total"] > 0), key=lambda row: -row["total"])
    shares = [row["total"] for row in positive]
    values = [float(value) for value in shares]
    for row, euros, wide, tall in zip(positive, hundred(shares), treemap(values, 1120, 470), treemap(values, 340, 560)):
        row |= {"euros": euros, "wide": wide, "tall": tall}
    total = sum((r["amount"] or 0 for r in invoices), Decimal(0))
    earlier = sum((r["amount"] or 0 for r in before), Decimal(0))
    return {"topics": topics, "pieces": positive, "last": last, "total": total,
            "change": total - earlier if before else None, "running": year is not None and year == newest}


def months(by_year: dict[int, list[dict]], year: int) -> list[dict]:
    """Twelve months with the same month of the year before."""
    def totals(y: int) -> dict[int, Decimal]:
        found = defaultdict(Decimal)
        for r in by_year.get(y, []) if y >= FIRST_FULL_YEAR or y == year else []:
            if r["date"]:
                found[r["date"].month] += r["amount"] or 0
        return found
    now, then = totals(year), totals(year - 1)
    return [{"month": m, "total": now[m], "before": then[m] if then else None} for m in range(1, 13)]
