from flask import Blueprint, current_app, render_template, request, Response, abort
from rdflib import Graph, RDF, URIRef, Literal
from rdflib.namespace import RDFS, DCTERMS
from pipeline.core import KE, ID, ROOT, read_graph, select

bp = Blueprint("site", __name__)
DIMENSIONS = {
    "genere": ("Genere registrato", KE.gender),
    "eta": ("Fascia di età", KE.ageBand),
    "nascita": ("Nascita Italia/estero (territori 2022)", KE.birthCategory),
    "ue": ("Paese di nascita e UE (2022)", KE.euCategory),
    "macroarea": ("Macroarea di nascita", KE.macroarea),
    "professione": ("Professioni (multivalore)", KE.profession),
    "istituto": ("Istituti di formazione (multivalore)", KE.education),
    "titolo": ("Titoli accademici (multivalore)", KE.degree),
    "gruppo": ("Gruppo parlamentare", None),
    "area": ("Area politica del gruppo", None),
}


def graph():
    if current_app.config["KE_BACKEND"] == "local":
        return read_graph(current_app.config["KE_MODE"])
    if current_app.config["KE_BACKEND"] != "graphdb":
        raise ValueError("Backend non riconosciuto")
    import json
    from hashlib import sha256
    from rdflib.plugins.stores.sparqlstore import SPARQLStore

    path = ROOT / "reports/generated/graphdb-load.json"
    if not path.exists():
        raise FileNotFoundError("Nessuno snapshot GraphDB caricato")
    meta = json.loads(path.read_text(encoding="utf-8"))
    endpoint = current_app.config["KE_GRAPHDB_ENDPOINT"]
    if (
        not endpoint
        or endpoint.rstrip("/") != meta["endpoint"]
        or meta["mode"] != current_app.config["KE_MODE"]
        or meta["status"] != "ok"
    ):
        raise ValueError("Snapshot GraphDB non corrispondente alla configurazione")
    local_snapshot = ROOT / "data/processed" / (current_app.config["KE_MODE"] + ".trig")
    if not local_snapshot.exists() or sha256(
        local_snapshot.read_bytes()
    ).hexdigest() != meta.get("snapshot"):
        raise ValueError(
            "GraphDB contiene uno snapshot diverso dal file locale: ricaricare il dataset verificato"
        )
    store = SPARQLStore(endpoint, returnFormat="json")
    return (
        Graph(store=store, identifier=URIRef(meta["graphs"]["integrated"]["uri"])),
        Graph(store=store, identifier=URIRef(meta["graphs"]["aggregates"]["uri"])),
    )


def label(g, term):
    if term is None:
        return "Non disponibile"
    text = g.value(term, RDFS.label)
    if text is not None:
        return str(text)
    return str(term).rsplit("/", 1)[-1] if isinstance(term, URIRef) else str(term)


def bill_display(g, bill):
    titles = sorted({str(value) for value in g.objects(bill, RDFS.label)})
    if len(titles) == 1:
        return titles[0]
    identifier = g.value(bill, KE.sourceProcedureId)
    return (
        f"Procedimento {identifier}"
        if identifier is not None
        else "Provvedimento senza titolo univoco"
    )


def population(g):
    return [
        {"chamber": label(g, r.chamber), "n": int(r.total)}
        for r in select(g, "queries/analysis/population.rq")
    ]


def context(g):
    _, a = graph()
    date = next(a.objects(None, KE.referenceDate), None)
    sample = g.value(ID.snapshot, KE.sampleMode)
    return {
        "mode": current_app.config["KE_MODE"],
        "population": population(g),
        "reference_date": str(date or "non disponibile"),
        "sample": str(sample or "fixture"),
    }


def err(exc):
    return render_template(
        "error.html",
        message=str(exc),
        mode=current_app.config["KE_MODE"],
        sample="unknown",
    ), 503


@bp.route("/")
def home():
    try:
        g, _ = graph()
        mandates = set(g.subjects(RDF.type, KE.Mandate))
        unknown = sum((m, KE.temporalStatus, Literal("unknown")) in g for m in mandates)
        inactive = sum(
            (m, KE.temporalStatus, Literal("inactive")) in g for m in mandates
        )
        return render_template(
            "home.html",
            **context(g),
            bills=len(set(g.subjects(RDF.type, KE.Bill))),
            uncertain=unknown,
            inactive=inactive,
        )
    except (OSError, ValueError) as exc:
        return err(exc)


