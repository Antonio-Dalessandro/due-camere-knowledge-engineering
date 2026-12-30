"""Collega anagrafiche istituzionali a Wikidata tramite identificativi e data di nascita."""

import csv
import hashlib
import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timezone

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .core import ROOT, parse_date

ENDPOINT = "https://query.wikidata.org/sparql"
PREFIXES = """PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
"""


def _get_session():
    session = requests.Session()
    retry = Retry(
        total=0,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        respect_retry_after_header=True,
        allowed_methods=["GET"],
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers.update(
        {
            "Accept": "application/sparql-results+json",
            "User-Agent": os.getenv(
                "KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato"
            ),
        }
    )
    return session


def _run(session, query):
    key = hashlib.sha256(query.encode("utf-8")).hexdigest()
    cache = ROOT / "data/raw/wikidata-cache" / (key + ".json")
    if cache.exists():
        session._ke_cache_hit = True
        session._ke_checked_at = datetime.fromtimestamp(
            cache.stat().st_mtime, timezone.utc
        ).isoformat()
        return json.loads(cache.read_text(encoding="utf-8"))
    session._ke_cache_hit = False
    response = session.get(
        ENDPOINT,
        params={"query": PREFIXES + query, "format": "json"},
        timeout=int(os.getenv("KE_TIMEOUT", "25")),
    )
    response.raise_for_status()
    result = response.json()["results"]["bindings"]
    cache.parent.mkdir(parents=True, exist_ok=True)
    temporary = cache.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    temporary.replace(cache)
    session._ke_checked_at = datetime.fromtimestamp(
        cache.stat().st_mtime, timezone.utc
    ).isoformat()
    return result


def chunks(items, size=50):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _source_people(source):
    path = ROOT / "data/raw" / (source + "-extract.json")
    rows = json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]
    people = {}
    for row in rows:
        source_uri = row["person"]["value"]
        token = source_uri.rsplit("/", 1)[-1]
        code = token[1:] if source == "camera" and token.startswith("p") else token
        if not re.fullmatch(r"r?[0-9]+", code):
            continue
        birth = row.get("birth", {}).get("value", "")
        prior = people.setdefault(source_uri, {"id": code, "births": set()})
        if birth:
            prior["births"].add(birth)
    return people


