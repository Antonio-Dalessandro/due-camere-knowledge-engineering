"""Stati e trasmissioni ufficiali della Camera, senza ricostruire archi impliciti."""

import hashlib
import json
import zipfile
from collections import defaultdict

from rdflib import Literal, RDF
from rdflib.namespace import DCTERMS, XSD

from .camera_votes import DC, OCD, _read_subjects
from .core import ID, KE, ROOT, parse_date, uri

ARCHIVES = {
    "atto-18": "a7ee5e4de1c91a1e0522530229d0a8881c7feabef77e870e82c96842082839bc",
    "statoIter": "1a7696661d275137ea424c3a0f577732bdc97a544fff8587e0a430e7dc1dc0c5",
    "trasmissione": "0ef93e8043b6add0fcfde9011bffcc48bbc8e2a1b628f39b5be737a93a684e63",
}


def _read_archive(name, subjects):
    path = ROOT / "data/raw" / f"camera-dump-{name}.zip"
    if hashlib.sha256(path.read_bytes()).hexdigest() != ARCHIVES[name]:
        raise ValueError(f"Archivio Camera alterato: {path.name}")
    with zipfile.ZipFile(path) as archive:
        return _read_subjects(archive, {str(subject) for subject in subjects})


def _one(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def add_camera_iterations(
    graph, act_graph=None, state_graph=None, transmission_graph=None, write_report=True
):
    acts = defaultdict(set)
    for reading in graph.subjects(KE.inChamber, ID.camera):
        if (reading, RDF.type, KE.Reading) in graph:
            for act in graph.objects(reading, KE.cameraActSource):
                acts[act].add(reading)
    if act_graph is None or state_graph is None or transmission_graph is None:
        paths = [ROOT / "data/raw" / f"camera-dump-{name}.zip" for name in ARCHIVES]
        if not any(path.exists() for path in paths[1:]):
            return {"status": "not_available"}
        if not all(path.exists() for path in paths):
            raise ValueError("Archivi Camera degli iter incompleti")
        act_graph = _read_archive("atto-18", acts)
        state_ids = {
            state for act in acts for state in act_graph.objects(act, OCD.rif_statoIter)
        }
        transmission_ids = {
            value
            for act in acts
            for value in act_graph.objects(act, OCD.rif_trasmissione)
        }
        state_graph = _read_archive("statoIter", state_ids)
        transmission_graph = _read_archive("trasmissione", transmission_ids)

    records = []
    all_states, all_transmissions = set(), set()
    for act, readings in acts.items():
        if (act, RDF.type, OCD.atto) not in act_graph:
            continue
        camera_start = _one(parse_date(x) for x in act_graph.objects(act, DC.date))
        states, transmissions = [], []
        for state in set(act_graph.objects(act, OCD.rif_statoIter)):
            if (state, RDF.type, OCD.statoIter) not in state_graph:
                continue
            event_date = _one(
                parse_date(x) for x in state_graph.objects(state, DC.date)
            )
            title = _one(str(x) for x in state_graph.objects(state, DC.title))
            event = uri("camera-state", str(state))
            graph.add((event, RDF.type, KE.CameraOfficialState))
            graph.add((event, DCTERMS.source, state))
            if event_date:
                graph.add((event, KE.eventDate, Literal(event_date, datatype=XSD.date)))
            if title:
                graph.add((event, KE.eventTitle, Literal(title)))
            states.append((event, event_date, title, state))
            all_states.add(state)
        for trans in set(act_graph.objects(act, OCD.rif_trasmissione)):
            if (trans, RDF.type, OCD.trasmissione) not in transmission_graph:
                continue
            event_date = _one(
                parse_date(x) for x in transmission_graph.objects(trans, DC.date)
            )
            title = _one(str(x) for x in transmission_graph.objects(trans, DC.title))
            origin = _one(
                str(x) for x in transmission_graph.objects(trans, DCTERMS.provenance)
            )
            event = uri("camera-transmission", str(trans))
            graph.add((event, RDF.type, KE.CameraOfficialTransmission))
            graph.add((event, DCTERMS.source, trans))
            if event_date:
                graph.add((event, KE.eventDate, Literal(event_date, datatype=XSD.date)))
            if title:
                graph.add((event, KE.eventTitle, Literal(title)))
            if origin:
                graph.add((event, KE.eventOrigin, Literal(origin)))
            transmissions.append((event, trans))
            all_transmissions.add(trans)
        for reading in readings:
            for event, _, _, _ in states:
                graph.add((reading, KE.cameraRecordedState, event))
            for event, _ in transmissions:
                graph.add((reading, KE.cameraReportedTransmission, event))
            source_start = _one(
                parse_date(x) for x in graph.objects(reading, KE.startDate)
            )
            if camera_start:
                graph.add(
                    (
                        reading,
                        KE.cameraSourceStartDate,
                        Literal(camera_start, datatype=XSD.date),
                    )
                )
            mismatch = bool(
                source_start and camera_start and source_start != camera_start
            )
            if mismatch:
                graph.add((reading, KE.startDateMismatch, Literal(True)))
                # Un precedente calcolo può avere usato la sola data della fonte Senato.
                # Non conservare una durata derivata quando le date non concordano.
                graph.remove((reading, KE.endDate, None))
                graph.remove((reading, KE.conclusionType, None))
            state_date = _one(
                parse_date(x) for x in graph.objects(reading, KE.statusDate)
            )
            state_matches = [
                {"uri": str(state), "date": event_date.isoformat(), "title": title}
                for _, event_date, title, state in states
                if event_date and event_date == state_date
            ]
            votes = set(graph.objects(reading, KE.hasVote))
            vote = _one(votes)
            vote_date = (
                _one(parse_date(x) for x in graph.objects(vote, KE.voteDate))
                if vote
                else None
            )
            outcomes = (
                {str(x) for x in graph.objects(vote, KE.voteOutcome)} if vote else set()
            )
            start_types = {str(x) for x in graph.objects(reading, KE.startType)}
            approved = any(
                item["title"] and item["title"].casefold().startswith("approvato")
                for item in state_matches
            )
            eligible = (
                source_start
                and camera_start == source_start
                and vote_date == state_date
                and vote_date is not None
                and outcomes == {"approvato"}
                and start_types in ({"presentato"}, {"trasmesso"})
                and vote_date >= source_start
                and approved
            )
            old_ends = {parse_date(x) for x in graph.objects(reading, KE.endDate)}
            if eligible and (not old_ends or old_ends == {vote_date}):
                graph.add((reading, KE.endDate, Literal(vote_date, datatype=XSD.date)))
                graph.add(
                    (
                        reading,
                        KE.conclusionType,
                        Literal(
                            "votazione finale approvata, verificata con stato Camera"
                        ),
                    )
                )
            records.append(
                {
                    "reading": str(reading),
                    "act": str(act),
                    "camera_start": camera_start.isoformat() if camera_start else None,
                    "senate_start": source_start.isoformat() if source_start else None,
                    "start_date_mismatch": mismatch,
                    "senate_status_date": state_date.isoformat()
                    if state_date
                    else None,
                    "camera_states_same_day": state_matches,
                    "duration_eligible": bool(
                        eligible and (not old_ends or old_ends == {vote_date})
                    ),
                }
            )
    report = {
        "status": "ok",
        "source": "archivi RDF Camera",
        "acts": len(acts),
        "source_states": len(all_states),
        "source_transmissions": len(all_transmissions),
        "date_matches": sum(bool(x["camera_states_same_day"]) for x in records),
        "start_date_mismatches": sum(x["start_date_mismatch"] for x in records),
        "duration_eligible": sum(x["duration_eligible"] for x in records),
        "records": records,
        "archive_sha256": ARCHIVES,
        "note": "Corrispondenza delle date non implica equivalenza semantica degli stati; le trasmissioni sono associazioni dichiarate dall'atto Camera, non nuovi archi di successione.",
    }
    if write_report:
        (ROOT / "reports/generated/camera-iterations-quality.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return report
