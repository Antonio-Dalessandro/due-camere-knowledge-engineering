from datetime import date
from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import OWL
from owlrl import DeductiveClosure, OWLRL_Semantics
from pipeline.core import (
    ROOT,
    KE,
    uri,
    age,
    age_band,
    interval,
    duration,
    snapshot,
    aggregate,
    validation,
    select,
)

EX = Namespace("https://example.org/due-camere/fixture/")


def test_pipeline_defaults_to_full_real_snapshot():
    from pipeline.__main__ import parser

    args = parser().parse_args(["transform"])
    assert args.mode == "real" and args.full
    assert not parser().parse_args(["transform", "--sample"]).full


def fixture():
    return Graph().parse(ROOT / "tests/fixtures/parliament.ttl", format="turtle")


def test_temporal():
    d = date(2022, 1, 1)
    assert interval("2022-01-01", "2022-02-01", d) == "active"
    assert interval("2020-01-01", "2022-01-01", d) == "inactive"
    assert interval("2020-01-01", None, d) == "unknown"
    assert interval("2020-01-01", None, d, True) == "active"
    assert interval(None, "2022-01-02", d) == "unknown"
    assert interval("2023-01-01", "2022-01-01", d) == "unknown"
    assert interval("2022-01-02", "2023-01-01", d) == "inactive"


def test_age_and_duration():
    assert age("1987-02-28", date(2022, 1, 1)) == 34
    assert age("1987-02-28", date(2022, 3, 1)) == 35
    assert age("2000-02-29", date(2021, 2, 28)) == 20
    assert age("2000-02-29", date(2021, 3, 1)) == 21
    assert age("2000", date(2022, 1, 1)) is None
    assert age_band(34) == "<35" and age_band(65) == "65+"
    assert duration("2020-01-01", "2020-02-01") == 31
    assert duration("2020-02-01", "2020-01-01") is None
    assert duration("2020-01-01", None) is None


def test_identity_and_non_inference():
    assert uri("person", "source/1") == uri("person", "source/1")
    assert uri("person", "source/1") != uri("person", "source/2")
    assert uri("person", "source/1") != uri("mandate", "source/1")
    g = fixture()
    ont = Graph().parse(ROOT / "ontology/parliament.ttl")
    for t in ont:
        g.add(t)
    assert (EX.r1, KE.isReadingOf, EX.bill1) in g
    assert (EX.bill1, KE.hasReading, EX.r1) in g
    # La tripla inversa viene effettivamente derivata, non già asserita.
    g.remove((EX.r1, KE.isReadingOf, EX.bill1))
    assert (EX.r1, KE.isReadingOf, EX.bill1) not in g
    DeductiveClosure(OWLRL_Semantics).expand(g)
    assert (EX.r1, KE.isReadingOf, EX.bill1) in g
    assert (EX.p1, OWL.sameAs, EX.p2) not in g
    assert (EX.p1, KE.inGroup, EX.gruppoA) not in g


def test_shape_violation_and_warning():
    g = fixture()
    ok, _, _ = validation(g)
    assert ok
    g.remove((EX.m1, KE.hasPerson, None))
    ok, _, _ = validation(g)
    assert not ok
    g = fixture()
    ok, report, text = validation(g)
    assert ok and "Warning" in text


def test_queries_and_aggregate_idempotent():
    g = snapshot(fixture(), date(2022, 1, 1))
    rows = select(g, "queries/analysis/population.rq")
    assert {str(x.chamber).split("/")[-1]: int(x.total) for x in rows} == {
        "camera": 2,
        "senato": 1,
    }
    a = aggregate(g, date(2022, 1, 1), "fixture")
    b = aggregate(g, date(2022, 1, 1), "fixture")
    assert set(a) == set(b) and len(list(a.subjects(RDF.type, KE.Observation))) > 2
    for chamber in [EX.camera, EX.senato]:
        obs = next(
            x
            for x in a.subjects(KE.inChamber, chamber)
            if str(a.value(x, KE.indicator)) == "active-persons"
        )
        expected = next(int(r.total) for r in rows if r.chamber == chamber)
        assert int(a.value(obs, KE.numerator)) == expected
    professions = select(g, "queries/analysis/dimensions.rq", property=KE.profession)
    assert any(r.value == EX.prof2 and int(r.n) == 2 for r in professions)
    assert len(select(g, "queries/analysis/readings.rq")) == 3


