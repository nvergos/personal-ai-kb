"""
search_kb.py

Command-line full-text search over the knowledge base (conversation
turns, curated evidence excerpts, and project summaries), backed by
the SQLite FTS5 index built by build_search_index.py.

Usage
-----
    python search_kb.py "cache invalidation"
    python search_kb.py "API design" --kind evidence
    python search_kb.py "azure functions" --any --limit 20
    python search_kb.py "some query" --rebuild

By default the query is treated as a single phrase (safe against FTS5
special characters). Pass --any to instead match any of the
individual words (broader recall, still safe - each word is quoted
independently before being OR'd together).
"""

from __future__ import annotations

import argparse
import sqlite3

from build_search_index import build_index
from config import INDEX_DB


def _quote(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def build_match_expression(query: str, *, any_term: bool) -> str:
    if any_term:
        terms = query.split()
        if not terms:
            return _quote(query)
        return " OR ".join(_quote(term) for term in terms)

    return _quote(query)


def search(query: str, *, kind: str | None, limit: int, any_term: bool) -> list[dict]:
    if not INDEX_DB.exists():
        build_index()

    match_expr = build_match_expression(query, any_term=any_term)

    sql = (
        "SELECT kind, session_id, ref, title, "
        "snippet(kb_search, 0, '>>', '<<', ' ... ', 12) AS snippet, "
        "bm25(kb_search) AS rank "
        "FROM kb_search WHERE kb_search MATCH ?"
    )
    params: list = [match_expr]

    if kind:
        sql += " AND kind = ?"
        params.append(kind)

    sql += " ORDER BY rank LIMIT ?"
    params.append(limit)

    conn = sqlite3.connect(INDEX_DB)
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def _parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search the knowledge base (turns, evidence, projects)."
    )
    parser.add_argument("query", help="Search query.")
    parser.add_argument(
        "--kind",
        choices=["turn", "evidence", "project"],
        help="Restrict results to one content kind. Default: all.",
    )
    parser.add_argument(
        "--limit", type=int, default=10, help="Max results to show. Default: 10."
    )
    parser.add_argument(
        "--any",
        dest="any_term",
        action="store_true",
        help="Match any word in the query instead of the whole phrase.",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Rebuild the search index before querying.",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)

    if args.rebuild:
        build_index()

    try:
        results = search(
            args.query, kind=args.kind, limit=args.limit, any_term=args.any_term
        )
    except sqlite3.OperationalError as exc:
        print(f"Search failed: {exc}")
        return 1

    if not results:
        print("No results.")
        return 0

    for i, row in enumerate(results, start=1):
        print(f"[{i}] ({row['kind']}) {row['title']}")
        if row["session_id"]:
            print(f"    session: {row['session_id']}  ref: {row['ref']}")
        else:
            print(f"    ref: {row['ref']}")
        print(f"    {row['snippet']}")
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
