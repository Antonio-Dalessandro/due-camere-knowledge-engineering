import json
from rdflib import Graph, RDF, URIRef
from pipeline.core import KE, uri, add_wikidata


def test_only_confirmed_links_are_imported_and_values_remain_multivalued(tmp_path):
    g = Graph()
    person = uri("person", "source:1")
    other = uri("person", "source:2")
    g.add((person, RDF.type, KE.Person))
    g.add((other, RDF.type, KE.Person))

    def link(source, candidate, status):
        return {
            "source_uri": source,
            "candidate_uri": candidate,
            "status": status,
            "criterion": "P1341 + P569",
            "checked_at": "2026-12-07T10:00:00+00:00",
        }

    def fact(person, prop, value):
        return {
            "person": {"value": person},
            "property": {"value": "http://www.wikidata.org/prop/direct/" + prop},
            "value": {"value": value},
        }

    q1 = "http://www.wikidata.org/entity/Q1"
    q2 = "http://www.wikidata.org/entity/Q2"
    data = {
        "links": [link("source:1", q1, "confirmed"), link("source:2", q2, "ambiguous")],
        "statements": [
            fact(q1, "P106", "http://www.wikidata.org/entity/Q10"),
            fact(q1, "P106", "http://www.wikidata.org/entity/Q11"),
            fact(q2, "P106", "http://www.wikidata.org/entity/Q12"),
        ],
    }
    path = tmp_path / "wikidata.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    add_wikidata(g, path)
    assert (person, KE.wikidataResource, URIRef(q1)) in g
    assert len(set(g.objects(person, KE.profession))) == 2
    assert (other, KE.wikidataResource, None) not in g
    assert (other, KE.profession, None) not in g


def test_identity_requires_unique_identifier_and_matching_birth(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from pipeline import enrich

    raw = tmp_path / "data/raw"
    raw.mkdir(parents=True)
    for source in ("camera", "senato"):
        (raw / (source + "-extract.json")).write_text("{}", encoding="utf-8")
    people = {
        "camera": {
            "source:1": {"id": "1", "births": {"1980-01-02"}},
            "source:2": {"id": "2", "births": {"1980-01-02"}},
        },
        "senato": {"source:3": {"id": "3", "births": {"1980-01-02"}}},
    }

    def binding(code, candidate, birth):
        return {
            "id": {"value": code},
            "person": {"value": candidate},
            "birth": {"value": birth + "T00:00:00Z"},
        }

    def fake_run(session, query):
        if "SELECT ?id" in query and "P1341" in query:
            return [
                binding("1", "http://www.wikidata.org/entity/Q1", "1980-01-02"),
                binding("2", "http://www.wikidata.org/entity/Q2", "1979-01-02"),
            ]
        if "SELECT ?id" in query:
            return []
        return []

    monkeypatch.setattr(enrich, "ROOT", tmp_path)
    monkeypatch.setattr(enrich, "_source_people", lambda source: people[source])
    monkeypatch.setattr(
        enrich, "_get_session", lambda: SimpleNamespace(_ke_cache_hit=True)
    )
    monkeypatch.setattr(enrich, "_run", fake_run)
    report = enrich.acquire_wikidata()
    payload = json.loads((raw / "wikidata-enrichment.json").read_text(encoding="utf-8"))
    statuses = {item["source_uri"]: item["status"] for item in payload["links"]}
    assert statuses == {
        "source:1": "confirmed",
        "source:2": "ambiguous",
        "source:3": "unmatched",
    }
    assert (
        report["confirmed"] == 1
        and report["unmatched"] == 1
        and report["ambiguous"] == 1
    )


def test_wikidata_api_filters_ranks_and_rechecks_identity(monkeypatch, tmp_path):
    import hashlib
    from pipeline import wikidata_api as api

    raw = tmp_path / "data/raw"
    raw.mkdir(parents=True)
    (tmp_path / "reports/generated").mkdir(parents=True)
    source_hashes = {}
    for source in ("camera", "senato"):
        path = raw / f"{source}-extract.json"
        path.write_text("{}", encoding="utf-8")
        source_hashes[source] = hashlib.sha256(path.read_bytes()).hexdigest()
    link = {
        "source": "camera",
        "source_uri": "source:1",
        "candidate_uri": api.ENTITY + "Q1",
        "status": "confirmed",
        "source_id": "123",
        "source_birth": "1980-01-02",
        "criterion": "P1341 + P569",
        "checked_at": "2020-01-01T00:00:00Z",
    }
    (raw / "wikidata-enrichment.json").write_text(
        json.dumps({"source_hashes": source_hashes, "links": [link], "statements": []}),
        encoding="utf-8",
    )

    def claim(value, rank="normal", snaktype="value"):
        return {
            "rank": rank,
            "mainsnak": {"snaktype": snaktype, "datavalue": {"value": value}},
        }

    entity = {
        "claims": {
            "P1341": [claim("123")],
            "P569": [claim({"time": "+1980-01-02T00:00:00Z", "precision": 11})],
            "P106": [
                claim({"id": "Q10"}),
                claim({"id": "Q11"}, "preferred"),
                claim({"id": "Q12"}, "deprecated"),
            ],
        }
    }
    monkeypatch.setattr(api, "ROOT", tmp_path)
    monkeypatch.setattr(
        api,
        "_fetch",
        lambda session, ids, props: {"Q1": entity}
        if props == "claims"
        else {"Q11": {"labels": {"it": "Docente"}}},
    )
    report = api.acquire()
    payload = json.loads((raw / "wikidata-enrichment.json").read_text(encoding="utf-8"))
    assert report["confirmed"] == 1
    assert len(payload["statements"]) == 1
    assert payload["statements"][0]["value"]["value"] == api.ENTITY + "Q11"
    assert payload["statements"][0]["label"]["value"] == "Docente"
    assert (raw / "wikidata-enrichment.before-api.json").exists()
