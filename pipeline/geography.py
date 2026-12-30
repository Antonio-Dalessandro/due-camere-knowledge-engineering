"""Mappature territoriali prudenti basate sui valori dichiarati dalle fonti."""

import csv
import hashlib
import json
import struct
from collections import defaultdict
from datetime import date

from rdflib import Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, RDFS

from .core import KE, ROOT, uri

# Denominazioni univoche delle regioni; fonte: ripartizioni ISTAT, vedi docs/fonti.md.
REGIONS = {
    "Piemonte": "Nord",
    "Valle d'Aosta": "Nord",
    "Lombardia": "Nord",
    "Trentino-Alto Adige": "Nord",
    "Veneto": "Nord",
    "Friuli-Venezia Giulia": "Nord",
    "Liguria": "Nord",
    "Emilia Romagna": "Nord",
    "Toscana": "Centro",
    "Umbria": "Centro",
    "Marche": "Centro",
    "Lazio": "Centro",
    "Abruzzo": "Sud",
    "Molise": "Sud",
    "Campania": "Sud",
    "Puglia": "Sud",
    "Basilicata": "Sud",
    "Calabria": "Sud",
    "Sicilia": "Isole",
    "Sardegna": "Isole",
}

ISTAT_2022 = "https://www.istat.it/storage/cartografia/confini_amministrativi/generalizzati/Limiti01012022_g.zip"
ISTAT_FILES = {
    "Com01012022_g_WGS84.dbf": "62d5dad2cce4e862d9031b4dfef8b82d9864f4b629865fb9a4566c3b0dd74730",
    "ProvCM01012022_g_WGS84.dbf": "2ad8e69cc6075ee8e776e2e00972ca5fc5bcdb3b2dc4b4b05a54c2f4a8942f40",
    "Reg01012022_g_WGS84.dbf": "22559d4320cb70dbdcfcd8ba9bbd1c145516c16d729c4da6e63a2dae1cc4929a",
}


