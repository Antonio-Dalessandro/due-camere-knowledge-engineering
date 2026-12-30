from rdflib import Graph, RDF, Literal
from pipeline.core import KE, uri
from pipeline.geography import add_senate_geography


def row(person, mandate, **values):
    fields = {"person": person, "mandate": mandate, **values}
    return {name: {"value": value} for name, value in fields.items()}


def test_territorial_data_keeps_unknown_and_non_applicable():
    g = Graph()
    for value in ("a", "b", "c"):
        g.add((uri("person", "person/" + value), RDF.type, KE.Person))
        g.add((uri("mandate", "mandate/" + value), RDF.type, KE.Mandate))
    rows = [
        row(
            "person/a",
            "mandate/a",
            birthCountry="Italia",
            electionRegion="Lazio",
            mandateType="elettivo",
        ),
        row(
            "person/b",
            "mandate/b",
            birthCountry="Argentina",
            electionRegion="EUROPA",
            mandateType="elettivo",
        ),
        row(
            "person/c",
            "mandate/c",
            birthCountry="paese sconosciuto",
            mandateType="a vita",
        ),
    ]
    add_senate_geography(g, rows)
    assert (uri("person", "person/a"), KE.euCategory, Literal("Italia (UE)")) in g
    assert (uri("person", "person/b"), KE.euCategory, Literal("Extra UE")) in g
    assert (uri("person", "person/c"), KE.euCategory, None) not in g
    assert (
        uri("mandate", "mandate/a"),
        KE.electionStatus,
        Literal("confrontabile"),
    ) in g
    assert (
        uri("mandate", "mandate/b"),
        KE.electionStatus,
        Literal("territorio non riconducibile a una regione"),
    ) in g
    assert (
        uri("mandate", "mandate/c"),
        KE.electionStatus,
        Literal("non applicabile"),
    ) in g


def test_conflicting_countries_are_not_classified():
    g = Graph()
    person = uri("person", "p")
    mandate = uri("mandate", "m")
    g.add((person, RDF.type, KE.Person))
    g.add((mandate, RDF.type, KE.Mandate))
    add_senate_geography(
        g,
        [row("p", "m", birthCountry="Italia"), row("p", "m", birthCountry="Argentina")],
    )
    assert (person, KE.birthCategory, None) not in g


def test_territory_query_uses_only_comparable_regions():
    from datetime import date
    from pipeline.core import ROOT, snapshot, select
    from rdflib import Namespace

    ex = Namespace("https://example.org/due-camere/fixture/")
    g = Graph().parse(ROOT / "tests/fixtures/parliament.ttl", format="turtle")
    snapshot(g, date(2022, 1, 1))
    rows = {r.chamber: r for r in select(g, "queries/analysis/territory.rq")}
    assert (
        int(rows[ex.camera].total),
        int(rows[ex.camera].valid),
        int(rows[ex.camera].outsideCount),
    ) == (2, 1, 0)
    assert (
        int(rows[ex.senato].total),
        int(rows[ex.senato].valid),
        int(rows[ex.senato].outsideCount),
    ) == (1, 1, 1)


def test_geographic_reference_is_not_extended_to_other_dates():
    from datetime import date

    g = Graph()
    person = uri("person", "p")
    mandate = uri("mandate", "m")
    g.add((person, RDF.type, KE.Person))
    g.add((mandate, RDF.type, KE.Mandate))
    add_senate_geography(
        g,
        [row("p", "m", birthCountry="Argentina", electionRegion="Lazio")],
        reference_date=date(2010, 1, 1),
    )
    assert (person, KE.euCategory, None) not in g
    assert (mandate, KE.electionRegion, None) not in g


def test_senate_birth_region_uses_unambiguous_istat_2022_province():
    g = Graph()
    for code in ("a", "b", "c", "d"):
        g.add((uri("person", code), RDF.type, KE.Person))
        g.add((uri("mandate", code), RDF.type, KE.Mandate))
    add_senate_geography(
        g,
        [
            row("a", "a", birthCountry="Italia", birthProvince="Massa-Carrara"),
            row("b", "b", birthCountry="Italia", birthProvince="Monza e Brianza"),
            row("c", "c", birthCountry="Italia", birthProvince="Roma"),
            row("c", "c", birthCountry="Italia", birthProvince="Milano"),
            row("d", "d", birthCountry="Argentina", birthProvince="Roma"),
        ],
    )
    assert (uri("person", "a"), KE.birthRegion, uri("region", "Toscana")) in g
    assert (uri("person", "b"), KE.birthRegion, uri("region", "Lombardia")) in g
    assert (uri("person", "c"), KE.birthRegion, None) not in g
    assert (uri("person", "d"), KE.birthRegion, None) not in g


