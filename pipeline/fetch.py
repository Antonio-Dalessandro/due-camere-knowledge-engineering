"""Acquisizione limitata e tracciabile delle query di ricognizione ufficiali."""

import hashlib, json, os
from datetime import datetime, timezone
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from .core import ROOT

ENDPOINTS = {
    "camera": "https://dati.camera.it/sparql",
    "senato": "https://dati.senato.it/sparql",
}


def discover(source, timeout=30):
    query = (ROOT / "queries/discovery" / f"{source}.rq").read_text(encoding="utf-8")
    endpoint = os.getenv("KE_" + source.upper() + "_ENDPOINT", ENDPOINTS[source])
    agent = os.getenv("KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato")
    session = requests.Session()
    retry = Retry(
        total=2,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        respect_retry_after_header=True,
        allowed_methods=["GET"],
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    report = {
        "source": source,
        "url": endpoint,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "query": query,
        "status": "error",
    }
    try:
        response = session.get(
            endpoint,
            params={"query": query, "format": "application/sparql-results+json"},
            headers={"Accept": "application/sparql-results+json", "User-Agent": agent},
            timeout=timeout,
        )
        report["http_status"] = response.status_code
        response.raise_for_status()
        result = response.json()
        rows = result["results"]["bindings"]
        report.update(
            status="ok",
            count=len(rows),
            sha256=hashlib.sha256(response.content).hexdigest(),
        )
        # Un esito vuoto non sostituisce una precedente acquisizione utile.
        if rows:
            folder = ROOT / "data/raw"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{source}-discovery.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    except (requests.RequestException, ValueError, KeyError) as exc:
        report["error"] = str(exc)
    folder = ROOT / "reports/generated"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{source}-discovery-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def extract(source, page_size=100, timeout=40, kind=""):
    """Pagine deterministiche; uno snapshot precedente sopravvive a errori o pagine vuote iniziali."""
    from datetime import datetime, timezone

    query = (ROOT / "queries/extract" / f"{source}{kind}.rq").read_text(
        encoding="utf-8"
    )
    suffix = {"_groups": "-groups", "_geography": "-geography", "": "-extract"}[kind]
    endpoint = os.getenv("KE_" + source.upper() + "_ENDPOINT", ENDPOINTS[source])
    agent = os.getenv("KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato")
    session = requests.Session()
    retry = Retry(
        total=2,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        respect_retry_after_header=True,
        allowed_methods=["GET"],
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    rows = []
    seen = set()
    pages = []
    report = {
        "source": source,
        "url": endpoint,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "query": query,
        "status": "error",
        "page_size": page_size,
    }
    try:
        for offset in range(0, 10000, page_size):
            q = query + f" LIMIT {page_size} OFFSET {offset}"
            response = session.get(
                endpoint,
                params={"query": q, "format": "application/sparql-results+json"},
                headers={
                    "Accept": "application/sparql-results+json",
                    "User-Agent": agent,
                },
                timeout=timeout,
            )
            response.raise_for_status()
            page = response.json()["results"]["bindings"]
            pages.append(
                {
                    "offset": offset,
                    "rows": len(page),
                    "sha256": hashlib.sha256(response.content).hexdigest(),
                }
            )
            for row in page:
                fingerprint = json.dumps(row, sort_keys=True, ensure_ascii=False)
                if fingerprint not in seen:
                    rows.append(row)
                    seen.add(fingerprint)
            if len(page) < page_size:
                break
        else:
            raise ValueError("Limite massimo di paginazione raggiunto")
        if not rows:
            raise ValueError("Risposta senza risultati: conservato snapshot precedente")
        payload = {"head": {"vars": list(rows[0])}, "results": {"bindings": rows}}
        encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        folder = ROOT / "data/raw"
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f"{source}{suffix}.tmp"
        tmp.write_bytes(encoded)
        tmp.replace(folder / f"{source}{suffix}.json")
        report.update(
            status="ok",
            count=len(rows),
            pages=pages,
            sha256=hashlib.sha256(encoded).hexdigest(),
        )
    except (requests.RequestException, ValueError, KeyError) as exc:
        report["error"] = str(exc)
    folder = ROOT / "reports/generated"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{source}{suffix}-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def fetch_iter():
    """Primi 20 iter multiramo nelle prime 1000 righe ordinate; campione non rappresentativo."""
    from collections import defaultdict
    import csv, io

    base = (ROOT / "queries/discovery/iter_senato.rq").read_text(encoding="utf-8")
    endpoint = os.getenv("KE_SENATO_ENDPOINT", ENDPOINTS["senato"])
    report = {
        "source": "senato-iter",
        "url": endpoint,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "query_discovery": base,
        "status": "error",
    }
    try:
        session = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            respect_retry_after_header=True,
            allowed_methods=["GET"],
        )
        session.mount("https://", HTTPAdapter(max_retries=retry))
        headers = {
            "Accept": "application/sparql-results+json",
            "User-Agent": os.getenv(
                "KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato"
            ),
        }
        response = session.get(
            endpoint,
            params={"query": base, "format": "application/sparql-results+json"},
            headers=headers,
            timeout=40,
        )
        response.raise_for_status()
        found = response.json()["results"]["bindings"]
        if not found:
            raise ValueError("Nessuna fase nella ricognizione")
        candidates = defaultdict(set)
        for row in found:
            candidates[row["idDdl"]["value"]].add(row["ramo"]["value"])
        # L'ultimo procedimento potrebbe essere tagliato dal LIMIT.
        last = found[-1]["idDdl"]["value"] if len(found) == 1000 else None
        chosen = [
            i
            for i, branches in candidates.items()
            if branches.issuperset({"C", "S"}) and i != last
        ][:20]
        if not chosen or any(not x.isdigit() for x in chosen):
            raise ValueError("Nessun identificativo multiramo sicuro")
        q = base.replace(
            "} ORDER BY ?idDdl ?ordine ?fase LIMIT 1000",
            " FILTER(?idDdl IN ("
            + ",".join(chosen)
            + "))\n} ORDER BY ?idDdl ?ordine ?fase",
        )
        response = session.get(
            endpoint,
            params={"query": q, "format": "application/sparql-results+json"},
            headers=headers,
            timeout=40,
        )
        report["http_status"] = response.status_code
        response.raise_for_status()
        result = response.json()
        rows = result["results"]["bindings"]
        verified = defaultdict(set)
        for row in rows:
            verified[row["idDdl"]["value"]].add(row["ramo"]["value"])
        if any(not verified[x].issuperset({"C", "S"}) for x in chosen):
            raise ValueError(
                "La verifica delle fasi non copre entrambi i rami per tutti i selezionati"
            )
        raw = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
        folder = ROOT / "data/raw"
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / "senato-iter-reviewed.tmp"
        tmp.write_bytes(raw)
        tmp.replace(folder / "senato-iter-reviewed.json")
        (folder / "senato-iter-discovery.json").write_text(
            json.dumps({"results": {"bindings": found}}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["idDdl", "rami_osservati", "stato", "criterio"])
        for ident, branches in candidates.items():
            status = (
                "selezionato"
                if ident in chosen
                else ("escluso_limite" if ident == last else "non_selezionato")
            )
            writer.writerow(
                [
                    ident,
                    ",".join(sorted(branches)),
                    status,
                    "ordinamento idDdl e progrIter; presenza C e S nelle prime 1000 fasi",
                ]
            )
        folder = ROOT / "data/reference"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "iter-candidates.generated.csv").write_text(
            output.getvalue(), encoding="utf-8", newline=""
        )
        report.update(
            status="ok",
            count=len(rows),
            chosen=chosen,
            discovery_rows=len(found),
            discovery_candidates=len(candidates),
            sha256=hashlib.sha256(raw).hexdigest(),
            query_selected=q,
        )
    except (requests.RequestException, ValueError, KeyError) as exc:
        report["error"] = str(exc)
    folder = ROOT / "reports/generated"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "senato-iter-reviewed-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def discover_wikidata_links():
    """Collegamenti dichiarati dalla Camera: candidati da revisionare, non identità confermate."""
    import csv, io

    query = (ROOT / "queries/discovery/camera_wikidata.rq").read_text(encoding="utf-8")
    endpoint = os.getenv("KE_CAMERA_ENDPOINT", ENDPOINTS["camera"])
    report = {
        "source": "camera-wikidata-candidates",
        "url": endpoint,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "query": query,
        "status": "error",
    }
    try:
        response = requests.get(
            endpoint,
            params={"query": query, "format": "application/sparql-results+json"},
            headers={
                "Accept": "application/sparql-results+json",
                "User-Agent": os.getenv(
                    "KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato"
                ),
            },
            timeout=40,
        )
        report["http_status"] = response.status_code
        response.raise_for_status()
        result = response.json()
        rows = result["results"]["bindings"]
        if not rows:
            raise ValueError("Nessun candidato: file precedente conservato")
        folder = ROOT / "data/raw"
        folder.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
        (folder / "camera-wikidata-candidates.json").write_bytes(raw)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            ["source_uri", "candidate_uri", "status", "evidence", "criterion", "date"]
        )
        for row in rows:
            writer.writerow(
                [
                    row["person"]["value"],
                    row["same"]["value"],
                    "ambiguous",
                    "owl:sameAs dichiarato dalla Camera; controverifica Wikidata non eseguita",
                    "revisione necessaria",
                    report["timestamp"],
                ]
            )
        folder = ROOT / "data/reference"
        folder.mkdir(parents=True, exist_ok=True)
        # Il file prodotto non deve sovrascrivere una tabella che il gruppo abbia revisionato.
        (folder / "camera-wikidata-candidates.generated.csv").write_text(
            output.getvalue(), encoding="utf-8", newline=""
        )
        report.update(
            status="ok", count=len(rows), sha256=hashlib.sha256(raw).hexdigest()
        )
    except (requests.RequestException, ValueError, KeyError) as exc:
        report["error"] = str(exc)
    folder = ROOT / "reports/generated"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "camera-wikidata-candidates-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def extract_senate_group_labels():
    """Denominazioni storiche dei gruppi effettivamente presenti nello snapshot Senato."""
    from rdflib import URIRef

    report = {
        "source": "senato-group-labels",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "error",
    }
    try:
        data = json.loads(
            (ROOT / "data/raw/senato-groups.json").read_text(encoding="utf-8")
        )
        groups = sorted({row["group"]["value"] for row in data["results"]["bindings"]})
        if any(
            not x.startswith("http://dati.senato.it/gruppo/")
            or not x.rsplit("/", 1)[-1].isdigit()
            for x in groups
        ):
            raise ValueError("Identificatore di gruppo inatteso")
        query = (
            (ROOT / "queries/extract/senato_group_labels.rq")
            .read_text(encoding="utf-8")
            .replace("__GROUPS__", ",".join(URIRef(x).n3() for x in groups))
        )
        endpoint = os.getenv("KE_SENATO_ENDPOINT", ENDPOINTS["senato"])
        response = requests.get(
            endpoint,
            params={"query": query, "format": "application/sparql-results+json"},
            headers={
                "Accept": "application/sparql-results+json",
                "User-Agent": os.getenv(
                    "KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato"
                ),
            },
            timeout=40,
        )
        response.raise_for_status()
        result = response.json()
        rows = result["results"]["bindings"]
        if not rows:
            raise ValueError("Nessuna denominazione: snapshot precedente conservato")
        raw = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
        folder = ROOT / "data/raw"
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / "senato-group-labels.tmp"
        tmp.write_bytes(raw)
        tmp.replace(folder / "senato-group-labels.json")
        report.update(
            status="ok",
            count=len(rows),
            sha256=hashlib.sha256(raw).hexdigest(),
            query=query,
            url=endpoint,
        )
    except (OSError, requests.RequestException, ValueError, KeyError) as exc:
        report["error"] = str(exc)
    folder = ROOT / "reports/generated"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "senato-group-labels-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def extract_senate_votes():
    """Acquisisce i voti collegati tramite osr:relativoA alle letture senatoriali campionate."""
    from rdflib import URIRef

    report = {
        "source": "senato-votes",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "error",
    }
    try:
        data = json.loads(
            (ROOT / "data/raw/senato-iter-reviewed.json").read_text(encoding="utf-8")
        )
        readings = sorted(
            {
                row["fase"]["value"]
                for row in data["results"]["bindings"]
                if row["ramo"]["value"] == "S"
            }
        )
        if any(
            not x.startswith("http://dati.senato.it/ddl/")
            or not x.rsplit("/", 1)[-1].isdigit()
            for x in readings
        ):
            raise ValueError("Identificatore di lettura inatteso")
        query = (
            (ROOT / "queries/extract/senato_votes.rq")
            .read_text(encoding="utf-8")
            .replace("__READINGS__", ",".join(URIRef(x).n3() for x in readings))
        )
        endpoint = os.getenv("KE_SENATO_ENDPOINT", ENDPOINTS["senato"])
        response = requests.get(
            endpoint,
            params={"query": query, "format": "application/sparql-results+json"},
            headers={
                "Accept": "application/sparql-results+json",
                "User-Agent": os.getenv(
                    "KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato"
                ),
            },
            timeout=40,
        )
        response.raise_for_status()
        result = response.json()
        rows = result["results"]["bindings"]
        if not rows:
            raise ValueError("Nessuna votazione: snapshot precedente conservato")
        raw = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
        folder = ROOT / "data/raw"
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / "senato-votes.tmp"
        tmp.write_bytes(raw)
        tmp.replace(folder / "senato-votes.json")
        report.update(
            status="ok",
            count=len(rows),
            sha256=hashlib.sha256(raw).hexdigest(),
            query=query,
            url=endpoint,
        )
    except (OSError, requests.RequestException, ValueError, KeyError) as exc:
        report["error"] = str(exc)
    folder = ROOT / "reports/generated"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "senato-votes-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def extract_reading_types():
    """Verifica se la data iniziale è presentazione o trasmissione."""
    from rdflib import URIRef

    report = {
        "source": "senato-reading-types",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "error",
    }
    try:
        data = json.loads(
            (ROOT / "data/raw/senato-iter-reviewed.json").read_text(encoding="utf-8")
        )
        readings = sorted({row["fase"]["value"] for row in data["results"]["bindings"]})
        if any(
            not x.startswith("http://dati.senato.it/ddl/")
            or not x.rsplit("/", 1)[-1].isdigit()
            for x in readings
        ):
            raise ValueError("Identificatore di lettura inatteso")
        endpoint = os.getenv("KE_SENATO_ENDPOINT", ENDPOINTS["senato"])
        rows = []
        queries = []
        template = (ROOT / "queries/extract/senato_reading_types.rq").read_text(
            encoding="utf-8"
        )
        for start in range(0, len(readings), 8):
            batch = readings[start : start + 8]
            query = template.replace(
                "__READINGS__", ",".join(URIRef(x).n3() for x in batch)
            )
            queries.append(query)
            response = requests.get(
                endpoint,
                params={"query": query, "format": "application/sparql-results+json"},
                headers={
                    "Accept": "application/sparql-results+json",
                    "User-Agent": os.getenv(
                        "KE_USER_AGENT", "DueCamereKE/1.0; contatto non configurato"
                    ),
                },
                timeout=40,
            )
            response.raise_for_status()
            rows.extend(response.json()["results"]["bindings"])
        if not rows:
            raise ValueError("Nessuna data tipizzata: snapshot precedente conservato")
        raw = json.dumps(
            {"results": {"bindings": rows}}, ensure_ascii=False, indent=2
        ).encode("utf-8")
        folder = ROOT / "data/raw"
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / "senato-reading-types.tmp"
        tmp.write_bytes(raw)
        tmp.replace(folder / "senato-reading-types.json")
        report.update(
            status="ok",
            count=len(rows),
            sha256=hashlib.sha256(raw).hexdigest(),
            queries=queries,
            url=endpoint,
        )
    except (OSError, requests.RequestException, ValueError, KeyError) as exc:
        report["error"] = str(exc)
    folder = ROOT / "reports/generated"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "senato-reading-types-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
