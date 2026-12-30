"""Confronta i voti collegati con le schede pubbliche della Camera."""

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

import requests
from rdflib import URIRef

from .core import KE, ROOT, read_graph, uri


class TextCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def parse_vote_page(html, identifier):
    marker = html.find('id="tabellaVotazioneFinale"')
    end = html.find('id="containerMFC"', marker)
    if marker < 0 or end < 0:
        raise ValueError("Riepilogo tabellare non individuato")
    labels = re.findall(r'<p\s+class="label"\s*>([^<]*)</p>', html[marker:end], re.I)
    values = {}
    for label, value in zip(labels[::2], labels[1::2]):
        key, value = label.strip().upper(), value.strip()
        if key in values or not value.isdigit():
            raise ValueError("Riepilogo ambiguo")
        values[key] = int(value)
    counts = [values[key] for key in ("FAVOREVOLI", "CONTRARI", "ASTENUTI")]
    header = TextCollector()
    header.feed(html[:marker])
    text = " ".join(header.parts)
    date_match = re.search(r"\bdel\s+(\d{1,2})/(\d{1,2})/(\d{4})\b", text, re.I)
    ident_match = re.fullmatch(r"([0-9]+)(?:-([A-Z]))?", identifier)
    if not date_match or not ident_match or "votazione finale" not in text.casefold():
        raise ValueError("Data, atto o tipo di votazione non riconosciuti")
    number, suffix = ident_match.groups()
    pattern = (
        r"(?<!\d)0*"
        + re.escape(number)
        + ("-" + suffix if suffix else "")
        + r"(?![\w-])"
    )
    heading = re.search(r"<h3\b[^>]*>(.*?)</h3>", html[:marker], re.I | re.S)
    heading_text = TextCollector()
    if heading:
        heading_text.feed(heading.group(1))
    if not heading or not re.search(pattern, " ".join(heading_text.parts), re.I):
        raise ValueError("Identificativo dell'atto non trovato nella scheda")
    day, month, year = (int(x) for x in date_match.groups())
    return {"date": f"{year:04d}-{month:02d}-{day:02d}", "counts": counts}


def verify():
    report_path = ROOT / "reports/generated/camera-votes-quality.json"
    matches = json.loads(report_path.read_text(encoding="utf-8"))["matches"]
    graph, _ = read_graph("real")
    folder = ROOT / "data/raw/camera-vote-pages"
    folder.mkdir(parents=True, exist_ok=True)
    checked = []
    for item in matches:
        vote = uri("vote-camera", item["vote"])
        page = graph.value(vote, KE.officialVotePage)
        if not isinstance(page, URIRef):
            checked.append(
                {
                    **item,
                    "status": "unavailable",
                    "error": "pagina ufficiale non indicata",
                }
            )
            continue
        url = urlsplit(str(page))
        if url.hostname != "documenti.camera.it" or url.scheme not in ("http", "https"):
            raise ValueError("Indirizzo della scheda non riconosciuto")
        https = urlunsplit(("https", url.netloc, url.path, url.query, ""))
        entry = {**item, "page": https, "status": "error"}
        try:
            response = requests.get(
                https,
                headers={"User-Agent": "DueCamereKE/1.0 (ricerca accademica)"},
                timeout=30,
            )
            response.raise_for_status()
            source = response.content
            path = folder / (hashlib.sha256(https.encode()).hexdigest() + ".html")
            path.write_bytes(source)
            act_id = item["act"].rsplit("ac18_", 1)[-1]
            page_data = parse_vote_page(response.text, act_id)
            entry.update(
                {
                    "page_sha256": hashlib.sha256(source).hexdigest(),
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "page_values": page_data,
                }
            )
            entry["status"] = (
                "ok"
                if page_data["date"] == item["date"]
                and page_data["counts"] == item["counts"]
                else "mismatch"
            )
            time.sleep(0.5)
        except (requests.RequestException, ValueError, KeyError) as exc:
            entry["error"] = str(exc)
        checked.append(entry)
        print(
            f"Schede voto Camera: {len(checked)}/{len(matches)}, {entry['status']}",
            flush=True,
        )
    result = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source": "schede ufficiali Camera",
        "source_report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "snapshot_sha256": hashlib.sha256(
            (ROOT / "data/processed/real.trig").read_bytes()
        ).hexdigest(),
        "count": len(checked),
        "ok": sum(x["status"] == "ok" for x in checked),
        "results": checked,
    }
    (ROOT / "reports/generated/camera-vote-pages.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    result = verify()
    raise SystemExit(0 if result["count"] and result["ok"] == result["count"] else 1)