def test_multi_valued_date_does_not_create_arbitrary_result():
    g = fixture()
    g.add(
        (
            EX.m1,
            KE.endDate,
            Literal(
                "2022-10-12", datatype=URIRef("http://www.w3.org/2001/XMLSchema#date")
            ),
        )
    )
    snapshot(g, date(2022, 1, 1))
    assert str(g.value(EX.m1, KE.temporalStatus)) == "unknown"
    assert (EX.m1, KE.activeAtSnapshot, Literal(True)) not in g


def test_missing_dimension_observation():
    g = snapshot(fixture(), date(2022, 1, 1))
    a = aggregate(g, date(2022, 1, 1), "fixture")
    observations = [
        o
        for o in a.subjects(KE.indicator, KE.profession)
        if a.value(o, KE.inChamber) == EX.senato
    ]
    assert len(observations) == 1
    obs = observations[0]
    assert a.value(obs, KE.category) is None
    assert int(a.value(obs, KE.numerator)) == 1 and int(a.value(obs, KE.missing)) == 1
    assert int(a.value(obs, KE.denominator)) == 1


def test_procedure_link_is_based_on_explicit_id(tmp_path):
    import json
    from pipeline.core import add_legislative_sample

    def binding(ident, phase, order, chamber, number):
        return {
            k: {"value": str(v)}
            for k, v in {
                "idDdl": ident,
                "fase": phase,
                "ordine": order,
                "ramo": chamber,
                "numero": number,
                "titolo": "Test inventato",
            }.items()
        }

    data = {
        "results": {
            "bindings": [
                binding("44736", "https://example.test/1", 1, "S", 1),
                binding("44736", "https://example.test/2", 2, "C", 2),
            ]
        }
    }
    path = tmp_path / "iter.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    g = Graph()
    add_legislative_sample(g, path)
    assert len(set(g.subjects(RDF.type, KE.Bill))) == 1
    assert len(set(g.subjects(RDF.type, KE.Reading))) == 2
    assert len(list(g.triples((None, KE.nextReading, None)))) == 1
    assert len(list(g.triples((None, OWL.sameAs, None)))) == 0


def test_iteration_sources_titles_and_gaps_are_not_guessed(tmp_path):
    import json
    from rdflib.namespace import DCTERMS, RDFS
    from pipeline.core import add_legislative_sample, uri

    def row(ident, phase, order, title):
        return {
            key: {"value": str(value)}
            for key, value in {
                "idDdl": ident,
                "fase": phase,
                "ordine": order,
                "ramo": "S",
                "numero": order,
                "titolo": title,
            }.items()
        }

    rows = [
        row("123", "https://example.test/phase1", 1, "Titolo uno"),
        row("123", "https://example.test/phase3", 3, "Titolo tre"),
    ]
    path = tmp_path / "iter.json"
    path.write_text(json.dumps({"results": {"bindings": rows}}), encoding="utf-8")
    evidence = [
        {**item, "iter": {"type": "uri", "value": "http://dati.senato.it/iterDdl/123"}}
        for item in rows
    ]
    graph = Graph()
    add_legislative_sample(graph, path, source_rows=evidence)
    bill = uri("bill-senato-iter", "123")
    first = uri("reading-senato", "https://example.test/phase1")
    last = uri("reading-senato", "https://example.test/phase3")
    assert (bill, DCTERMS.source, URIRef("http://dati.senato.it/iterDdl/123")) in graph
    assert (first, RDFS.label, Literal("Titolo uno", lang="it")) in graph
    assert (last, RDFS.label, Literal("Titolo tre", lang="it")) in graph
    assert not list(graph.objects(bill, RDFS.label))
    assert (first, KE.nextReading, last) not in graph
    import pytest

    with pytest.raises(ValueError, match="non riscontrati"):
        add_legislative_sample(Graph(), path, source_rows=evidence[:1])
    different_title = [dict(item) for item in evidence]
    different_title[0]["titolo"] = {"value": "Titolo diverso"}
    with pytest.raises(ValueError, match="non riscontrati"):
        add_legislative_sample(Graph(), path, source_rows=different_title)


