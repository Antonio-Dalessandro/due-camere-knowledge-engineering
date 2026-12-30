"""Modello temporale, snapshot e aggregazione. I dati fixture non sono dati parlamentari."""

from datetime import date
from hashlib import sha256
from functools import lru_cache
from pathlib import Path
import json
from rdflib import Dataset, Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import XSD, RDFS, DCTERMS
from pyshacl import validate as shacl_validate

ROOT = Path(__file__).resolve().parents[1]
KE = Namespace("https://example.org/due-camere/ontology/")
ID = Namespace("https://example.org/due-camere/id/")
GRAPH = Namespace("https://example.org/due-camere/graph/")


def uri(kind, source):
    return URIRef(str(ID) + kind + "/" + sha256(str(source).encode()).hexdigest())


def parse_date(value):
    if value is None:
        return None
    text = str(value)
    if len(text) == 8 and text.isdigit():
        text = text[:4] + "-" + text[4:6] + "-" + text[6:]
    try:
        return date.fromisoformat(text) if len(text) == 10 else None
    except ValueError:
        return None


def interval(start, end, at, ongoing=False):
    """Intervallo [inizio,fine); fine mancante è ignota salvo stato ongoing esplicito."""
    start, end = parse_date(start), parse_date(end)
    if not start or (end and end < start):
        return "unknown"
    if at < start or (end is not None and at >= end):
        return "inactive"
    if end is None and not ongoing:
        return "unknown"
    return "active"


def age(born, at):
    born = parse_date(born)
    if not born or born > at:
        return None
    # Per il 29 febbraio il compleanno nei non bisestili è il 1 marzo.
    return at.year - born.year - ((at.month, at.day) < (born.month, born.day))


def age_band(n):
    if n is None or n < 0 or n > 120:
        return None
    if n < 35:
        return "<35"
    if n < 45:
        return "35–44"
    if n < 55:
        return "45–54"
    if n < 65:
        return "55–64"
    return "65+"


def duration(start, end):
    a, b = parse_date(start), parse_date(end)
    return (b - a).days if a and b and b >= a else None


def snapshot(g, at):
    for m in g.subjects(RDF.type, KE.Mandate):
        g.remove((m, KE.activeAtSnapshot, None))
        g.remove((m, KE.temporalStatus, None))
        starts = list(g.objects(m, KE.startDate))
        ends = list(g.objects(m, KE.endDate))
        status = (
            "unknown"
            if len(starts) > 1 or len(ends) > 1
            else interval(
                starts[0] if starts else None,
                ends[0] if ends else None,
                at,
                (m, KE.ongoing, Literal(True)) in g,
            )
        )
        g.add((m, KE.temporalStatus, Literal(status)))
        if status == "active":
            g.add((m, KE.activeAtSnapshot, Literal(True)))
    for p in g.subjects(RDF.type, KE.Person):
        dates = list(g.objects(p, KE.birthDate))
        g.remove((p, KE.ageBand, None))
        value = age_band(age(dates[0] if len(dates) == 1 else None, at))
        if value is not None:
            g.add((p, KE.ageBand, Literal(value)))
    for reading in g.subjects(RDF.type, KE.Reading):
        g.remove((reading, KE.durationDays, None))
        value = duration(g.value(reading, KE.startDate), g.value(reading, KE.endDate))
        if value is not None:
            g.add((reading, KE.durationDays, Literal(value, datatype=XSD.integer)))
    return g


def select(g, path, **bindings):
    return list(
        g.query((ROOT / path).read_text(encoding="utf-8"), initBindings=bindings)
    )


def aggregate(g, at, snapshot_id):
    result = g.query(
        (ROOT / "queries/construct/population.rq").read_text(encoding="utf-8"),
        initBindings={
            "date": Literal(at, datatype=XSD.date),
            "snapshot": Literal(snapshot_id),
        },
    ).graph
    for prop in (
        KE.gender,
        KE.ageBand,
        KE.birthCategory,
        KE.euCategory,
        KE.macroarea,
        KE.profession,
        KE.education,
        KE.degree,
    ):
        dimension_graph = g.query(
            (ROOT / "queries/construct/dimensions.rq").read_text(encoding="utf-8"),
            initBindings={
                "date": Literal(at, datatype=XSD.date),
                "snapshot": Literal(snapshot_id),
                "property": prop,
            },
        ).graph
        for triple in dimension_graph:
            result.add(triple)
    for s in set(result.subjects(RDF.type, KE.Observation)):
        result.add(
            (
                s,
                DCTERMS.description,
                Literal(
                    "Persone distinte attive per ramo; consultare numeratore, denominatore, totale e mancanti.",
                    lang="it",
                ),
            )
        )
    return result


