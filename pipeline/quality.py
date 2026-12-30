"""Controlli strutturali sul grafo integrato esplicito."""

import json
from collections import defaultdict
from datetime import datetime, timezone
from itertools import combinations

from rdflib import RDF

from .core import KE, ROOT, parse_date, select


def overlapping_groups(graph):
    by_mandate = defaultdict(list)
    for member in graph.subjects(RDF.type, KE.Membership):
        mandate = graph.value(member, KE.forMandate)
        group = graph.value(member, KE.inGroup)
        start = parse_date(graph.value(member, KE.startDate))
        end = parse_date(graph.value(member, KE.endDate))
        if mandate and group and start and end:
            by_mandate[mandate].append((member, group, start, end))
    result = []
    for mandate, items in by_mandate.items():
        for first, second in combinations(sorted(items, key=lambda x: str(x[0])), 2):
            if first[1] != second[1] and first[2] < second[3] and second[2] < first[3]:
                result.append(
                    {
                        "mandate": str(mandate),
                        "first": str(first[0]),
                        "second": str(second[0]),
                    }
                )
    return sorted(result, key=lambda row: (row["mandate"], row["first"], row["second"]))


def audit(graph, mode):
    report = {
        "mode": mode,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "checks": {},
    }
    rows = select(graph, "queries/quality/reading_cycles.rq")
    cycles = [
        {str(key): str(value) for key, value in row.asdict().items()} for row in rows
    ]
    for name, details in (
        ("reading_cycles", cycles),
        ("overlapping_groups", overlapping_groups(graph)),
    ):
        report["checks"][name] = {"count": len(details), "rows": details}
    destination = ROOT / "reports/generated" / f"quality-{mode}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
