"""Acquisisce dichiarazioni dirette da Wikidata con l'API ufficiale a lotti."""

import csv
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone

import requests

from .core import ROOT
from .enrich import chunks

API = "https://www.wikidata.org/w/api.php"
ENTITY = "http://www.wikidata.org/entity/"
DIRECT = "http://www.wikidata.org/prop/direct/"


def _truthy(entity, prop):
    claims = entity.get("claims", {}).get(prop, [])
    preferred = [c for c in claims if c.get("rank") == "preferred"]
    return preferred or [c for c in claims if c.get("rank") == "normal"]


def _values(entity, prop):
    return [
        c.get("mainsnak", {}).get("datavalue", {}).get("value")
        for c in _truthy(entity, prop)
        if c.get("mainsnak", {}).get("snaktype") == "value"
    ]


def _cache_path(ids, props):
    ids = sorted(set(ids))
    key = hashlib.sha256((props + "|" + "|".join(ids)).encode()).hexdigest()
    return ROOT / "data/raw/wikidata-api-cache" / (key + ".json")


def _fetch(session, ids, props):
    ids = sorted(set(ids))
    path = _cache_path(ids, props)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["entities"]
    params = {
        "action": "wbgetentities",
        "ids": "|".join(ids),
        "props": props,
        "format": "json",
        "formatversion": "2",
        "maxlag": "5",
    }
    if props == "labels":
        params["languages"] = "it"
    for attempt in range(3):
        response = session.get(API, params=params, timeout=45)
        if response.status_code == 429:
            delay = response.headers.get("Retry-After", "10")
            if not delay.isdigit() or int(delay) > 45 or attempt == 2:
                response.raise_for_status()
            time.sleep(max(int(delay), 1))
            continue
        response.raise_for_status()
        payload = response.json()
        if payload.get("error", {}).get("code") == "maxlag" and attempt < 2:
            time.sleep(10)
            continue
        if "error" in payload or not isinstance(payload.get("entities"), dict):
            raise ValueError(
                f"Risposta Wikidata non valida: {payload.get('error', 'entities assente')}"
            )
        break
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    time.sleep(2)
    return payload["entities"]