def validation(g, outdir=None):
    shapes = Graph().parse(ROOT / "ontology/shapes.ttl", format="turtle")
    conforms, report, text = shacl_validate(
        g, shacl_graph=shapes, inference="none", allow_warnings=True
    )
    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
        report.serialize(outdir / "validation.ttl", format="turtle")
        (outdir / "validation.txt").write_text(text, encoding="utf-8")
    return conforms, report, text


def dataset_from_graph(g, aggregates):
    ds = Dataset()
    target = ds.graph(GRAPH.integrated)
    for triple in g:
        target.add(triple)
    for triple in aggregates:
        ds.graph(GRAPH.aggregates).add(triple)
    for triple in Graph().parse(ROOT / "ontology/parliament.ttl"):
        ds.graph(GRAPH.ontology).add(triple)
    return ds


def save_fixture(at):
    g = Graph().parse(ROOT / "tests/fixtures/parliament.ttl", format="turtle")
    snapshot(g, at)
    classify_memberships(g, at)
    ok, _, _ = validation(g, ROOT / "reports/generated")
    if not ok:
        raise ValueError("Validazione SHACL bloccante non superata")
    agg = aggregate(g, at, "fixture")
    dest = ROOT / "data/processed"
    dest.mkdir(parents=True, exist_ok=True)
    dataset_from_graph(g, agg).serialize(dest / "fixture.trig", format="trig")
    return g, agg


def read_graph(mode="fixture"):
    if mode not in ("fixture", "real"):
        raise ValueError("Modalità non valida")
    path = ROOT / "data/processed" / f"{mode}.trig"
    if not path.exists():
        raise FileNotFoundError(f"Dataset {mode} non disponibile: eseguire la pipeline")
    stat = path.stat()
    return _load_graphs(str(path), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=4)
def _load_graphs(path, mtime, size):
    # La chiave comprende versione e dimensione: un rebuild invalida la cache.
    ds = Dataset()
    ds.parse(path, format="trig")
    return ds.graph(GRAPH.integrated), ds.graph(GRAPH.aggregates)


def build_real_sample(at, full=False):
    """Trasforma solo gli snapshot di ricognizione: campione NON rappresentativo."""
    from rdflib.namespace import FOAF

    g = Graph()
    kind = "extract" if full else "discovery"
    for source in ("camera", "senato"):
        f = ROOT / "data/raw" / f"{source}-{kind}.json"
        report = ROOT / "reports/generated" / f"{source}-{kind}-report.json"
        if not f.exists() or not report.exists():
            raise FileNotFoundError(f"Ricognizione {source} assente")
        meta = json.loads(report.read_text(encoding="utf-8"))
        if meta.get("status") != "ok":
            raise ValueError(f"Ultima ricognizione {source} non riuscita")
        if full and sha256(f.read_bytes()).hexdigest() != meta.get("sha256"):
            raise ValueError(f"Hash snapshot {source} diverso dal rapporto")
        payload = json.loads(f.read_text(encoding="utf-8"))
        chamber = ID[source]
        g.add((chamber, RDF.type, KE.Chamber))
        g.add((chamber, RDFS.label, Literal(source.title(), lang="it")))
        for row in payload["results"]["bindings"]:
            person_source = row["person"]["value"]
            mandate_source = row["mandate"]["value"]
            person = uri("person", person_source)
            mandate = uri("mandate", mandate_source)
            g.add((person, RDF.type, KE.Person))
            g.add(
                (
                    person,
                    FOAF.name,
                    Literal(row["name"]["value"] + " " + row["surname"]["value"]),
                )
            )
            g.add((person, DCTERMS.source, URIRef(person_source)))
            birth = parse_date(row.get("birth", {}).get("value"))
            if birth:
                g.add((person, KE.birthDate, Literal(birth, datatype=XSD.date)))
            sex = row.get("gender", {}).get("value")
            if sex:
                g.add((person, KE.genderSource, Literal(sex)))
                sex_normalized = {"male": "M", "m": "M", "female": "F", "f": "F"}.get(
                    sex.lower()
                )
                if sex_normalized:
                    g.add((person, KE.gender, Literal(sex_normalized)))
            g.add((mandate, RDF.type, KE.Mandate))
            g.add((mandate, KE.hasPerson, person))
            g.add((mandate, KE.inChamber, chamber))
            g.add((mandate, KE.inLegislature, ID.legislature18))
            g.add((mandate, DCTERMS.source, URIRef(mandate_source)))
            for field, predicate in [("start", KE.startDate), ("end", KE.endDate)]:
                raw = row.get(field, {}).get("value")
                dt = parse_date(raw)
                if dt:
                    g.add((mandate, predicate, Literal(dt, datatype=XSD.date)))
    if full:
        add_legislative_sample(g)
        from .readings import add_reading_types

        add_reading_types(g)
        from .votes import add_senate_votes

        add_senate_votes(g)
        from .camera_votes import add_camera_votes

        add_camera_votes(g)
        from .camera_iterations import add_camera_iterations

        add_camera_iterations(g)
        add_memberships(g, at)
        add_wikidata(g)
        from .geography import add_senate_geography

        add_senate_geography(g, reference_date=at)
        from .camera_elections import add_camera_elections

        add_camera_elections(g, reference_date=at)
        from .camera_cards import add_camera_births

        add_camera_births(g, reference_date=at)
        from .group_labels import add_senate_group_labels, add_camera_group_labels

        add_senate_group_labels(g, at)
        add_camera_group_labels(g, at)
    snapshot(g, at)
    mark_source_boundaries_unknown(g, at)
    classify_memberships(g, at)
    from .political import add_classifications

    add_classifications(g, at)
    ok, _, _ = validation(g, ROOT / "reports/generated")
    if not ok:
        raise ValueError("Validazione del campione reale fallita")
    combined = "|".join(
        json.loads(
            (ROOT / "reports/generated" / f"{s}-{kind}-report.json").read_text(
                encoding="utf-8"
            )
        )["sha256"]
        for s in ("camera", "senato")
    )
    agg = aggregate(g, at, combined)
    g.add((ID.snapshot, KE.sampleMode, Literal("extract" if full else "discovery")))
    out = ROOT / "data/processed"
    out.mkdir(parents=True, exist_ok=True)
    dataset_from_graph(g, agg).serialize(out / "real.trig", format="trig")
    return g, agg


