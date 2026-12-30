"""Classificazioni documentate dei gruppi; non attribuisce opinioni ai singoli."""

import csv
from collections import defaultdict
from rdflib import Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, RDFS, SKOS
from .core import KE, ROOT, parse_date, uri

AREAS = {
    "http://www.wikidata.org/entity/Q164597": "Sinistra",
    "http://www.wikidata.org/entity/Q737014": "Centrosinistra",
    "http://www.wikidata.org/entity/Q6587194": "Centro",
    "http://www.wikidata.org/entity/Q844072": "Centrodestra",
    "http://www.wikidata.org/entity/Q76074": "Destra",
}


def add_classifications(graph, at, rows=None):
    if rows is None:
        path = ROOT / "data/reference/political-classifications.csv"
        if not path.exists():
            return
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    areas_by_group = defaultdict(set)
    for row in rows:
        if row.get("status") != "confirmed":
            continue
        start = parse_date(row.get("start"))
        end = parse_date(row.get("end"))
        group_uri = row.get("group_uri", "")
        party_uri = row.get("party_uri", "")
        area_uri = row.get("area_uri", "")
        evidence = row.get("evidence", "")
        group = uri("group", group_uri)
        if not (
            start
            and end
            and start < at < end
            and area_uri in AREAS
            and party_uri.startswith("http://www.wikidata.org/entity/Q")
            and evidence.startswith(("http://", "https://"))
            and (group, RDF.type, KE.ParliamentaryGroup) in graph
        ):
            continue
        area = URIRef(area_uri)
        party = URIRef(party_uri)
        record = uri(
            "political-classification",
            "|".join(
                [group_uri, party_uri, area_uri, start.isoformat(), end.isoformat()]
            ),
        )
        graph.add((record, RDF.type, KE.PoliticalClassification))
        graph.add((record, KE.classifiedGroup, group))
        graph.add((record, KE.politicalParty, party))
        graph.add((record, KE.politicalArea, area))
        graph.add((record, KE.startDate, Literal(start)))
        graph.add((record, KE.endDate, Literal(end)))
        for evidence_url in evidence.split(" | "):
            if evidence_url.startswith(("http://", "https://")):
                graph.add((record, DCTERMS.source, URIRef(evidence_url)))
        graph.add((party, RDF.type, KE.PoliticalParty))
        graph.add((area, RDF.type, SKOS.Concept))
        graph.add((area, RDFS.label, Literal(AREAS[area_uri], lang="it")))
        areas_by_group[group].add(area)
    graph.remove((None, KE.activeArea, None))
    graph.remove((None, KE.classificationStatus, None))
    for mandate, group in graph.subject_objects(KE.activeGroup):
        areas = areas_by_group.get(group, set())
        if len(areas) == 1:
            graph.add((mandate, KE.activeArea, next(iter(areas))))
            graph.add((mandate, KE.classificationStatus, Literal("documentata")))
        elif len(areas) > 1:
            graph.add((mandate, KE.classificationStatus, Literal("eterogenea")))
