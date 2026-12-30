"""Verifica gli URI degli iter e i collegamenti alle fasi presso il Senato."""

import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone

import requests

from .core import ROOT

ENDPOINT = "https://dati.senato.it/sparql"
RAW = ROOT / "data/raw/senato-iter-sources.json"
REPORT = ROOT / "reports/generated/senato-iter-sources-report.json"


def key(row):
    return tuple(
        row.get(field, {}).get("value", "")
        for field in ("idDdl", "fase", "ordine", "ramo", "numero")
    )


def acquire():
    old_path = ROOT / "data/raw/senato-iter-reviewed.json"
    old_report = json.loads(
        (ROOT / "reports/generated/senato-iter-reviewed-report.json").read_text(
            encoding="utf-8"
        )
    )
    if old_report.get("status") != "ok" or hashlib.sha256(
        old_path.read_bytes()
    ).hexdigest() != old_report.get("sha256"):
        raise ValueError("Snapshot originale degli iter non verificato")
    old_rows = json.loads(old_path.read_text(encoding="utf-8"))["results"]["bindings"]
    ids = sorted({row["idDdl"]["value"] for row in old_rows}, key=int)
    if not ids or any(not value.isdigit() for value in ids):
        raise ValueError("Identificativi degli iter non validi")
    query = (
        """PREFIX osr: <http://dati.senato.it/osr/>
SELECT DISTINCT ?iter ?idDdl ?fase ?ordine ?ramo ?numero ?leg ?titolo WHERE {
 ?iter a osr:IterDdl; osr:idDdl ?idDdl; osr:fase ?faseIter.
 ?faseIter osr:ddl ?fase; osr:progrIter ?ordine.
 OPTIONAL {?fase osr:ramo ?ramo} OPTIONAL {?fase osr:numeroFase ?numero}
 OPTIONAL {?fase osr:legislatura ?leg} OPTIONAL {?fase osr:titolo ?titolo}
 FILTER(?idDdl IN ("""
        + ",".join(ids)
        + """))
} ORDER BY ?idDdl ?ordine ?fase ?titolo"""
    )
    response = requests.get(
        ENDPOINT,
        params={"query": query, "format": "application/sparql-results+json"},
        headers={
            "Accept": "application/sparql-results+json",
            "User-Agent": "DueCamereKE/1.0 ricerca accademica",
        },
        timeout=60,
    )
    response.raise_for_status()
    rows = response.json()["results"]["bindings"]
    by_id = defaultdict(set)
    for row in rows:
        if row.get("iter", {}).get("type") == "uri":
            by_id[row.get("idDdl", {}).get("value", "")].add(row["iter"]["value"])
    original_keys = {key(row) for row in old_rows}
    current_keys = {key(row) for row in rows}
    missing = sorted(original_keys - current_keys)
    extra = sorted(current_keys - original_keys)
    current_titles = defaultdict(set)
    for row in rows:
        current_titles[key(row)].add(row.get("titolo", {}).get("value"))
    title_differences = [
        {
            "idDdl": row["idDdl"]["value"],
            "fase": row["fase"]["value"],
            "original_title": row.get("titolo", {}).get("value"),
            "current_titles": sorted(
                value for value in current_titles[key(row)] if value is not None
            ),
        }
        for row in old_rows
        if row.get("titolo", {}).get("value") not in current_titles[key(row)]
    ]
    if (
        missing
        or extra
        or title_differences
        or any(len(by_id[ident]) != 1 for ident in ids)
    ):
        raise ValueError(
            f"Riscontro discordante: {len(missing)} fasi mancanti, {len(extra)} aggiuntive, {len(title_differences)} titoli diversi o URI non univoci"
        )
    RAW.parent.mkdir(parents=True, exist_ok=True)
    RAW.write_bytes(response.content)
    report = {
        "status": "ok",
        "source": "Senato della Repubblica",
        "endpoint": ENDPOINT,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "query": query,
        "http_status": response.status_code,
        "rows": len(rows),
        "procedures": len(ids),
        "original_phase_keys": len(original_keys),
        "matched_phase_keys": len(original_keys - set(missing)),
        "title_rows_checked": len(old_rows),
        "title_differences": title_differences,
        "sha256": hashlib.sha256(response.content).hexdigest(),
        "original_sha256": old_report["sha256"],
    }
    REPORT.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    result = acquire()
    print(
        "Senato iter:",
        result["procedures"],
        "procedimenti;",
        result["matched_phase_keys"],
        "fasi riscontrate",
    )