def add_legislative_sample(g, path=None, source_rows=None):
    """Campione esplorativo: la relazione iter/fase è dichiarata dal Senato."""
    default_input = path is None
    if path is None:
        path = ROOT / "data/raw/senato-iter-reviewed.json"
        report_path = ROOT / "reports/generated/senato-iter-reviewed-report.json"
        if not path.exists():
            return
        if not report_path.exists():
            raise ValueError("Report iter mancante")
        meta = json.loads(report_path.read_text(encoding="utf-8"))
        if (
            meta.get("status") != "ok"
            or meta.get("sha256") != sha256(path.read_bytes()).hexdigest()
        ):
            raise ValueError("Snapshot iter non corrisponde al report")
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]
    if default_input:
        source_path = ROOT / "data/raw/senato-iter-sources.json"
        source_report = ROOT / "reports/generated/senato-iter-sources-report.json"
        if not source_path.exists() or not source_report.exists():
            raise FileNotFoundError("Riscontro URI degli iter assente: eseguire python -m pipeline.senate_iter_sources")
        source_meta = json.loads(source_report.read_text(encoding="utf-8"))
        if (source_meta.get("status") != "ok"
                or source_meta.get("sha256") != sha256(source_path.read_bytes()).hexdigest()
                or source_meta.get("original_sha256") != sha256(path.read_bytes()).hexdigest()):
            raise ValueError("Riscontro degli iter non coerente con gli snapshot")
        source_rows = json.loads(source_path.read_text(encoding="utf-8"))["results"]["bindings"]
    if source_rows is not None:
        from collections import defaultdict

        def phase_key(row):
            return tuple(row.get(field, {}).get("value", "") for field in ("idDdl", "fase", "ordine", "ramo", "numero"))

        sources = defaultdict(set)
        source_titles = defaultdict(set)
        source_keys = set()
        for row in source_rows:
            iteration = row.get("iter", {})
            source_uri = iteration.get("value", "")
            if iteration.get("type") == "uri" and source_uri.startswith(("http://dati.senato.it/iterDdl/", "https://dati.senato.it/iterDdl/")):
                sources[row.get("idDdl", {}).get("value", "")].add(source_uri)
                source_keys.add(phase_key(row))
                source_titles[phase_key(row)].add(row.get("titolo", {}).get("value"))
        if (source_keys != {phase_key(row) for row in data}
                or any(len(sources[row["idDdl"]["value"]]) != 1
                       or row.get("titolo", {}).get("value") not in source_titles[phase_key(row)] for row in data)):
            raise ValueError("Fasi o URI degli iter non riscontrati univocamente")
    else:
        sources = {}
    grouped = {}
    bill_titles = {}
    for row in data:
        ident = row["idDdl"]["value"]
        source = row["fase"]["value"]
        chamber = row["ramo"]["value"]
        if not ident.isdigit() or chamber not in {"C", "S"}:
            continue
        bill = uri("bill-senato-iter", ident)
        reading = uri("reading-senato", source)
        g.add((bill, RDF.type, KE.Bill))
        g.add((bill, KE.sourceProcedureId, Literal(ident)))
        if ident in sources:
            g.add((bill, DCTERMS.source, URIRef(next(iter(sources[ident])))))
        g.add((reading, RDF.type, KE.Reading))
        g.add((reading, KE.isReadingOf, bill))
        g.add((bill, KE.hasReading, reading))
        g.add((reading, KE.inChamber, ID.camera if chamber == "C" else ID.senato))
        g.add((reading, DCTERMS.source, URIRef(source)))
        g.add(
            (
                reading,
                KE.officialIdentifier,
                Literal(chamber + " " + row["numero"]["value"]),
            )
        )
        if row.get("titolo"):
            title = row["titolo"]["value"]
            g.add((reading, RDFS.label, Literal(title, lang="it")))
            bill_titles.setdefault(bill, set()).add(title)
        begin = parse_date(row.get("inizio", {}).get("value"))
        if begin:
            g.add((reading, KE.startDate, Literal(begin, datatype=XSD.date)))
        if row.get("stato"):
            g.add((reading, KE.recordedStatus, Literal(row["stato"]["value"])))
        state_date = parse_date(row.get("dataStato", {}).get("value"))
        if state_date:
            g.add((reading, KE.statusDate, Literal(state_date, datatype=XSD.date)))
        grouped.setdefault(ident, set()).add((int(row["ordine"]["value"]), reading))
    for bill, titles in bill_titles.items():
        if len(titles) == 1:
            g.add((bill, RDFS.label, Literal(next(iter(titles)), lang="it")))
    # Una lettura può essere condivisa da più iter: un arco globale è sicuro
    # solo se ogni iter che la contiene ne dichiara lo stesso successore adiacente.
    successors = {}
    for readings in grouped.values():
        ordered = sorted(readings)
        unique = len({n for n, _ in ordered}) == len(ordered) and len({r for _, r in ordered}) == len(ordered)
        for index, (order, reading) in enumerate(ordered):
            successor = None
            if unique and index + 1 < len(ordered) and ordered[index + 1][0] == order + 1:
                successor = ordered[index + 1][1]
            successors.setdefault(reading, []).append(successor)
    for reading, values in successors.items():
        if None not in values and len(set(values)) == 1:
            g.add((reading, KE.nextReading, values[0]))


