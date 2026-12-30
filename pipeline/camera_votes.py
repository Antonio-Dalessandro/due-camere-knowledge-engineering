"""Collega votazioni finali della Camera alle letture con riscontri indipendenti."""

import hashlib
import json
import re
import zipfile
from collections import defaultdict

from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import DCTERMS, XSD

from .core import ID, KE, ROOT, parse_date, uri

OCD = Namespace("http://dati.camera.it/ocd/")
DC = Namespace("http://purl.org/dc/elements/1.1/")
FILES = {
    "atto-18": "a7ee5e4de1c91a1e0522530229d0a8881c7feabef77e870e82c96842082839bc",
    "votazione": "27f5389fa3b30462c5dd2dcc547999b665e77c82c276c00dcf209173864b444d",
}


def _verified_archive(name):
    path = ROOT / "data/raw" / f"camera-dump-{name}.zip"
    if hashlib.sha256(path.read_bytes()).hexdigest() != FILES[name]:
        raise ValueError(f"Archivio Camera alterato: {path.name}")
    return zipfile.ZipFile(path)


def _read_subjects(archive, subjects):
    subjects = {f"<{subject}>".encode() for subject in subjects}
    lines = []
    with archive.open(archive.namelist()[0]) as stream:
        for line in stream:
            if line.split(b"\t", 1)[0] in subjects:
                lines.append(line)
    result = Graph()
    if lines:
        result.parse(data=b"".join(lines).decode("utf-8"), format="nt")
    return result


def _source_graphs(acts):
    with _verified_archive("atto-18") as archive:
        act_graph = _read_subjects(archive, acts)
    candidates = set()
    with _verified_archive("votazione") as archive:
        with archive.open(archive.namelist()[0]) as stream:
            for line in stream:
                if b"<http://dati.camera.it/ocd/rif_attoCamera>" not in line:
                    continue
                parts = line.split(b"\t", 2)
                if len(parts) != 3:
                    continue
                target = parts[2].split(b">", 1)[0].lstrip(b"<").decode("utf-8")
                if target in acts:
                    candidates.add(parts[0].decode()[1:-1])
        vote_graph = _read_subjects(archive, candidates)
    return act_graph, vote_graph


def add_camera_votes(graph, act_graph=None, vote_graph=None, write_report=True):
    by_act = defaultdict(set)
    identifiers = {}
    for reading in graph.subjects(KE.inChamber, ID.camera):
        if (reading, RDF.type, KE.Reading) not in graph:
            continue
        values = {str(value) for value in graph.objects(reading, KE.officialIdentifier)}
        if len(values) != 1:
            continue
        match = re.fullmatch(r"C ([0-9]+(?:-[A-Z])?)", next(iter(values)))
        if not match:
            continue
        act = URIRef("http://dati.camera.it/ocd/attocamera.rdf/ac18_" + match[1])
        by_act[act].add(reading)
        identifiers[act] = match[1]
    if act_graph is None or vote_graph is None:
        paths = [ROOT / "data/raw" / f"camera-dump-{name}.zip" for name in FILES]
        if not any(path.exists() for path in paths):
            return {"status": "not_available", "matched_readings": 0}
        if not all(path.exists() for path in paths):
            raise ValueError("Archivi Camera di atti e votazioni incompleti")
        act_graph, vote_graph = _source_graphs({str(act) for act in by_act})

    found = defaultdict(list)
    verified_acts = set()
    for act, readings in by_act.items():
        ids = {str(x) for x in act_graph.objects(act, DC.identifier)}
        if (act, RDF.type, OCD.atto) not in act_graph or ids != {identifiers[act]}:
            continue
        verified_acts.add(act)
        for reading in readings:
            graph.add((reading, KE.cameraActSource, act))
        for vote in vote_graph.subjects(OCD.rif_attoCamera, act):
            if set(vote_graph.objects(vote, OCD.rif_attoCamera)) != {act}:
                continue
            if {str(v) for v in vote_graph.objects(vote, OCD.votazioneFinale)} != {"1"}:
                continue
            dates = {parse_date(v) for v in vote_graph.objects(vote, DC.date)}
            if len(dates) != 1 or None in dates:
                continue
            vote_date = next(iter(dates))
            counts = []
            for prop in (OCD.favorevoli, OCD.contrari, OCD.astenuti):
                values = {str(v) for v in vote_graph.objects(vote, prop)}
                if len(values) != 1 or not next(iter(values)).isdigit():
                    break
                counts.append(int(next(iter(values))))
            if len(counts) != 3 or sum(counts) == 0:
                continue
            for reading in readings:
                dates = {parse_date(v) for v in graph.objects(reading, KE.statusDate)}
                if dates == {vote_date}:
                    found[reading].append((vote, act, vote_date, counts))

    matched, ambiguous = [], []
    for reading, candidates in found.items():
        if len(candidates) != 1:
            ambiguous.append(str(reading))
            continue
        source, act, vote_date, counts = candidates[0]
        vote = uri("vote-camera", str(source))
        graph.add((reading, KE.hasVote, vote))
        graph.add((vote, RDF.type, KE.Vote))
        graph.add((vote, DCTERMS.source, source))
        graph.add((vote, KE.cameraActSource, act))
        graph.add((vote, KE.voteType, Literal("finale")))
        graph.add((vote, KE.voteDate, Literal(vote_date, datatype=XSD.date)))
        for prop, count in zip((KE.yesCount, KE.noCount, KE.abstainCount), counts):
            graph.add((vote, prop, Literal(count, datatype=XSD.integer)))
        outcome = {str(x) for x in vote_graph.objects(source, OCD.approvato)}
        if outcome in ({"1"}, {"0"}):
            graph.add(
                (
                    vote,
                    KE.voteOutcome,
                    Literal("approvato" if outcome == {"1"} else "non approvato"),
                )
            )
        pages = {str(x) for x in vote_graph.objects(source, DC.relation)}
        if len(pages) == 1 and next(iter(pages)).startswith(("https://", "http://")):
            graph.add((vote, KE.officialVotePage, URIRef(next(iter(pages)))))
        matched.append(
            {
                "reading": str(reading),
                "act": str(act),
                "vote": str(source),
                "date": vote_date.isoformat(),
                "counts": counts,
            }
        )
    report = {
        "status": "ok",
        "source": "Camera dei deputati",
        "criterion": "identificativo atto Camera e data dello stato Senato coincidenti; atto e votazione finale espliciti; conteggi univoci e completi",
        "verified_acts": len(verified_acts),
        "matched_readings": len(matched),
        "ambiguous_readings": ambiguous,
        "matches": matched,
        "sha256_archives": FILES,
    }
    if write_report:
        (ROOT / "reports/generated/camera-votes-quality.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return report
