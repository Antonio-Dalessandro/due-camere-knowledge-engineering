"""Comandi per acquisire, trasformare e verificare i dati del progetto."""

import argparse
import os
import sys
from datetime import date

from .core import (
    aggregate,
    build_real_sample,
    read_graph,
    save_fixture,
    select,
    validation,
    ROOT,
)
from .enrich import acquire_wikidata
from .fetch import (
    discover,
    discover_wikidata_links,
    extract,
    extract_senate_group_labels,
    extract_senate_votes,
    extract_reading_types,
    fetch_iter,
)
from .graphdb import load_snapshot
from .quality import audit


def parser():
    p = argparse.ArgumentParser(description="Pipeline Due Camere")
    p.add_argument(
        "command",
        choices=[
            "discover",
            "extract",
            "extract-iter",
            "extract-groups",
            "extract-group-labels",
            "extract-geo",
            "extract-votes",
            "extract-reading-types",
            "discover-links",
            "enrich",
            "load",
            "transform",
            "validate",
            "quality",
            "aggregate",
            "all",
        ],
    )
    p.add_argument("--mode", choices=["fixture", "real"], default="real")
    p.add_argument("--date", default=os.getenv("KE_DATE", "2022-01-01"))
    p.add_argument("--source", choices=["camera", "senato", "all"], default="all")
    p.add_argument("--full", dest="full", action="store_true", default=True,
                   help="usa gli snapshot paginati delle fonti (predefinito)")
    p.add_argument("--sample", dest="full", action="store_false",
                   help="usa la ricognizione limitata e non rappresentativa")
    p.add_argument(
        "--limit", type=int, help="limita gli identificativi Wikidata per fonte"
    )
    return p


def print_report(report):
    print(
        report.get("source", "operazione"),
        report["status"],
        report.get("count", ""),
        report.get("error", ""),
    )
    return 0 if report["status"] == "ok" else 1


def main():
    args = parser().parse_args()
    at = date.fromisoformat(args.date)
    sources = ["camera", "senato"] if args.source == "all" else [args.source]
    if args.limit is not None and args.limit < 1:
        print("--limit deve essere positivo", file=sys.stderr)
        return 2

    if args.command == "load":
        endpoint = os.getenv("KE_GRAPHDB_ENDPOINT")
        if not endpoint:
            print(
                "Impostare KE_GRAPHDB_ENDPOINT sul repository GraphDB.", file=sys.stderr
            )
            return 2
        report = load_snapshot(endpoint, args.mode)
        print(
            "GraphDB",
            report["status"],
            report.get("snapshot", ""),
            report.get("error", ""),
        )
        return 0 if report["status"] == "ok" else 1
    if args.command == "enrich":
        report = acquire_wikidata(limit=args.limit)
        print(
            "Wikidata",
            report["status"],
            "corrispondenze",
            report.get("confirmed", 0),
            "relazioni",
            report.get("statements", 0),
            report.get("error", ""),
        )
        return 0 if report["status"] == "ok" else 1
    if args.command == "discover-links":
        return print_report(discover_wikidata_links())
    if args.command == "extract-iter":
        return print_report(fetch_iter())
    if args.command == "extract-reading-types":
        return print_report(extract_reading_types())
    if args.command == "extract-votes":
        return print_report(extract_senate_votes())
    if args.command == "extract-group-labels":
        return print_report(extract_senate_group_labels())
    if args.command in ("discover", "extract", "extract-groups", "extract-geo"):
        results = []
        for source in sources:
            if args.command == "discover":
                report = discover(source)
            else:
                kind = {
                    "extract": "",
                    "extract-groups": "_groups",
                    "extract-geo": "_geography",
                }[args.command]
                report = extract(source, kind=kind)
            results.append(print_report(report))
        return max(results)

    if args.command in ("transform", "all"):
        graph, result = (
            save_fixture(at)
            if args.mode == "fixture"
            else build_real_sample(at, full=args.full)
        )
        print(
            args.mode,
            len(graph),
            "triple integrate,",
            len(result),
            "triple aggregate, data",
            at,
        )
    else:
        graph, _ = read_graph(args.mode)
        if args.command == "validate":
            ok, _, text = validation(graph, ROOT / "reports/generated")
            print(text)
            return 0 if ok else 1
        if args.command == "quality":
            result = audit(graph, args.mode)
            for name, check in result["checks"].items():
                print(name, check["count"])
            return 0
        if args.command == "aggregate":
            result = aggregate(graph, at, args.mode)
            print(
                len(result),
                "triple aggregate calcolate; usare transform per salvarle nel dataset.",
            )
    for row in select(graph, "queries/analysis/population.rq"):
        print(row.chamber, row.total)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