def _istat_table(name):
    """Legge gli attributi DBF dell'archivio ISTAT, verificandone l'integrità."""
    data = (ROOT / "data/raw" / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != ISTAT_FILES[name]:
        raise ValueError(f"Tabella ISTAT alterata: {name}")
    count, header_length, record_length = struct.unpack_from("<IHH", data, 4)
    fields = [
        (data[i : i + 11].split(b"\0", 1)[0].decode("ascii"), data[i + 16])
        for i in range(32, header_length - 1, 32)
    ]
    for i in range(count):
        record = data[header_length + i * record_length : header_length + (i + 1) * record_length]
        if record[:1] == b"*":
            continue
        offset, row = 1, {}
        for field, length in fields:
            row[field] = record[offset : offset + length].decode("utf-8").strip()
            offset += length
        yield row


def _province_regions():
    regions = {
        row["COD_REG"]: row["DEN_REG"] for row in _istat_table("Reg01012022_g_WGS84.dbf")
    }
    # Le denominazioni nei due portali differiscono soltanto nella grafia.
    region_aliases = {"Emilia-Romagna": "Emilia Romagna", "Friuli Venezia Giulia": "Friuli-Venezia Giulia"}
    result = {}
    for row in _istat_table("ProvCM01012022_g_WGS84.dbf"):
        region = regions[row["COD_REG"]]
        region = region_aliases.get(region, region)
        if region not in REGIONS or row["DEN_UTS"] in result:
            raise ValueError("Classificazione ISTAT delle province non univoca")
        result[row["DEN_UTS"]] = region
    # Varianti testuali esplicite riscontrate nella fonte del Senato.
    for alias, official in {
        "Massa-Carrara": "Massa Carrara",
        "Verbano Cusio Ossola": "Verbano-Cusio-Ossola",
        "Monza e Brianza": "Monza e della Brianza",
    }.items():
        result[alias] = result[official]
    return result


def _rows(path, report_path):
    if not path.exists():
        return []
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if (
        report.get("status") != "ok"
        or report.get("sha256") != hashlib.sha256(path.read_bytes()).hexdigest()
    ):
        raise ValueError(f"Snapshot geografico non valido: {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]


def _one(values):
    values = {value for value in values if value}
    return next(iter(values)) if len(values) == 1 else None


def add_senate_geography(graph, rows=None, reference_date=date(2022, 1, 1)):
    if rows is None:
        rows = _rows(
            ROOT / "data/raw/senato-geography.json",
            ROOT / "reports/generated/senato-geography-report.json",
        )
    with (ROOT / "data/reference/countries-2022.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        countries = {row["nome"]: row for row in csv.DictReader(stream)}
    province_regions = _province_regions() if reference_date == date(2022, 1, 1) else {}
    people, mandates = (
        defaultdict(lambda: defaultdict(set)),
        defaultdict(lambda: defaultdict(set)),
    )
    for row in rows:
        person = uri("person", row["person"]["value"])
        mandate = uri("mandate", row["mandate"]["value"])
        for field in ("birthCountry", "birthProvince", "birthCity"):
            if row.get(field):
                people[person][field].add(row[field]["value"])
        for field in ("electionRegion", "mandateType"):
            if row.get(field):
                mandates[mandate][field].add(row[field]["value"])
    for person, fields in people.items():
        if (person, RDF.type, KE.Person) not in graph:
            continue
        for key, prop in [
            ("birthCountry", KE.birthCountrySource),
            ("birthProvince", KE.birthProvinceSource),
            ("birthCity", KE.birthCitySource),
        ]:
            for value in fields[key]:
                graph.add((person, prop, Literal(value)))
        country_name = _one(fields["birthCountry"])
        country = countries.get(country_name)
        if not country:
            continue
        province_name = _one(fields["birthProvince"])
        region_name = province_regions.get(province_name) if country_name == "Italia" else None
        if region_name:
            region = uri("region", region_name)
            graph.add((region, RDF.type, KE.Region))
            graph.add((region, RDFS.label, Literal(region_name, lang="it")))
            graph.add((region, KE.regionMacroarea, Literal(REGIONS[region_name])))
            graph.add((region, DCTERMS.source, URIRef(ISTAT_2022)))
            graph.add((person, KE.birthRegion, region))
            graph.add((person, KE.macroarea, Literal(REGIONS[region_name])))
        country_uri = URIRef(country["iri"])
        graph.add((person, KE.birthCountry, country_uri))
        graph.add((country_uri, RDFS.label, Literal(country_name, lang="it")))
        graph.add(
            (
                person,
                KE.birthCategory,
                Literal("Italia" if country_name == "Italia" else "Estero"),
            )
        )
        if reference_date == date(2022, 1, 1) and country["ue_al_2022"] in ("si", "no"):
            eu_category = "Italia (UE)" if country_name == "Italia" else ("UE" if country["ue_al_2022"] == "si" else "Extra UE")
            graph.add(
                (
                    person,
                    KE.euCategory,
                    Literal(eu_category),
                )
            )
        if country_name != "Italia":
            graph.add((person, KE.macroarea, Literal("Estero")))
    for mandate, fields in mandates.items():
        if (mandate, RDF.type, KE.Mandate) not in graph:
            continue
        for value in fields["electionRegion"]:
            graph.add((mandate, KE.electionRegionSource, Literal(value)))
        for value in fields["mandateType"]:
            graph.add((mandate, KE.mandateTypeSource, Literal(value)))
        region_name = _one(fields["electionRegion"])
        mandate_type = _one(fields["mandateType"])
        if region_name in REGIONS and reference_date == date(2022, 1, 1):
            region = uri("region", region_name)
            graph.add((region, RDF.type, KE.Region))
            graph.add((region, RDFS.label, Literal(region_name, lang="it")))
            graph.add((region, KE.regionMacroarea, Literal(REGIONS[region_name])))
            graph.add(
                (
                    region,
                    DCTERMS.source,
                    URIRef(ISTAT_2022),
                )
            )
            graph.add((mandate, KE.electionRegion, region))
            graph.add((mandate, KE.electionStatus, Literal("confrontabile")))
        elif mandate_type and "vita" in mandate_type.lower():
            graph.add((mandate, KE.electionStatus, Literal("non applicabile")))
        elif region_name and region_name not in REGIONS:
            graph.add(
                (
                    mandate,
                    KE.electionStatus,
                    Literal("territorio non riconducibile a una regione"),
                )
            )
        else:
            graph.add((mandate, KE.electionStatus, Literal("non determinabile")))
