"""Queries on the published database for the pages that are built in advance."""

import duckdb


class Database:
    def __init__(self, connection: duckdb.DuckDBPyConnection):
        self.connection = connection

    def all(self, sql: str, values: list | tuple = ()) -> list[dict]:
        result = self.connection.execute(sql, list(values))
        names = [c[0] for c in result.description]
        return [dict(zip(names, row)) for row in result.fetchall()]

    def years(self) -> list[int]:
        return [r["year"] for r in self.all("SELECT DISTINCT year FROM records WHERE year IS NOT NULL ORDER BY 1 DESC")]

    def contract_types(self) -> list[str]:
        return [r["type"] for r in self.all(
            "SELECT type FROM records WHERE type <> '' GROUP BY type ORDER BY count(*) DESC, type")]

    def dashboard(self, year: int | None) -> dict:
        """Record types are never added together."""
        scope, values = ("year = ?", [year]) if year is not None else ("true", [])
        counts = self.all(
            f"SELECT kind, count(*) n, sum(amount) total FROM records WHERE {scope} GROUP BY kind", values)
        contracts, = self.all(
            f"""SELECT count(*) n,
                       sum(amount) FILTER (WHERE direction = 'spending' AND NOT cancelled) total,
                       count(*) FILTER (WHERE direction <> 'spending' OR cancelled) excluded
                FROM records WHERE kind = 'zmluva' AND {scope}""",
            values,
        )
        return {
            "counts": {row["kind"]: row for row in counts},
            "contracts": contracts,
            "bands": self.all(
                f"""SELECT CASE WHEN amount IS NULL THEN 5 WHEN amount < 1000 THEN 0 WHEN amount < 10000 THEN 1
                                WHEN amount < 50000 THEN 2 WHEN amount < 200000 THEN 3 ELSE 4 END band, count(*) n
                    FROM records WHERE kind = 'zmluva' AND {scope} GROUP BY 1 ORDER BY 1""",
                values,
            ),
            "suppliers": self.all(
                f"""SELECT p.ico, s.name, count(*) n, sum(r.amount) total
                    FROM records r JOIN parties p ON p.kind = r.kind AND p.id = r.id JOIN suppliers s ON s.ico = p.ico
                    WHERE r.kind = 'faktura' AND {scope} GROUP BY 1, 2 ORDER BY total DESC, 1 LIMIT 10""",
                values,
            ),
            "largest": self.all(
                f"""SELECT * FROM records WHERE kind = 'zmluva' AND NOT cancelled AND amount IS NOT NULL AND number <> '' AND {scope}
                    ORDER BY amount DESC, id LIMIT 10""",
                values,
            ),
        }

    def contract_years(self) -> list[dict]:
        return self.all(
            """SELECT year AS label, count(*) n FROM records
               WHERE kind = 'zmluva' AND year BETWEEN 2011 AND 2100 GROUP BY 1 ORDER BY 1""")

    def contract_gaps(self) -> dict:
        return self.all(
            """SELECT count(*) n, count(*) FILTER (WHERE amount IS NULL) without_amount,
                      count(*) FILTER (WHERE direction = 'unclear') unclear, count(*) FILTER (WHERE number = '') withheld
               FROM records WHERE kind = 'zmluva'""")[0]