@bp.route("/rappresentanza")
def representation():
    try:
        dimension = request.args.get("dimension", "genere")
        if dimension not in DIMENSIONS:
            abort(400)
        chamber = request.args.get("ramo", "tutti")
        if chamber not in ("tutti", "camera", "senato"):
            abort(400)
        g, _ = graph()
        groups = {str(x): x for x in g.subjects(RDF.type, KE.ParliamentaryGroup)}
        selected_group = request.args.get("gruppo", "tutti")
        if selected_group != "tutti" and selected_group not in groups:
            abort(400)
        group = groups.get(selected_group)
        if dimension == "gruppo":
            rows = select(g, "queries/analysis/groups.rq")
        elif dimension == "area":
            rows = (
                select(g, "queries/analysis/areas_by_group.rq", group=group)
                if group
                else select(g, "queries/analysis/areas.rq")
            )
        else:
            query = (
                "queries/analysis/dimensions_by_group.rq"
                if group
                else "queries/analysis/dimensions.rq"
            )
            bindings = {"property": DIMENSIONS[dimension][1]}
            if group:
                bindings["group"] = group
            rows = select(g, query, **bindings)
        total_rows = (
            select(g, "queries/analysis/population_by_group.rq", group=group)
            if group
            else select(g, "queries/analysis/population.rq")
        )
        totals = {label(g, r.chamber).lower(): int(r.total) for r in total_rows}
        missing_by_chamber = {}
        for row in rows:
            value = row.group if dimension == "gruppo" else row.value
            if value is None:
                missing_by_chamber[label(g, row.chamber).lower()] = int(row.n)
        coverage = []
        for key, total in totals.items():
            if chamber != "tutti" and key != chamber:
                continue
            missing = (
                missing_by_chamber.get(key, 0)
                if dimension != "gruppo" or not group
                else 0
            )
            coverage.append(
                {
                    "chamber": key.capitalize(),
                    "total": total,
                    "valid": total - missing,
                    "missing": missing,
                }
            )
        result = []
        for r in rows:
            name = label(g, r.chamber)
            key = name.lower()
            if chamber != "tutti" and key != chamber:
                continue
            category = r.group if dimension == "gruppo" else r.value
            if group and dimension == "gruppo" and category != group:
                continue
            if key not in totals:
                continue
            n = int(r.n)
            valid = totals[key] - (
                missing_by_chamber.get(key, 0)
                if dimension != "gruppo" or not group
                else 0
            )
            d = totals[key] if category is None else valid
            source = g.value(category, DCTERMS.source) if category else None
            display = label(g, category)
            if source and dimension == "gruppo" and not g.value(category, RDFS.label):
                display = "Gruppo " + str(source).rsplit("/", 1)[-1]
            result.append(
                {
                    "chamber": name,
                    "value": display,
                    "source": str(source) if source else None,
                    "n": n,
                    "denominator": d,
                    "total": totals[key],
                    "pct": round(100 * n / d, 1) if d else None,
                }
            )
        group_options = []
        for iri, node in groups.items():
            src = g.value(node, DCTERMS.source)
            display = label(g, node)
            if src and not g.value(node, RDFS.label):
                display = "Gruppo " + str(src).rsplit("/", 1)[-1]
            group_options.append((iri, display))
        group_options.sort(key=lambda x: x[1])
        return render_template(
            "representation.html",
            **context(g),
            rows=result,
            dimensions=DIMENSIONS,
            dimension=dimension,
            chamber=chamber,
            groups=group_options,
            selected_group=selected_group,
            coverage=coverage,
        )
    except (OSError, ValueError) as exc:
        return err(exc)


@bp.route("/territorio")
def territory():
    try:
        g, _ = graph()
        totals = []
        for row in select(g, "queries/analysis/territory.rq"):
            total, valid, outside, not_applicable = (
                int(row.total),
                int(row.valid),
                int(row.outsideCount),
                int(row.notApplicableCount),
            )
            totals.append(
                {
                    "chamber": label(g, row.chamber),
                    "total": total,
                    "valid": valid,
                    "outside": outside,
                    "excluded": total - valid,
                    "not_applicable": not_applicable,
                    "percent": round(100 * outside / valid, 1) if valid else None,
                }
            )
        matrix = [
            {
                "chamber": label(g, r.chamber),
                "birth": label(g, r.birth),
                "election": label(g, r.election),
                "count": int(r["count"]),
            }
            for r in select(g, "queries/analysis/territory_matrix.rq")
        ]
        return render_template(
            "territory.html", **context(g), totals=totals, matrix=matrix
        )
    except (OSError, ValueError) as exc:
        return err(exc)


@bp.route("/provvedimenti")
def bills():
    try:
        g, _ = graph()
        data = []
        for bill in sorted(set(g.subjects(RDF.type, KE.Bill))):
            data.append(
                {
                    "id": str(bill).rsplit("/", 1)[-1],
                    "title": bill_display(g, bill),
                    "titles": sorted(
                        {
                            str(t)
                            for reading in g.objects(bill, KE.hasReading)
                            for t in g.objects(reading, RDFS.label)
                        }
                    ),
                }
            )
        return render_template("bills.html", **context(g), bills=data)
    except (OSError, ValueError) as exc:
        return err(exc)


