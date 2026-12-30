"""Acquisisce schede pubbliche della Camera e riconcilia i comuni di nascita."""

import csv
import hashlib
import json
import re
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from html.parser import HTMLParser

import requests
from rdflib import Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, RDFS

from .core import KE, ROOT, parse_date, uri
from .geography import REGIONS, ISTAT_2022, _istat_table

CARD_ROOT = ROOT / "data/raw/camera-cards"
MONTHS = {
    name: index
    for index, name in enumerate(
        (
            "gennaio",
            "febbraio",
            "marzo",
            "aprile",
            "maggio",
            "giugno",
            "luglio",
            "agosto",
            "settembre",
            "ottobre",
            "novembre",
            "dicembre",
        ),
        1,
    )
}


class CardParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tag = None
        self.label = ""
        self.value = ""
        self.fields = defaultdict(set)

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.label, self.value = "", ""
        elif tag in ("span", "strong"):
            self.tag = tag

    def handle_endtag(self, tag):
        if tag in ("span", "strong"):
            self.tag = None
        elif tag == "li" and self.label and self.value:
            self.fields[self.label.strip()].add(self.value.strip())

    def handle_data(self, data):
        if self.tag == "span":
            self.label += data
        elif self.tag == "strong":
            self.value += data


def _card_date(value):
    match = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", value.strip())
    if not match or match[2].lower() not in MONTHS:
        return None
    try:
        return date(int(match[3]), MONTHS[match[2].lower()], int(match[1]))
    except ValueError:
        return None


def acquire():
    rows = json.loads(
        (ROOT / "data/raw/camera-extract.json").read_text(encoding="utf-8")
    )["results"]["bindings"]
    codes = sorted(
        {row["deputy"]["value"].rsplit("/", 1)[-1][1:].split("_")[0] for row in rows}
    )
    if any(not re.fullmatch(r"[0-9]+", code) for code in codes):
        raise ValueError("Identificativo Camera non valido")
    CARD_ROOT.mkdir(parents=True, exist_ok=True)

    def fetch(code):
        path = CARD_ROOT / f"{code}.html"
        if path.exists() and path.stat().st_size:
            return code, "cached"
        url = f"https://www.camera.it/deputati/elenco/18-{code}"
        try:
            response = requests.get(
                url, headers={"User-Agent": "DueCamereKE/1.0"}, timeout=25
            )
            response.raise_for_status()
            parser = CardParser()
            parser.feed(response.text)
            if (
                len(parser.fields.get("DATA DI NASCITA", ())) != 1
                or len(parser.fields.get("COMUNE DI NASCITA", ())) != 1
            ):
                return code, "scheda incompleta"
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(response.content)
            temporary.replace(path)
            time.sleep(0.3)
            return code, "ok"
        except requests.RequestException as exc:
            return code, str(exc)

    counts = defaultdict(int)
    with ThreadPoolExecutor(max_workers=3) as executor:
        for i, (_, result) in enumerate(executor.map(fetch, codes), 1):
            counts[result] += 1
            if i % 25 == 0 or i == len(codes):
                print(f"Schede Camera {i}/{len(codes)}: {dict(counts)}", flush=True)
    write_manifest()
    return counts


def write_manifest():
    cards = {}
    for path in sorted(CARD_ROOT.glob("*.html")):
        if not path.stem.isdigit():
            continue
        cards[path.stem] = {
            "url": f"https://www.camera.it/deputati/elenco/18-{path.stem}",
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "acquired_at": datetime.fromtimestamp(
                path.stat().st_mtime, timezone.utc
            ).isoformat(),
        }
    manifest = {"source": "Camera dei deputati", "legislature": 18, "cards": cards}
    temporary = CARD_ROOT / "manifest.tmp"
    temporary.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(CARD_ROOT / "manifest.json")


def _municipalities():
    region_names = {
        row["COD_REG"]: row["DEN_REG"]
        for row in _istat_table("Reg01012022_g_WGS84.dbf")
    }
    provinces = {
        row["COD_UTS"]: row["DEN_UTS"]
        for row in _istat_table("ProvCM01012022_g_WGS84.dbf")
    }
    aliases = {
        "Emilia-Romagna": "Emilia Romagna",
        "Friuli Venezia Giulia": "Friuli-Venezia Giulia",
    }
    result = defaultdict(set)
    for row in _istat_table("Com01012022_g_WGS84.dbf"):
        region = region_names[row["COD_REG"]]
        region = aliases.get(region, region)
        if region not in REGIONS:
            raise ValueError("Regione ISTAT non riconosciuta")
        for key in ("COMUNE", "COMUNE_A"):
            if row[key] and row[key] != "-":
                result[_normalize_place(row[key])].add(
                    (
                        region,
                        _normalize_place(provinces[row["COD_UTS"]]),
                        row["PRO_COM_T"],
                    )
                )
    return result


