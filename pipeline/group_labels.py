"""Denominazioni storiche: nessuna scelta arbitraria fra nomi o date ambigui."""

import csv
from collections import defaultdict
from datetime import date
from rdflib import Literal, RDF, URIRef
from rdflib.namespace import RDFS
from .core import KE, ROOT, parse_date, uri
from .geography import _rows


def add_senate_group_labels(graph, at, rows=None):
    if rows is None:
        rows = _rows(
            ROOT / "data/raw/senato-group-labels.json",
            ROOT / "reports/generated/senato-group-labels-report.json",
        )
    possible = defaultdict(set)
    for row in rows:
        group = uri("group", row["group"]["value"])
        start = parse_date(row.get("start", {}).get("value"))
        end = parse_date(row.get("end", {}).get("value"))
        if (
            start
            and end
            and start < at < end
            and (group, RDF.type, KE.ParliamentaryGroup) in graph
        ):
            possible[group].add(row["name"]["value"])
    for group, names in possible.items():
        if len(names) == 1:
            graph.add((group, RDFS.label, Literal(next(iter(names)), lang="it")))
            graph.add((group, KE.labelAtSnapshot, Literal(at)))


def add_camera_group_labels(graph, at, rows=None):
    """Denominazioni osservate nel resoconto del 10 gennaio, non inferite al 1°."""
    if at != date(2022, 1, 1):
        return
    if rows is None:
        path = ROOT / "data/reference/camera-group-labels-2022.csv"
        if not path.exists():
            return
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    possible = defaultdict(set)
    for row in rows:
        group = uri("group", row.get("group_uri", ""))
        observed = parse_date(row.get("observed_at"))
        source = row.get("source", "")
        name = row.get("name", "").strip()
        if (
            observed == date(2022, 1, 10)
            and source.startswith("https://www.camera.it/")
            and name
            and (group, RDF.type, KE.ParliamentaryGroup) in graph
        ):
            possible[group].add((name, source))
    for group, values in possible.items():
        if len(values) != 1:
            continue
        name, source = next(iter(values))
        graph.add((group, RDFS.label, Literal(name + " (fonte 10/01/2022)", lang="it")))
        graph.add((group, KE.labelObservedDate, Literal(date(2022, 1, 10))))
        graph.add((group, KE.labelSource, URIRef(source)))