def test_shared_reading_with_different_successors_has_no_global_edge(tmp_path):
    import json
    from pipeline.core import add_legislative_sample, uri

    def row(ident, phase, order):
        return {
            key: {"value": str(value)}
            for key, value in {
                "idDdl": ident,
                "fase": phase,
                "ordine": order,
                "ramo": "S",
                "numero": order,
            }.items()
        }

    rows = [
        row("1", "https://example.test/shared", 1),
        row("1", "https://example.test/a", 2),
        row("2", "https://example.test/shared", 1),
        row("2", "https://example.test/b", 2),
    ]
    path = tmp_path / "iter.json"
    path.write_text(json.dumps({"results": {"bindings": rows}}), encoding="utf-8")
    graph = Graph()
    add_legislative_sample(graph, path)
    shared = uri("reading-senato", "https://example.test/shared")
    assert not list(graph.objects(shared, KE.nextReading))


def test_active_group_overlap_conflict():
    from pipeline.core import classify_memberships

    g = fixture()
    snapshot(g, date(2022, 1, 1))
    classify_memberships(g, date(2022, 1, 1))
    assert (EX.ad1, KE.activeAtSnapshot, Literal(True)) in g
    g.add((EX.ad4, RDF.type, KE.Membership))
    g.add((EX.ad4, KE.forMandate, EX.m1))
    g.add((EX.ad4, KE.inGroup, EX.gruppoB))
    g.add(
        (
            EX.ad4,
            KE.startDate,
            Literal(
                "2020-01-01", datatype=URIRef("http://www.w3.org/2001/XMLSchema#date")
            ),
        )
    )
    g.add(
        (
            EX.ad4,
            KE.endDate,
            Literal(
                "2022-10-13", datatype=URIRef("http://www.w3.org/2001/XMLSchema#date")
            ),
        )
    )
    classify_memberships(g, date(2022, 1, 1))
    assert (EX.ad1, KE.temporalStatus, Literal("conflict")) in g
    assert (EX.ad4, KE.temporalStatus, Literal("conflict")) in g
    assert (EX.ad1, KE.activeAtSnapshot, Literal(True)) not in g


def test_shared_reading_is_valid_when_acts_are_combined():
    g = fixture()
    g.add((EX.bill2, RDF.type, KE.Bill))
    g.add((EX.r1, KE.isReadingOf, EX.bill2))
    g.add((EX.bill2, KE.hasReading, EX.r1))
    ok, _, _ = validation(g)
    assert ok
    assert len(set(g.objects(EX.r1, KE.isReadingOf))) == 2


def test_group_is_not_assigned_when_mandate_boundary_is_unknown():
    from pipeline.core import classify_memberships, mark_source_boundaries_unknown

    g = fixture()
    at = date(2018, 3, 23)
    snapshot(g, at)
    mark_source_boundaries_unknown(g, at)
    classify_memberships(g, at)
    assert (EX.m1, KE.temporalStatus, Literal("unknown")) in g
    assert (EX.m1, KE.activeGroup, None) not in g


def test_dimension_denominator_excludes_missing_values():
    g = snapshot(fixture(), date(2022, 1, 1))
    a = aggregate(g, date(2022, 1, 1), "fixture")
    obs = next(
        o
        for o in a.subjects(KE.indicator, KE.degree)
        if a.value(o, KE.inChamber) == EX.camera
        and a.value(o, KE.category) == EX.degree1
    )
    assert int(a.value(obs, KE.numerator)) == 1
    assert int(a.value(obs, KE.denominator)) == 1
    assert int(a.value(obs, KE.total)) == 2
    assert int(a.value(obs, KE.missing)) == 1
