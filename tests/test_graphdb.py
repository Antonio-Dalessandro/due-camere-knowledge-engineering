import json
import os
import pytest
import requests
from rdflib import Dataset
from pipeline.core import GRAPH, ROOT


@pytest.mark.skipif(
    not os.getenv("KE_TEST_GRAPHDB"),
    reason="GraphDB non configurato; integrazione non verificata",
)
def test_graphdb_snapshot_matches_local_dataset():
    endpoint = os.environ["KE_TEST_GRAPHDB"].rstrip("/")
    report = json.loads(
        (ROOT / "reports/generated/graphdb-load.json").read_text(encoding="utf-8")
    )
    assert report["endpoint"] == endpoint and report["status"] == "ok"
    dataset = Dataset()
    dataset.parse(ROOT / "data/processed" / f"{report['mode']}.trig", format="trig")
    for name in ("ontology", "integrated", "aggregates"):
        graph = report["graphs"][name]["uri"]
        query = "SELECT (COUNT(*) AS ?n) WHERE { GRAPH <" + graph + "> { ?s ?p ?o } }"
        response = requests.get(
            endpoint,
            params={"query": query, "infer": "false"},
            headers={"Accept": "application/sparql-results+json"},
            timeout=30,
        )
        response.raise_for_status()
        assert int(response.json()["results"]["bindings"][0]["n"]["value"]) == len(
            dataset.graph(GRAPH[name])
        )


@pytest.mark.skipif(
    not os.getenv("KE_TEST_GRAPHDB"),
    reason="GraphDB non configurato; integrazione non verificata",
)
def test_graphdb_rdfs_inference_is_distinct_from_explicit_facts():
    from rdflib import RDF
    from pipeline.core import KE

    endpoint = os.environ["KE_TEST_GRAPHDB"].rstrip("/")
    dataset = Dataset()
    dataset.parse(ROOT / "data/processed/real.trig", format="trig")
    person = next(dataset.graph(GRAPH.integrated).subjects(RDF.type, KE.Person))
    query = "ASK { " + person.n3() + " a <http://xmlns.com/foaf/0.1/Person> }"
    values = []
    for infer in ("false", "true"):
        response = requests.get(
            endpoint,
            params={"query": query, "infer": infer},
            headers={"Accept": "application/sparql-results+json"},
            timeout=30,
        )
        response.raise_for_status()
        values.append(response.json()["boolean"])
    assert values == [False, True]
