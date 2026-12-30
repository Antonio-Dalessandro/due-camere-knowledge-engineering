from rdflib import Graph, Literal, RDF
from rdflib.namespace import XSD
from pipeline.core import KE, uri
from pipeline.votes import add_senate_votes


def row(phase, vote, label, date, yes="5", no="2", abstain="0"):
    fields = {
        "ddl": phase,
        "vote": vote,
        "label": label,
        "date": date,
        "yes": yes,
        "no": no,
        "abstain": abstain,
    }
    return {key: {"value": value} for key, value in fields.items() if value is not None}


def test_only_final_votes_with_matching_date_and_complete_counts():
    g = Graph()
    phase = "http://example.test/phase"
    reading = uri("reading-senato", phase)
    g.add((reading, RDF.type, KE.Reading))
    g.add((reading, KE.statusDate, Literal("2022-01-03", datatype=XSD.date)))
    rows = [
        row(phase, "http://example.test/final", "Votazione finale", "2022-01-03"),
        row(phase, "http://example.test/amend", "Emendamento 1", "2022-01-03"),
        row(phase, "http://example.test/other", "Votazione finale", "2022-01-04"),
    ]
    result = add_senate_votes(g, rows, write_report=False)
    assert result["reading_links"] == 1
    vote = next(g.objects(reading, KE.hasVote))
    assert int(g.value(vote, KE.abstainCount)) == 0
    assert len(set(g.subjects(RDF.type, KE.Vote))) == 1
    h = Graph()
    h.add((reading, RDF.type, KE.Reading))
    h.add((reading, KE.statusDate, Literal("2022-01-03", datatype=XSD.date)))
    result = add_senate_votes(
        h,
        [row(phase, "v", "Votazione finale", "2022-01-03", abstain=None)],
        write_report=False,
    )
    assert result["incomplete_readings"] == 1 and (reading, KE.hasVote, None) not in h


def test_senate_conflicting_source_counts_are_excluded():
    g = Graph()
    phase = "http://example.test/phase"
    reading = uri("reading-senato", phase)
    g.add((reading, RDF.type, KE.Reading))
    g.add((reading, KE.statusDate, Literal("2022-01-03", datatype=XSD.date)))
    rows = [
        row(
            phase, "http://example.test/vote", "Votazione finale", "2022-01-03", yes="5"
        ),
        row(
            phase, "http://example.test/vote", "Votazione finale", "2022-01-03", yes="6"
        ),
    ]
    result = add_senate_votes(g, rows, write_report=False)
    assert result["incomplete_readings"] == 1
    assert (reading, KE.hasVote, None) not in g


def test_end_date_requires_approved_status_and_typed_start():
    g = Graph()
    phase = "http://example.test/phase2"
    reading = uri("reading-senato", phase)
    g.add((reading, RDF.type, KE.Reading))
    g.add((reading, KE.statusDate, Literal("2022-01-03", datatype=XSD.date)))
    g.add((reading, KE.startDate, Literal("2022-01-01", datatype=XSD.date)))
    g.add((reading, KE.startType, Literal("presentato")))
    g.add((reading, KE.recordedStatus, Literal("approvato")))
    add_senate_votes(
        g,
        [row(phase, "http://example.test/v", "Votazione finale", "2022-01-03")],
        write_report=False,
    )
    assert (reading, KE.endDate, Literal("2022-01-03", datatype=XSD.date)) in g
    h = Graph()
    h.add((reading, RDF.type, KE.Reading))
    h.add((reading, KE.statusDate, Literal("2022-01-03", datatype=XSD.date)))
    h.add((reading, KE.startDate, Literal("2022-01-01", datatype=XSD.date)))
    h.add((reading, KE.recordedStatus, Literal("approvato")))
    add_senate_votes(
        h,
        [row(phase, "http://example.test/v", "Votazione finale", "2022-01-03")],
        write_report=False,
    )
    assert (reading, KE.endDate, None) not in h


