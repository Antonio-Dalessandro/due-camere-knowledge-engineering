"""Territori elettorali della Camera ricavati dagli archivi RDF ufficiali."""

import hashlib
import io
import re
import zipfile
from datetime import date

from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import DCTERMS, RDFS

from .core import KE, ROOT, uri
from .geography import REGIONS, ISTAT_2022

OCD = Namespace("http://dati.camera.it/ocd/")
DC = Namespace("http://purl.org/dc/elements/1.1/")
FILES = {
    "mandatoCamera": "8a4477983867efb208aed36a156426aa485f78cb0af0b6cf197ea551e4fc4f18",
    "elezione": "6bccc8f7d317ab4162be2e8764dd4c32ecdd55ee491145ca87c8ddc0b9b9d0fa",
}


def _read_dump(name, subjects, predicate):
    path = ROOT / "data/raw" / f"camera-dump-{name}.zip"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != FILES[name]:
        raise ValueError(f"Archivio Camera alterato: {path.name}")
    allowed = {f"<{subject}>".encode("utf-8") for subject in subjects}
    wanted = f"<{predicate}>".encode("utf-8")
    lines = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        with archive.open(f"{name}.rdf") as stream:
            for line in stream:
                parts = line.split(b"\t", 2)
                if len(parts) == 3 and parts[0] in allowed and parts[1] == wanted:
                    lines.append(line)
    graph = Graph()
    if lines:
        graph.parse(data=b"".join(lines).decode("utf-8"), format="nt")
    return graph


def _region_for_coverage(coverage):
    names = {name.upper(): name for name in REGIONS}
    names["EMILIA-ROMAGNA"] = "Emilia Romagna"
    names["TRENTINO-ALTO ADIGE/SÜDTIROL"] = "Trentino-Alto Adige"
    matches = {
        region for prefix, region in names.items()
        if re.fullmatch(re.escape(prefix) + r"(?: [0-9]+)?(?: - [0-9]+)?", coverage.upper())
    }
    return next(iter(matches)) if len(matches) == 1 else None


def add_camera_elections(graph, reference_date=date(2022, 1, 1)):
    if reference_date != date(2022, 1, 1):
        return
    paths = [ROOT / "data/raw" / f"camera-dump-{name}.zip" for name in FILES]
    if not any(path.exists() for path in paths):
        return
    if not all(path.exists() for path in paths):
        raise ValueError("Archivi Camera per le elezioni incompleti")
    mandates = {
        source: mandate
        for mandate in graph.subjects(RDF.type, KE.Mandate)
        for source in graph.objects(mandate, DCTERMS.source)
        if str(source).startswith("http://dati.camera.it/ocd/mandatoCamera.rdf/")
    }
    links = _read_dump("mandatoCamera", mandates, OCD.rif_elezione)
    elections = set(links.objects(None, OCD.rif_elezione))
    coverage_graph = _read_dump("elezione", elections, DC.coverage)
    for source, mandate in mandates.items():
        elections_for_mandate = set(links.objects(source, OCD.rif_elezione))
        if len(elections_for_mandate) != 1:
            continue
        election = next(iter(elections_for_mandate))
        values = set(coverage_graph.objects(election, DC.coverage))
        if len(values) != 1:
            continue
        value = str(next(iter(values)))
        graph.add((mandate, DCTERMS.source, election))
        graph.add((mandate, KE.electionRegionSource, Literal(value)))
        region_name = _region_for_coverage(value)
        if region_name is None:
            graph.add((mandate, KE.electionStatus, Literal("territorio non riconducibile a una regione")))
            continue
        region = uri("region", region_name)
        graph.add((region, RDF.type, KE.Region))
        graph.add((region, RDFS.label, Literal(region_name, lang="it")))
        graph.add((region, KE.regionMacroarea, Literal(REGIONS[region_name])))
        graph.add((region, DCTERMS.source, URIRef(ISTAT_2022)))
        graph.add((mandate, KE.electionRegion, region))
        graph.add((mandate, KE.electionStatus, Literal("confrontabile")))
