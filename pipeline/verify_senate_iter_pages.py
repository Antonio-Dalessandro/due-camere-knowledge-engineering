"""Verifica l'accessibilità dei collegamenti agli iter del Senato."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from rdflib import RDF
from rdflib.namespace import DCTERMS

from .core import KE, ROOT, read_graph


def verify():
    graph, _ = read_graph("real")
    sources = sorted(
        {
            str(source)
            for bill in graph.subjects(RDF.type, KE.Bill)
            for source in graph.objects(bill, DCTERMS.source)
        }
    )

    def check(url):
        parts = urlparse(url)
        if parts.hostname != "dati.senato.it" or not parts.path.startswith("/iterDdl/"):
            raise ValueError("URI iter non riconosciuto")
        entry = {"uri": url, "status": "error"}
        try:
            response = requests.get(
                url,
                headers={
                    "Accept": "text/html",
                    "User-Agent": "DueCamereKE/1.0 ricerca accademica",
                },
                timeout=30,
            )
            response.raise_for_status()
            final = urlparse(response.url)
            if final.hostname != "dati.senato.it" or final.path != parts.path + ".html":
                raise ValueError("Destinazione diversa dalla scheda attesa")
            entry.update(
                status="ok",
                http_status=response.status_code,
                page=response.url,
                sha256=hashlib.sha256(response.content).hexdigest(),
            )
        except (requests.RequestException, ValueError) as exc:
            entry["error"] = str(exc)
        return entry

    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(check, sources))
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "snapshot_sha256": hashlib.sha256(
            (ROOT / "data/processed/real.trig").read_bytes()
        ).hexdigest(),
        "count": len(results),
        "ok": sum(item["status"] == "ok" for item in results),
        "note": "Verifica accessibilità della pagina e destinazione, non revisione completa del suo contenuto.",
        "results": results,
    }
    (ROOT / "reports/generated/senato-iter-pages.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    result = verify()
    print("Pagine iter Senato:", result["ok"], "/", result["count"])
    raise SystemExit(0 if result["count"] and result["ok"] == result["count"] else 1)
