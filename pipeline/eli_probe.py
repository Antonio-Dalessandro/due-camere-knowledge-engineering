"""Ricognizione limitata del laboratorio ELI-DL, senza importare risultati nel grafo."""

import hashlib
import json
from datetime import datetime, timezone

import requests

from .core import ROOT

ENDPOINT = "https://dati.camera.it/eli-dl-lab/parl-consolidato/query"
PREFIX = "PREFIX dl: <http://data.europa.eu/eli/eli-draft-legislation-ontology#>\n"
QUERIES = {
    "processi_uri_18": "SELECT ?p ?n WHERE { ?p a dl:LegislativeProcess; dl:process_number ?n. FILTER(CONTAINS(STR(?p), '/pdl/18/')) } LIMIT 5",
    "letture_uri_18": "ASK { ?r dl:activity_id ?n. FILTER(CONTAINS(STR(?r), '/lettura/18/')) }",
    "lettura_c1813": 'SELECT ?r ?n WHERE { ?r dl:activity_id ?n. FILTER(STR(?n) = "C.1813") } LIMIT 20',
    "lettura_c3156b": 'SELECT ?r ?n WHERE { ?r dl:activity_id ?n. FILTER(STR(?n) = "C.3156-B") } LIMIT 20',
}


def probe():
    results = {}
    for name, query in QUERIES.items():
        try:
            response = requests.get(
                ENDPOINT,
                params={
                    "query": PREFIX + query,
                    "format": "application/sparql-results+json",
                },
                headers={"User-Agent": "DueCamereKE/1.0 ricerca accademica"},
                timeout=35,
            )
            response.raise_for_status()
            results[name] = {
                "query": PREFIX + query,
                "http_status": response.status_code,
                "response_sha256": hashlib.sha256(response.content).hexdigest(),
                "response": response.json(),
            }
        except (requests.RequestException, ValueError) as exc:
            results[name] = {"query": PREFIX + query, "error": str(exc)}
    report = {
        "endpoint": ENDPOINT,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "ok"
        if all("response" in result for result in results.values())
        else "incomplete",
        "queries": results,
        "interpretation": "Ricognizione limitata: l'assenza di risultati non dimostra l'assenza di dati nell'intero laboratorio. Nessun risultato è importato nel grafo.",
    }
    path = ROOT / "reports/generated/eli-lab-coverage.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    result = probe()
    print("ELI-DL:", result["status"])
    raise SystemExit(0 if result["status"] == "ok" else 1)