def test_camera_vote_requires_matching_official_act_final_flag_and_date():
    from rdflib import URIRef
    from rdflib.namespace import DCTERMS
    from pipeline.camera_votes import DC, OCD, add_camera_votes
    from pipeline.core import ID

    integrated = Graph()
    reading = URIRef("https://example.test/reading")
    act = URIRef("http://dati.camera.it/ocd/attocamera.rdf/ac18_123-B")
    source_vote = URIRef("http://dati.camera.it/ocd/votazione.rdf/vs18_1_001")
    integrated.add((reading, RDF.type, KE.Reading))
    integrated.add((reading, KE.inChamber, ID.camera))
    integrated.add((reading, KE.officialIdentifier, Literal("C 123-B")))
    integrated.add((reading, KE.statusDate, Literal("2022-01-03", datatype=XSD.date)))
    acts, votes = Graph(), Graph()
    acts.add((act, RDF.type, OCD.atto))
    acts.add((act, DC.identifier, Literal("123-B")))
    votes.add((source_vote, OCD.rif_attoCamera, act))
    votes.add((source_vote, OCD.votazioneFinale, Literal(1)))
    votes.add((source_vote, DC.date, Literal("20220103")))
    for prop, count in ((OCD.favorevoli, 12), (OCD.contrari, 3), (OCD.astenuti, 1)):
        votes.add((source_vote, prop, Literal(count)))
    result = add_camera_votes(integrated, acts, votes, write_report=False)
    assert result["matched_readings"] == 1
    vote = next(integrated.objects(reading, KE.hasVote))
    assert (vote, DCTERMS.source, source_vote) in integrated
    assert (vote, KE.yesCount, Literal(12, datatype=XSD.integer)) in integrated

    wrong_date = Graph()
    for triple in integrated:
        if triple[0] == reading and triple[1] in (
            RDF.type,
            KE.inChamber,
            KE.officialIdentifier,
        ):
            wrong_date.add(triple)
    wrong_date.add((reading, KE.statusDate, Literal("2022-01-04", datatype=XSD.date)))
    result = add_camera_votes(wrong_date, acts, votes, write_report=False)
    assert result["matched_readings"] == 0
    assert (reading, KE.hasVote, None) not in wrong_date

    votes.remove((source_vote, OCD.votazioneFinale, None))
    votes.add((source_vote, OCD.votazioneFinale, Literal(0)))
    empty = Graph()
    for triple in wrong_date:
        if triple[1] != KE.statusDate:
            empty.add(triple)
    empty.add((reading, KE.statusDate, Literal("2022-01-03", datatype=XSD.date)))
    assert (
        add_camera_votes(empty, acts, votes, write_report=False)["matched_readings"]
        == 0
    )
    votes.remove((source_vote, OCD.votazioneFinale, None))
    votes.add((source_vote, OCD.votazioneFinale, Literal(1)))
    votes.add((source_vote, OCD.favorevoli, Literal(99)))
    assert (
        add_camera_votes(empty, acts, votes, write_report=False)["matched_readings"]
        == 0
    )


def test_official_camera_vote_page_checks_act_date_and_counts():
    import pytest
    from pipeline.verify_camera_votes import parse_vote_page

    html = """<h1>Votazione finale nominale n.1</h1><h2>del <strong>8/2/2022</strong></h2>
    <h3>Progetto di legge n. 3156-B</h3><div id="tabellaVotazioneFinale">
    <p class="label">FAVOREVOLI</p><p class="label">468</p>
    <p class="label">CONTRARI</p><p class="label">1</p>
    <p class="label">ASTENUTI</p><p class="label">6</p></div><div id="containerMFC"></div>"""
    assert parse_vote_page(html, "3156-B") == {
        "date": "2022-02-08",
        "counts": [468, 1, 6],
    }
    with pytest.raises(ValueError):
        parse_vote_page(html, "2")
    with pytest.raises(ValueError):
        parse_vote_page(html, "3156")
