"""Votazioni finali: i collegamenti incerti restano esclusi dal grafo."""

import json
from collections import defaultdict
from rdflib import Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, XSD
from .core import KE, ROOT, parse_date, uri
from .geography import _rows


def add_senate_votes(graph, rows=None, write_report=True):
    if rows is None:
        rows = _rows(
            ROOT / "data/raw/senato-votes.json",
            ROOT / "reports/generated/senato-votes-report.json",
        )
    candidates = defaultdict(lambda: defaultdict(list))
    for row in rows:
        reading = uri("reading-senato", row["ddl"]["value"])
        if (reading, RDF.type, KE.Reading) not in graph or row.get("label", {}).get(
            "value"
        ) != "Votazione finale":
            continue
        vote_date = parse_date(row.get("date", {}).get("value"))
        states = {parse_date(value) for value in graph.objects(reading, KE.statusDate)}
        if not vote_date or states != {vote_date}:
            continue
        candidates[reading][row["vote"]["value"]].append(row)
    selected = 0
    ambiguous = 0
    incomplete = 0
    for reading, choices in candidates.items():
        if len(choices) != 1:
            ambiguous += 1
            continue
        vote_uri, records = next(iter(choices.items()))
        unique_values = {
            name: {row.get(name, {}).get("value") for row in records}
            for name in ("yes", "no", "abstain")
        }
        try:
            if any(len(unique_values[name]) != 1 for name in unique_values):
                raise ValueError("Conteggi discordanti")
            values = [
                int(next(iter(unique_values[name])))
                for name in ("yes", "no", "abstain")
            ]
        except (KeyError, ValueError, TypeError):
            incomplete += 1
            continue
        if min(values) < 0:
            incomplete += 1
            continue
        vote = uri("vote-senato", vote_uri)
        graph.add((vote, RDF.type, KE.Vote))
        graph.add((reading, KE.hasVote, vote))
        graph.add((vote, DCTERMS.source, URIRef(vote_uri)))
        graph.add((vote, KE.voteType, Literal("finale")))
        graph.add(
            (
                vote,
                KE.voteDate,
                Literal(parse_date(records[0]["date"]["value"]), datatype=XSD.date),
            )
        )
        statuses = {str(x).lower() for x in graph.objects(reading, KE.recordedStatus)}
        starts = {parse_date(x) for x in graph.objects(reading, KE.startDate)}
        start_types = {str(x) for x in graph.objects(reading, KE.startType)}
        approved = len(statuses) == 1 and any(
            value == "approvato" or value.startswith("appr.") for value in statuses
        )
        vote_date = parse_date(records[0]["date"]["value"])
        if (
            approved
            and len(starts) == 1
            and None not in starts
            and start_types in ({"presentato"}, {"trasmesso"})
            and vote_date >= next(iter(starts))
        ):
            graph.add((reading, KE.endDate, Literal(vote_date, datatype=XSD.date)))
            graph.add(
                (reading, KE.conclusionType, Literal("votazione finale approvata"))
            )
        for predicate, value in zip((KE.yesCount, KE.noCount, KE.abstainCount), values):
            graph.add((vote, predicate, Literal(value, datatype=XSD.integer)))
        outcomes = {row["outcome"]["value"] for row in records if row.get("outcome")}
        if len(outcomes) == 1:
            graph.add((vote, KE.voteOutcome, Literal(next(iter(outcomes)))))
        selected += 1
    report = {
        "source_rows": len(rows),
        "reading_links": selected,
        "ambiguous_readings": ambiguous,
        "incomplete_readings": incomplete,
        "criterion": "oggetto relativoA lettura; etichetta Votazione finale; data coincidente con dataStato; conteggi completi",
    }
    if write_report:
        dest = ROOT / "reports/generated/votes-quality.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return report