def add_memberships(g, at):
    """Collega solo adesioni con sovrapposizione temporale comprovata a un unico mandato."""
    from collections import defaultdict, Counter

    candidates = defaultdict(set)
    originals = {}
    stats = Counter()
    for source in ("camera", "senato"):
        f = ROOT / "data/raw" / f"{source}-groups.json"
        report = ROOT / "reports/generated" / f"{source}-groups-report.json"
        if not f.exists():
            continue
        if not report.exists():
            raise ValueError(f"Report adesioni {source} mancante")
        meta = json.loads(report.read_text(encoding="utf-8"))
        if (
            meta.get("status") != "ok"
            or meta.get("sha256") != sha256(f.read_bytes()).hexdigest()
        ):
            raise ValueError(f"Hash adesioni {source} diverso dal rapporto")
        for row in json.loads(f.read_text(encoding="utf-8"))["results"]["bindings"]:
            stats[source + "_rows"] += 1
            person = row["person"]["value"]
            m = uri("mandate", row["mandate"]["value"])
            group = row["group"]["value"]
            begin = parse_date(row.get("start", {}).get("value"))
            end = parse_date(row.get("end", {}).get("value"))
            mbegin = parse_date(g.value(m, KE.startDate))
            mend = parse_date(g.value(m, KE.endDate))
            if not all([begin, end, mbegin, mend]) or begin > end or mbegin > mend:
                stats["unknown_or_invalid"] += 1
                continue
            if begin >= mend or end <= mbegin:
                stats["no_overlap_or_boundary"] += 1
                continue
            key = (source, person, group, begin.isoformat(), end.isoformat())
            candidates[key].add(m)
            originals[key] = (row, begin, end)
    for key, mandates in candidates.items():
        if len(mandates) != 1:
            stats["ambiguous_mandate"] += 1
            continue
        source, person, group, _, _ = key
        row, begin, end = originals[key]
        mandate = next(iter(mandates))
        membership = uri("membership", "|".join(key))
        local_group = uri("group", group)
        g.add((membership, RDF.type, KE.Membership))
        g.add((membership, KE.forMandate, mandate))
        g.add((membership, KE.inGroup, local_group))
        g.add((membership, KE.startDate, Literal(begin, datatype=XSD.date)))
        g.add((membership, KE.endDate, Literal(end, datatype=XSD.date)))
        g.add((membership, DCTERMS.source, URIRef(person)))
        g.add((local_group, RDF.type, KE.ParliamentaryGroup))
        g.add((local_group, DCTERMS.source, URIRef(group)))
        g.add((local_group, KE.inChamber, ID[source]))
        stats["attached"] += 1
    p = ROOT / "reports/generated/membership-quality.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dict(stats), indent=2), encoding="utf-8")


