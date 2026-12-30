"""Pubblicazione di uno snapshot in grafi nuovi, senza svuotare repository esistenti."""

import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from rdflib import Dataset

from .core import GRAPH, ROOT, validation

SNAPSHOTS = "https://example.org/due-camere/snapshots/"


def load_snapshot(endpoint, mode="real"):
    if mode not in ("real", "fixture"):
        raise ValueError("Modalità non valida")
    parsed = urlparse(endpoint)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or "/repositories/" not in parsed.path
    ):
        raise ValueError("Indicare l’URL completo di un repository GraphDB")
    source = ROOT / "data/processed" / (mode + ".trig")
    data = source.read_bytes()
    snapshot_id = hashlib.sha256(data).hexdigest()
    dataset = Dataset()
    dataset.parse(data=data, format="trig")
    valid, _, _ = validation(dataset.graph(GRAPH.integrated))
    if not valid:
        raise ValueError("Validazione SHACL bloccante: caricamento non eseguito")
    report = {
        "endpoint": endpoint.rstrip("/"),
        "mode": mode,
        "snapshot": snapshot_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "in_progress",
        "graphs": {},
    }
    destination = ROOT / "reports/generated/graphdb-load.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        for name in ("ontology", "integrated", "aggregates"):
            graph = dataset.graph(GRAPH[name])
            target = SNAPSHOTS + snapshot_id + "/" + name
            payload = graph.serialize(format="turtle").encode("utf-8")
            response = requests.post(
                endpoint.rstrip("/") + "/statements",
                params={"context": "<" + target + ">"},
                data=payload,
                headers={"Content-Type": "text/turtle"},
                timeout=90,
            )
            response.raise_for_status()
            query = (
                "SELECT (COUNT(*) AS ?n) WHERE { GRAPH <" + target + "> { ?s ?p ?o } }"
            )
            checked = requests.get(
                endpoint,
                params={"query": query, "infer": "false"},
                headers={"Accept": "application/sparql-results+json"},
                timeout=60,
            )
            checked.raise_for_status()
            remote_count = int(checked.json()["results"]["bindings"][0]["n"]["value"])
            if remote_count != len(graph):
                raise ValueError(
                    f"Conteggio differente nel grafo {name}: locale {len(graph)}, GraphDB {remote_count}"
                )
            report["graphs"][name] = {"uri": target, "count": remote_count}
        report["status"] = "ok"
    except (requests.RequestException, ValueError, KeyError, IndexError) as exc:
        report.update(status="error", error=str(exc))
    # Conserva il riferimento all'ultimo caricamento valido se il successivo fallisce.
    if report["status"] != "ok":
        destination = destination.with_name("graphdb-load-error.json")
    destination.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
