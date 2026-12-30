from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import XSD
from pipeline.core import KE
from pipeline.quality import audit


def test_audit_finds_cycles_and_overlapping_groups(monkeypatch, tmp_path):
    import pipeline.quality as quality

    monkeypatch.setattr(quality, "ROOT", tmp_path)
    g = Graph()
    r1, r2 = URIRef("urn:r1"), URIRef("urn:r2")
    for reading in (r1, r2):
        g.add((reading, RDF.type, KE.Reading))
    g.add((r1, KE.nextReading, r2))
    g.add((r2, KE.nextReading, r1))
    mandate = URIRef("urn:mandate")
    for item, group, start, end in [
        ("a", "one", "2022-01-01", "2022-03-01"),
        ("b", "two", "2022-02-01", "2022-04-01"),
    ]:
        member = URIRef("urn:" + item)
        for predicate, value in [
            (RDF.type, KE.Membership),
            (KE.forMandate, mandate),
            (KE.inGroup, URIRef("urn:" + group)),
            (KE.startDate, Literal(start, datatype=XSD.date)),
            (KE.endDate, Literal(end, datatype=XSD.date)),
        ]:
            g.add((member, predicate, value))
    report = audit(g, "fixture")
    assert report["checks"]["reading_cycles"]["count"] == 2
    assert report["checks"]["overlapping_groups"]["count"] == 1