def classify_memberships(g, at):
    from collections import defaultdict

    active = defaultdict(list)
    g.remove((None, KE.activeGroup, None))
    for membership in g.subjects(RDF.type, KE.Membership):
        g.remove((membership, KE.activeAtSnapshot, None))
        g.remove((membership, KE.temporalStatus, None))
        mandate = g.value(membership, KE.forMandate)
        start = parse_date(g.value(membership, KE.startDate))
        end = parse_date(g.value(membership, KE.endDate))
        if not start or not end or at in (start, end):
            status = "unknown"
        else:
            status = interval(start, end, at)
        if (
            mandate,
            KE.activeAtSnapshot,
            Literal(True),
        ) not in g and status == "active":
            status = "unknown"
        g.add((membership, KE.temporalStatus, Literal(status)))
        if status == "active":
            active[mandate].append(membership)
    for mandate, items in active.items():
        groups = {g.value(m, KE.inGroup) for m in items}
        if len(groups) == 1:
            g.add((mandate, KE.activeGroup, next(iter(groups))))
            for m in items:
                g.add((m, KE.activeAtSnapshot, Literal(True)))
        else:
            for m in items:
                g.set((m, KE.temporalStatus, Literal("conflict")))


def mark_source_boundaries_unknown(g, at):
    """Gli estremi delle fonti non sono ancora qualificati come inclusivi o esclusivi."""
    for mandate in g.subjects(RDF.type, KE.Mandate):
        if at in (
            parse_date(g.value(mandate, KE.startDate)),
            parse_date(g.value(mandate, KE.endDate)),
        ):
            g.remove((mandate, KE.activeAtSnapshot, None))
            g.set((mandate, KE.temporalStatus, Literal("unknown")))


def add_wikidata(g, path=None):
    """Arricchisce solo le persone con corrispondenza univoca verificata."""
    from rdflib.namespace import XSD

    if path is None:
        path = ROOT / "data/raw/wikidata-enrichment.json"
        report_path = ROOT / "reports/generated/wikidata-report.json"
        if not path.exists():
            return
        if not report_path.exists():
            raise ValueError("Report Wikidata mancante")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if (
            report.get("status") not in ("ok", "partial")
            or report.get("sha256") != sha256(path.read_bytes()).hexdigest()
        ):
            raise ValueError("Snapshot Wikidata non corrisponde al report")
    payload = json.loads(path.read_text(encoding="utf-8"))
    matched = {}
    for link in payload["links"]:
        if link["status"] != "confirmed":
            continue
        person = uri("person", link["source_uri"])
        candidate = URIRef(link["candidate_uri"])
        if (person, RDF.type, KE.Person) not in g:
            continue
        matched.setdefault(str(candidate), set()).add(person)
        mapping = uri("identity-link", link["source_uri"] + "|" + link["candidate_uri"])
        g.add((person, KE.wikidataResource, candidate))
        g.add((mapping, RDF.type, KE.IdentityLink))
        g.add((mapping, KE.sourcePerson, person))
        g.add((mapping, KE.candidate, candidate))
        g.add((mapping, KE.matchCriterion, Literal(link["criterion"])))
        g.add(
            (mapping, KE.checkedAt, Literal(link["checked_at"], datatype=XSD.dateTime))
        )
        g.add((mapping, DCTERMS.source, candidate))
    property_map = {"P106": KE.profession, "P69": KE.education, "P512": KE.degree}
    for row in payload["statements"]:
        person_uri = row["person"]["value"]
        prop = property_map.get(row["property"]["value"].rsplit("/", 1)[-1])
        value = row["value"]["value"]
        if not prop or not value.startswith("http://www.wikidata.org/entity/Q"):
            continue
        resource = URIRef(value)
        for person in matched.get(person_uri, ()):
            g.add((person, prop, resource))
        if row.get("label"):
            g.add((resource, RDFS.label, Literal(row["label"]["value"], lang="it")))
