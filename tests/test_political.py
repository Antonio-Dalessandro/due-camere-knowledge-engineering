from datetime import date
from rdflib import Graph, Literal, RDF, URIRef
from pipeline.core import KE, uri
from pipeline.political import add_classifications


def test_only_confirmed_time_bounded_group_classifications_are_applied():
    g = Graph()
    group_uri = "http://example.test/g1"
    group = uri("group", group_uri)
    mandate = URIRef("http://example.test/m")
    g.add((group, RDF.type, KE.ParliamentaryGroup))
    g.add((mandate, KE.activeGroup, group))
    row = {
        "group_uri": group_uri,
        "party_uri": "http://www.wikidata.org/entity/Q47729",
        "area_uri": "http://www.wikidata.org/entity/Q737014",
        "start": "2020-01-01",
        "end": "2023-01-01",
        "evidence": "https://example.test/group | https://www.wikidata.org/wiki/Q47729",
        "status": "pending",
    }
    add_classifications(g, date(2022, 1, 1), [row])
    assert (mandate, KE.activeArea, None) not in g
    row["status"] = "confirmed"
    add_classifications(g, date(2022, 1, 1), [row])
    assert (mandate, KE.activeArea, URIRef(row["area_uri"])) in g
    row["end"] = "2022-01-01"
    add_classifications(g, date(2022, 1, 1), [row])
    assert (mandate, KE.activeArea, None) not in g


def test_conflicting_group_areas_are_not_chosen_arbitrarily():
    g = Graph()
    group_uri = "http://example.test/g2"
    group = uri("group", group_uri)
    mandate = URIRef("http://example.test/m2")
    g.add((group, RDF.type, KE.ParliamentaryGroup))
    g.add((mandate, KE.activeGroup, group))
    row = {
        "group_uri": group_uri,
        "party_uri": "http://www.wikidata.org/entity/Q1",
        "area_uri": "http://www.wikidata.org/entity/Q737014",
        "start": "2020-01-01",
        "end": "2023-01-01",
        "evidence": "https://example.test/source",
        "status": "confirmed",
    }
    other = {
        **row,
        "party_uri": "http://www.wikidata.org/entity/Q2",
        "area_uri": "http://www.wikidata.org/entity/Q844072",
    }
    add_classifications(g, date(2022, 1, 1), [row, other])
    assert (mandate, KE.activeArea, None) not in g
    assert (mandate, KE.classificationStatus, Literal("eterogenea")) in g