def acquire_wikidata(limit=None):
    """Interroga entrambi gli identificativi; ogni snapshot è pubblicato solo a fine acquisizione."""
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "error",
        "endpoint": ENDPOINT,
    }
    try:
        source_people = {
            source: _source_people(source) for source in ("camera", "senato")
        }
        session = _get_session()
        found = defaultdict(list)
        checked = set()
        checked_at = {}
        problems = []
        for source, prop in [("camera", "P1341"), ("senato", "P2549")]:
            codes = sorted({row["id"] for row in source_people[source].values()})
            if limit is not None:
                codes = codes[:limit]
            for batch in chunks(codes, 10):
                values = " ".join(json.dumps(code) for code in batch)
                query = (
                    "SELECT ?id ?person ?birth WHERE { VALUES ?id { " + values + " } "
                    "?person wdt:"
                    + prop
                    + " ?id . OPTIONAL { ?person wdt:P569 ?birth } } ORDER BY ?id ?person ?birth"
                )
                try:
                    rows = _run(session, query)
                except (requests.RequestException, ValueError, KeyError) as exc:
                    problems.append(f"{source}: {type(exc).__name__}: {exc}")
                    break
                checked.update((source, code) for code in batch)
                for code in batch:
                    checked_at[(source, code)] = getattr(
                        session, "_ke_checked_at", report["timestamp"]
                    )
                for row in rows:
                    found[(source, row["id"]["value"])].append(row)
                print(
                    f"Wikidata {source}: {len(checked)} identificativi verificati",
                    flush=True,
                )
                if not session._ke_cache_hit:
                    time.sleep(0.5)
        links, usable = [], set()
        for source, people in source_people.items():
            for source_uri, person in sorted(people.items()):
                candidates = found[(source, person["id"])]
                if (source, person["id"]) not in checked:
                    continue
                by_uri = defaultdict(set)
                for row in candidates:
                    candidate = row["person"]["value"]
                    if row.get("birth"):
                        by_uri[candidate].add(row["birth"]["value"][:10])
                    else:
                        by_uri[candidate]
                local_births = {
                    str(parse_date(value))
                    for value in person["births"]
                    if parse_date(value)
                }
                confirmed = []
                if len(local_births) == 1:
                    birth = next(iter(local_births))
                    confirmed = [
                        uri for uri, dates in by_uri.items() if dates == {birth}
                    ]
                # Identificatore duplicato o date discordanti richiedono revisione umana.
                selected = confirmed[0] if len(by_uri) == len(confirmed) == 1 else None
                status = (
                    "confirmed"
                    if selected
                    else ("ambiguous" if by_uri else "unmatched")
                )
                for candidate in sorted(by_uri) or [""]:
                    match = candidate == selected
                    if match:
                        usable.add(candidate)
                    links.append(
                        {
                            "source": source,
                            "source_uri": source_uri,
                            "candidate_uri": candidate,
                            "status": "confirmed" if match else status,
                            "source_id": person["id"],
                            "source_birth": "|".join(sorted(local_births)),
                            "candidate_birth": "|".join(
                                sorted(by_uri.get(candidate, set()))
                            ),
                            "criterion": ("P1341" if source == "camera" else "P2549")
                            + " + P569",
                            "checked_at": checked_at[(source, person["id"])],
                        }
                    )
        statements = []
        # I lotti seguono l'ordine degli identificativi istituzionali: crescere lo
        # snapshot non cambia i lotti già acquisiti e permette di riprendere la cache.
        for source in ("camera", "senato"):
            linked = [
                link
                for link in links
                if link["source"] == source and link["status"] == "confirmed"
            ]
            linked.sort(key=lambda link: link["source_id"])
            for link_batch in chunks(linked, 20):
                batch = sorted({link["candidate_uri"] for link in link_batch})
                terms = " ".join("<" + value + ">" for value in batch)
                query = (
                    "SELECT ?person ?property ?value ?label WHERE { VALUES ?person { "
                    + terms
                    + " } "
                    "VALUES ?property { wdt:P106 wdt:P69 wdt:P512 } ?person ?property ?value . "
                    'OPTIONAL { ?value rdfs:label ?label FILTER(LANG(?label) = "it") } } '
                    "ORDER BY ?person ?property ?value"
                )
                try:
                    statements.extend(_run(session, query))
                except (requests.RequestException, ValueError, KeyError) as exc:
                    problems.append(f"biografia {source}: {type(exc).__name__}: {exc}")
                    break
                print(f"Wikidata: {len(statements)} relazioni biografiche", flush=True)
                if not session._ke_cache_hit:
                    time.sleep(0.5)
        if not links:
            raise ValueError("Nessun identificativo verificato")
        source_hashes = {
            source: hashlib.sha256(
                (ROOT / "data/raw" / f"{source}-extract.json").read_bytes()
            ).hexdigest()
            for source in ("camera", "senato")
        }
        snapshot_path = ROOT / "data/raw/wikidata-enrichment.json"
        previous_report_path = ROOT / "reports/generated/wikidata-report.json"
        if snapshot_path.exists() and previous_report_path.exists():
            previous_report = json.loads(
                previous_report_path.read_text(encoding="utf-8")
            )
            previous = json.loads(snapshot_path.read_text(encoding="utf-8"))
            # Un nuovo tentativo parziale non fa perdere risultati già acquisiti dalle stesse fonti.
            if previous.get("source_hashes") == source_hashes:
                existing = {
                    json.dumps(row, sort_keys=True, ensure_ascii=False)
                    for row in statements
                }
                valid_people = {
                    link["candidate_uri"]
                    for link in links
                    if link["status"] == "confirmed"
                }
                for row in previous["statements"]:
                    key = json.dumps(row, sort_keys=True, ensure_ascii=False)
                    if row["person"]["value"] in valid_people and key not in existing:
                        statements.append(row)
                        existing.add(key)
        payload = {
            "timestamp": report["timestamp"],
            "source_hashes": source_hashes,
            "links": links,
            "statements": statements,
            "problems": problems,
        }
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        complete = not problems and len(checked) == sum(
            map(len, source_people.values())
        )
        report.update(
            status="ok" if complete else "partial",
            problems=problems,
            checked=len(checked),
            count_sources=sum(map(len, source_people.values())),
            confirmed=sum(link["status"] == "confirmed" for link in links),
            unmatched=sum(link["status"] == "unmatched" for link in links),
            ambiguous=sum(link["status"] == "ambiguous" for link in links),
            statements=len(statements),
            sha256=hashlib.sha256(raw).hexdigest(),
        )
        if snapshot_path.exists() and previous_report_path.exists():
            previous_report = json.loads(
                previous_report_path.read_text(encoding="utf-8")
            )
            if previous_report.get("status") in ("ok", "partial") and (
                report["confirmed"] < previous_report.get("confirmed", 0)
                or report["statements"] < previous_report.get("statements", 0)
            ):
                report["snapshot_preserved"] = True
                raise ValueError(
                    "Il nuovo tentativo ridurrebbe la copertura; snapshot precedente conservato"
                )
        folder = ROOT / "data/raw"
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / "wikidata-enrichment.tmp"
        temporary.write_bytes(raw)
        temporary.replace(snapshot_path)
        ref = ROOT / "data/reference"
        ref.mkdir(parents=True, exist_ok=True)
        with (ref / "wikidata-links.generated.csv").open(
            "w", encoding="utf-8", newline=""
        ) as stream:
            writer = csv.DictWriter(stream, fieldnames=list(links[0]))
            writer.writeheader()
            writer.writerows(links)
    except (OSError, requests.RequestException, ValueError, KeyError) as exc:
        report["error"] = str(exc)
    dest = ROOT / "reports/generated"
    dest.mkdir(parents=True, exist_ok=True)
    report_file = (
        "wikidata-attempt.json"
        if report.get("error") and (dest / "wikidata-report.json").exists()
        else "wikidata-report.json"
    )
    (dest / report_file).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