def _normalize_place(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(c for c in value if not unicodedata.combining(c) and c not in "'’")
    return " ".join(value.split())


def _birth_region(town, places):
    # Le schede indicano la provincia tra parentesi; per i capoluoghi usano
    # il solo nome. Un paese estero tra parentesi non deve essere trattato
    # come un comune italiano omonimo.
    match = re.fullmatch(r"(.+?) \(([^()]+)\)", town.strip())
    name = match[1] if match else town
    province = _normalize_place(match[2] if match else town)
    aliases = {
        "massa-carrara": "massa carrara",
        "verbano cusio ossola": "verbano-cusio-ossola",
        "monza e brianza": "monza e della brianza",
    }
    province = aliases.get(province, province)
    # La Camera usa talvolta le due denominazioni linguistiche separate da /.
    candidates = set()
    for variant in name.split("/"):
        candidates.update(places.get(_normalize_place(variant), set()))
    candidates = {entry for entry in candidates if entry[1] == province}
    return next(iter(candidates))[0] if len(candidates) == 1 else None


def _foreign_country(town, countries):
    match = re.fullmatch(r"(.+?) \(([^()]+)\)", town.strip())
    country = countries.get(match[2].casefold()) if match else None
    return country if country and country["nome"] != "Italia" else None


def add_camera_births(graph, reference_date=date(2022, 1, 1)):
    if reference_date != date(2022, 1, 1) or not CARD_ROOT.exists():
        return
    manifest_path = CARD_ROOT / "manifest.json"
    if not manifest_path.exists():
        raise ValueError("Manifest delle schede Camera assente")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))["cards"]
    places = _municipalities()
    with (ROOT / "data/reference/countries-2022.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        countries = {row["nome"].casefold(): row for row in csv.DictReader(stream)}
    rows = json.loads(
        (ROOT / "data/raw/camera-extract.json").read_text(encoding="utf-8")
    )["results"]["bindings"]
    for row in rows:
        person_source = row["person"]["value"]
        deputy = row["deputy"]["value"].rsplit("/", 1)[-1]
        match = re.fullmatch(r"d([0-9]+)_18", deputy)
        if not match or person_source.rsplit("/", 1)[-1] != "p" + match[1]:
            continue
        path = CARD_ROOT / f"{match[1]}.html"
        if not path.exists():
            continue
        source_data = path.read_bytes()
        if (
            match[1] not in manifest
            or hashlib.sha256(source_data).hexdigest() != manifest[match[1]]["sha256"]
        ):
            raise ValueError(f"Scheda Camera non verificata: {path.name}")
        parser = CardParser()
        parser.feed(source_data.decode("utf-8", errors="replace"))
        dates = parser.fields.get("DATA DI NASCITA", set())
        towns = parser.fields.get("COMUNE DI NASCITA", set())
        source_birth = parse_date(row.get("birth", {}).get("value"))
        if (
            len(dates) != 1
            or len(towns) != 1
            or source_birth is None
            or _card_date(next(iter(dates))) != source_birth
        ):
            continue
        town = next(iter(towns))
        region_name = _birth_region(town, places)
        person = uri("person", person_source)
        if (person, RDF.type, KE.Person) not in graph:
            continue
        graph.add((person, KE.birthCitySource, Literal(town)))
        graph.add(
            (
                person,
                DCTERMS.source,
                URIRef(f"https://www.camera.it/deputati/elenco/18-{match[1]}"),
            )
        )
        if region_name is None:
            country = _foreign_country(town, countries)
            existing = set(graph.objects(person, KE.birthCategory))
            if country and (not existing or existing == {Literal("Estero")}):
                country_uri = URIRef(country["iri"])
                graph.add((person, KE.birthCountry, country_uri))
                graph.add(
                    (country_uri, RDFS.label, Literal(country["nome"], lang="it"))
                )
                graph.add((person, KE.birthCountrySource, Literal(country["nome"])))
                graph.add((person, KE.birthCategory, Literal("Estero")))
                graph.add((person, KE.macroarea, Literal("Estero")))
                if country["ue_al_2022"] in ("si", "no"):
                    category = Literal(
                        "UE" if country["ue_al_2022"] == "si" else "Extra UE"
                    )
                    existing_eu = set(graph.objects(person, KE.euCategory))
                    if not existing_eu or existing_eu == {category}:
                        graph.add((person, KE.euCategory, category))
                graph.add(
                    (
                        person,
                        KE.geographyMethod,
                        Literal(
                            "Paese indicato nella scheda Camera; appartenenza UE riferita al 2022.",
                            lang="it",
                        ),
                    )
                )
            continue
        region = uri("region", region_name)
        graph.add((region, RDF.type, KE.Region))
        graph.add((region, RDFS.label, Literal(region_name, lang="it")))
        graph.add((region, KE.regionMacroarea, Literal(REGIONS[region_name])))
        graph.add((region, DCTERMS.source, URIRef(ISTAT_2022)))
        graph.add((person, KE.birthRegion, region))
        graph.add((person, KE.macroarea, Literal(REGIONS[region_name])))
        # La scheda non esplicita il paese: questa classificazione è derivata
        # dal comune italiano univocamente riconciliato ai confini ISTAT 2022.
        categories = set(graph.objects(person, KE.birthCategory))
        if not categories or categories == {Literal("Italia")}:
            graph.add((person, KE.birthCategory, Literal("Italia")))
            eu_categories = set(graph.objects(person, KE.euCategory))
            if not eu_categories or eu_categories == {Literal("Italia (UE)")}:
                graph.add((person, KE.euCategory, Literal("Italia (UE)")))
            graph.add(
                (
                    person,
                    KE.geographyMethod,
                    Literal(
                        "Comune e provincia della scheda Camera riconciliati con ISTAT al 2022; non è una verifica dei confini alla nascita.",
                        lang="it",
                    ),
                )
            )


if __name__ == "__main__":
    import sys

    counts = acquire()
    sys.exit(0 if all(status in ("ok", "cached") for status in counts) else 1)