def acquire():
    path = ROOT / "data/raw/wikidata-enrichment.json"
    old = json.loads(path.read_text(encoding="utf-8"))
    for source, expected in old["source_hashes"].items():
        actual = hashlib.sha256(
            (ROOT / "data/raw" / f"{source}-extract.json").read_bytes()
        ).hexdigest()
        if actual != expected:
            raise ValueError(f"Snapshot istituzionale cambiato: {source}")
    links = old["links"]
    candidates = sorted(
        {
            link["candidate_uri"].rsplit("/", 1)[-1]
            for link in links
            if link["status"] == "confirmed"
        }
    )
    if not candidates or any(
        not re.fullmatch(r"Q[1-9][0-9]*", item) for item in candidates
    ):
        raise ValueError("Candidati Wikidata assenti o non validi")
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": os.getenv(
                "KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato"
            ),
            "Accept": "application/json",
        }
    )
    entities = {}
    checked_at = {}
    for batch in chunks(candidates, 40):
        entities.update(_fetch(session, batch, "claims"))
        cache = _cache_path(batch, "claims")
        timestamp = (
            datetime.fromtimestamp(cache.stat().st_mtime, timezone.utc).isoformat()
            if cache.exists()
            else datetime.now(timezone.utc).isoformat()
        )
        checked_at.update({qid: timestamp for qid in batch})
        print(f"Wikidata API: {len(entities)}/{len(candidates)} entità", flush=True)
    if set(candidates) != set(entities) or any(
        "missing" in value for value in entities.values()
    ):
        raise ValueError("Entità mancanti: snapshot precedente conservato")
    now = datetime.now(timezone.utc).isoformat()
    valid = set()
    rechecked = 0
    for link in links:
        if link["status"] != "confirmed":
            continue
        rechecked += 1
        qid = link["candidate_uri"].rsplit("/", 1)[-1]
        entity = entities[qid]
        prop = "P1341" if link["source"] == "camera" else "P2549"
        ids = {str(value) for value in _values(entity, prop) if isinstance(value, str)}
        birth_values = _values(entity, "P569")
        exact_dates = [
            value["time"][1:11]
            for value in birth_values
            if isinstance(value, dict)
            and value.get("precision") == 11
            and value.get("time", "").startswith("+")
            and value.get(
                "calendarmodel", "http://www.wikidata.org/entity/Q1985727"
            ).endswith("/Q1985727")
        ]
        if (
            link["source_id"] not in ids
            or not birth_values
            or len(exact_dates) != len(birth_values)
            or set(exact_dates) != {link["source_birth"]}
        ):
            link["status"] = "ambiguous"
            link["criterion"] += "; ricontrollo API non univoco"
        else:
            valid.add(qid)
        link["checked_at"] = checked_at[qid]
    triples, values = set(), set()
    for qid in valid:
        for prop in ("P106", "P69", "P512"):
            for value in _values(entities[qid], prop):
                target = value.get("id", "") if isinstance(value, dict) else ""
                if re.fullmatch(r"Q[1-9][0-9]*", target):
                    triples.add((qid, prop, target))
                    values.add(target)
    labels = {}
    for batch in chunks(sorted(values), 40):
        for qid, entity in _fetch(session, batch, "labels").items():
            label = entity.get("labels", {}).get("it")
            if isinstance(label, dict):
                label = label.get("value")
            if isinstance(label, str):
                labels[qid] = label
        print(f"Wikidata API: {len(labels)} etichette italiane", flush=True)
    statements = []
    for person, prop, target in sorted(triples):
        row = {
            "person": {"value": ENTITY + person},
            "property": {"value": DIRECT + prop},
            "value": {"value": ENTITY + target},
        }
        if target in labels:
            row["label"] = {"value": labels[target]}
        statements.append(row)
    payload = {
        "timestamp": now,
        "source_hashes": old["source_hashes"],
        "links": links,
        "statements": statements,
        "problems": [],
        "biography_source": API,
        "biography_criterion": "dichiarazioni truthy: rango preferito, altrimenti normale; escluse deprecated",
    }
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    report = {
        "timestamp": now,
        "status": "ok",
        "endpoint": API,
        "source": "wbgetentities",
        "checked": rechecked,
        "count_sources": len({(x["source"], x["source_uri"]) for x in links}),
        "confirmed": sum(x["status"] == "confirmed" for x in links),
        "ambiguous": sum(x["status"] == "ambiguous" for x in links),
        "unmatched": sum(x["status"] == "unmatched" for x in links),
        "statements": len(statements),
        "problems": [],
        "sha256": hashlib.sha256(raw).hexdigest(),
        "note": "Acquisizione completata per gli identificativi già verificati; gli altri non sono stati ricercati nuovamente. L'assenza di valore non prova assenza della caratteristica.",
    }
    previous = ROOT / "data/raw/wikidata-enrichment.before-api.json"
    if not previous.exists():
        previous.write_bytes(path.read_bytes())
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(raw)
    temporary.replace(path)
    (ROOT / "reports/generated/wikidata-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    ref = ROOT / "data/reference"
    ref.mkdir(parents=True, exist_ok=True)
    with (ref / "wikidata-links.generated.csv").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(links[0]))
        writer.writeheader()
        writer.writerows(links)
    return report


if __name__ == "__main__":
    try:
        result = acquire()
        print(
            "Wikidata API",
            result["status"],
            result["confirmed"],
            "identità",
            result["statements"],
            "relazioni",
        )
    except (OSError, requests.RequestException, ValueError, KeyError) as exc:
        print(
            "Wikidata API: acquisizione incompleta; snapshot precedente conservato:",
            exc,
        )
        (ROOT / "reports/generated/wikidata-api-attempt.json").write_text(
            json.dumps(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "status": "error",
                    "source": API,
                    "error": str(exc),
                    "snapshot_preserved": True,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        raise SystemExit(1)
