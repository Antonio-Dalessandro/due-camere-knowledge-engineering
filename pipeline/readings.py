"""Tipi documentati delle date iniziali delle letture."""

from collections import defaultdict
from rdflib import Literal, RDF
from .core import KE, ROOT, uri
from .geography import _rows


def add_reading_types(graph, rows=None):
    if rows is None:
        rows = _rows(
            ROOT / "data/raw/senato-reading-types.json",
            ROOT / "reports/generated/senato-reading-types-report.json",
        )
    found = defaultdict(set)
    for row in rows:
        reading = uri("reading-senato", row["ddl"]["value"])
        if (reading, RDF.type, KE.Reading) in graph:
            found[reading].add(row["tipo"]["value"])
    for reading, types in found.items():
        if len(types) == 1 and next(iter(types)) in ("presentato", "trasmesso"):
            graph.add((reading, KE.startType, Literal(next(iter(types)))))