def test_camera_election_coverage_is_mapped_conservatively():
    from pipeline.camera_elections import _region_for_coverage

    assert _region_for_coverage("LOMBARDIA 3 - 02") == "Lombardia"
    assert _region_for_coverage("EMILIA-ROMAGNA - 04") == "Emilia Romagna"
    assert (
        _region_for_coverage("TRENTINO-ALTO ADIGE/SÜDTIROL - 01")
        == "Trentino-Alto Adige"
    )
    assert _region_for_coverage("EUROPA") is None
    assert _region_for_coverage("LAZIO E TOSCANA") is None


def test_camera_birth_place_checks_province_and_birth_date():
    from datetime import date
    from pipeline.camera_cards import CardParser, _birth_region, _card_date

    parser = CardParser()
    parser.feed(
        "<li><span>DATA DI NASCITA</span><strong>25 Settembre 1974</strong></li>"
        "<li><span>COMUNE DI NASCITA</span><strong>MACERATA</strong></li>"
    )
    assert _card_date(next(iter(parser.fields["DATA DI NASCITA"]))) == date(1974, 9, 25)
    places = {
        "macerata": {("Marche", "macerata", "043023")},
        "bettola": {("Emilia Romagna", "piacenza", "033004")},
        "citta di castello": {("Umbria", "perugia", "054013")},
        "bolzano": {("Trentino-Alto Adige", "bolzano", "021008")},
    }
    assert _birth_region("MACERATA", places) == "Marche"
    assert _birth_region("BETTOLA (PIACENZA)", places) == "Emilia Romagna"
    assert _birth_region("BETTOLA (ARGENTINA)", places) is None
    assert _birth_region("BETTOLA", places) is None
    assert _birth_region("CITTA' DI CASTELLO (PERUGIA)", places) == "Umbria"
    assert _birth_region("BOLZANO/BOZEN (BOLZANO)", places) == "Trentino-Alto Adige"
    places["macerata"].add(("Marche", "macerata", "other-code"))
    assert _birth_region("MACERATA", places) is None


def test_official_istat_utf8_accents_are_reconciled():
    from pipeline.camera_cards import _birth_region, _municipalities

    places = _municipalities()
    assert _birth_region("CANTU' (COMO)", places) == "Lombardia"
    assert _birth_region("FORLI' (FORLÌ-CESENA)", places) == "Emilia Romagna"


def test_camera_birth_categories_require_verified_territory(monkeypatch, tmp_path):
    import hashlib
    import json
    from datetime import date
    from pipeline import camera_cards as cards

    raw = tmp_path / "data/raw"
    card_root = raw / "camera-cards"
    card_root.mkdir(parents=True)
    reference = tmp_path / "data/reference"
    reference.mkdir(parents=True)
    (reference / "countries-2022.csv").write_text(
        "nome,iri,ue_al_2022\nItalia,http://www.wikidata.org/entity/Q38,si\nGermania,http://www.wikidata.org/entity/Q183,si\n",
        encoding="utf-8",
    )
    rows, manifest = [], {}
    for code, town in [
        ("1", "ROMA"),
        ("2", "BERLINO (GERMANIA)"),
        ("3", "LOCALITA (SCONOSCIUTO)"),
    ]:
        source = f"http://dati.camera.it/ocd/persona.rdf/p{code}"
        rows.append(
            {
                "person": {"value": source},
                "deputy": {
                    "value": f"http://dati.camera.it/ocd/deputato.rdf/d{code}_18"
                },
                "birth": {"value": "19800102"},
            }
        )
        text = f"<li><span>DATA DI NASCITA</span><strong>2 Gennaio 1980</strong></li><li><span>COMUNE DI NASCITA</span><strong>{town}</strong></li>"
        content = text.encode("utf-8")
        (card_root / f"{code}.html").write_bytes(content)
        manifest[code] = {"sha256": hashlib.sha256(content).hexdigest()}
    (raw / "camera-extract.json").write_text(
        json.dumps({"results": {"bindings": rows}}), encoding="utf-8"
    )
    (card_root / "manifest.json").write_text(
        json.dumps({"cards": manifest}), encoding="utf-8"
    )
    monkeypatch.setattr(cards, "ROOT", tmp_path)
    monkeypatch.setattr(cards, "CARD_ROOT", card_root)
    monkeypatch.setattr(
        cards, "_municipalities", lambda: {"roma": {("Lazio", "roma", "058091")}}
    )
    g = Graph()
    for row in rows:
        g.add((uri("person", row["person"]["value"]), RDF.type, KE.Person))
    cards.add_camera_births(g, reference_date=date(2022, 1, 1))
    people = [uri("person", row["person"]["value"]) for row in rows]
    assert (people[0], KE.birthCategory, Literal("Italia")) in g
    assert (people[0], KE.euCategory, Literal("Italia (UE)")) in g
    assert (people[1], KE.birthCategory, Literal("Estero")) in g
    assert (people[1], KE.euCategory, Literal("UE")) in g
    assert (people[2], KE.birthCategory, None) not in g