@bp.route("/provvedimenti/<identifier>")
def bill(identifier):
    try:
        g, _ = graph()
        matches = [
            b
            for b in g.subjects(RDF.type, KE.Bill)
            if str(b).rsplit("/", 1)[-1] == identifier
        ]
        if len(matches) != 1:
            abort(404)
        b = matches[0]
        rows = []
        for r in select(g, "queries/analysis/readings.rq"):
            if r.bill != b:
                continue

            def camera_events(predicate):
                events = []
                for event in g.objects(r.reading, predicate):
                    events.append(
                        {
                            "date": str(
                                g.value(event, KE.eventDate) or "data non disponibile"
                            ),
                            "title": str(
                                g.value(event, KE.eventTitle)
                                or "descrizione non disponibile"
                            ),
                            "origin": str(g.value(event, KE.eventOrigin) or ""),
                            "source": str(g.value(event, DCTERMS.source) or ""),
                        }
                    )
                return sorted(
                    events,
                    key=lambda event: (event["date"], event["title"], event["source"]),
                )

            votes = []
            for v in g.objects(r.reading, KE.hasVote):
                values = [
                    g.value(v, p) for p in (KE.yesCount, KE.noCount, KE.abstainCount)
                ]
                denominator = (
                    sum(int(x) for x in values)
                    if all(x is not None for x in values)
                    else None
                )
                votes.append(
                    {
                        "counts": [int(x) if x is not None else None for x in values],
                        "denominator": denominator,
                        "percentages": [
                            round(100 * int(x) / denominator, 1) for x in values
                        ]
                        if denominator
                        else None,
                        "version": str(g.value(v, KE.textVersion) or "non disponibile"),
                        "kind": str(g.value(v, KE.voteType) or "non verificato"),
                        "date": str(g.value(v, KE.voteDate) or "non disponibile"),
                        "outcome": str(g.value(v, KE.voteOutcome) or "non disponibile"),
                        "source": str(
                            g.value(v, KE.officialVotePage)
                            or g.value(v, DCTERMS.source)
                            or ""
                        ),
                    }
                )
            rows.append(
                {
                    "chamber": label(g, r.chamber),
                    "id": str(r.id),
                    "titles": sorted(
                        {str(value) for value in g.objects(r.reading, RDFS.label)}
                    ),
                    "start": str(r.start or "non disponibile"),
                    "start_type": str(
                        g.value(r.reading, KE.startType) or "tipo non disponibile"
                    ),
                    "end": str(r.end or "non disponibile"),
                    "duration": str(r.duration)
                    if r.duration is not None
                    else "non calcolabile",
                    "source": str(g.value(r.reading, DCTERMS.source) or ""),
                    "camera_act_source": str(
                        g.value(r.reading, KE.cameraActSource) or ""
                    ),
                    "camera_start": str(
                        g.value(r.reading, KE.cameraSourceStartDate) or ""
                    ),
                    "start_mismatch": str(
                        g.value(r.reading, KE.startDateMismatch) or ""
                    ).lower()
                    == "true",
                    "camera_states": camera_events(KE.cameraRecordedState),
                    "camera_transmissions": camera_events(
                        KE.cameraReportedTransmission
                    ),
                    "state": str(
                        g.value(r.reading, KE.recordedStatus) or "non disponibile"
                    ),
                    "state_date": str(
                        g.value(r.reading, KE.statusDate) or "non disponibile"
                    ),
                    "votes": votes,
                }
            )
        sources = sorted({str(source) for source in g.objects(b, DCTERMS.source)})
        return render_template(
            "bill.html",
            **context(g),
            title=bill_display(g, b),
            sources=sources,
            rows=rows,
        )
    except (OSError, ValueError) as exc:
        return err(exc)


@bp.route("/qualita")
def quality():
    try:
        g, _ = graph()
        rows = []
        for result in select(g, "queries/analysis/quality.rq"):
            total, linked = int(result.total), int(result.linked)
            rows.append(
                {
                    "chamber": label(g, result.chamber),
                    "total": total,
                    "linked": linked,
                    "missing": total - linked,
                    "coverage": round(100 * linked / total, 1) if total else None,
                }
            )
        return render_template("quality.html", **context(g), rows=rows)
    except (OSError, ValueError) as exc:
        return err(exc)


@bp.route("/metodologia")
def methodology():
    try:
        g, _ = graph()
        return render_template("methodology.html", **context(g))
    except (OSError, ValueError) as exc:
        return err(exc)


@bp.route("/export/<kind>")
def export(kind):
    if kind not in ("integrated", "aggregates"):
        abort(404)
    if current_app.config["KE_MODE"] != "fixture":
        abort(403, description="Distribuzione degli snapshot reali non verificata")
    try:
        g, a = graph()
        out = g if kind == "integrated" else a
        return Response(
            out.serialize(format="turtle"), content_type="text/turtle; charset=utf-8"
        )
    except (OSError, ValueError) as exc:
        return err(exc)
