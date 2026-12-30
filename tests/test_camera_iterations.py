from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, XSD

from pipeline.camera_iterations import add_camera_iterations
from pipeline.camera_votes import DC, OCD
from pipeline.core import ID, KE


def example(camera_start="2018-03-23", approval="Approvato", previous_end=False):
    graph, acts, states, transmissions = (Graph() for _ in range(4))
    reading = URIRef("https://example.test/reading")
    act = URIRef("https://example.test/act")
    state = URIRef("https://example.test/state")
    transmission = URIRef("https://example.test/transmission")
    vote = URIRef("https://example.test/vote")
    for triple in [
        (reading, RDF.type, KE.Reading),
        (reading, KE.inChamber, ID.camera),
        (reading, KE.cameraActSource, act),
        (reading, KE.startDate, Literal("2018-03-23", datatype=XSD.date)),
        (reading, KE.startType, Literal("presentato")),
        (reading, KE.statusDate, Literal("2022-03-10", datatype=XSD.date)),
        (reading, KE.hasVote, vote),
        (vote, KE.voteDate, Literal("2022-03-10", datatype=XSD.date)),
        (vote, KE.voteOutcome, Literal("approvato")),
    ]:
        graph.add(triple)
    if previous_end:
        graph.add((reading, KE.endDate, Literal("2022-03-10", datatype=XSD.date)))
        graph.add((reading, KE.conclusionType, Literal("votazione finale approvata")))
    for triple in [
        (act, RDF.type, OCD.atto),
        (act, DC.date, Literal(camera_start)),
        (act, OCD.rif_statoIter, state),
        (act, OCD.rif_trasmissione, transmission),
    ]:
        acts.add(triple)
    for triple in [
        (state, RDF.type, OCD.statoIter),
        (state, DC.date, Literal("2022-03-10")),
        (state, DC.title, Literal(approval)),
    ]:
        states.add(triple)
    for triple in [
        (transmission, RDF.type, OCD.trasmissione),
        (transmission, DC.date, Literal("2022-03-11")),
        (transmission, DC.title, Literal("Trasmesso")),
    ]:
        transmissions.add(triple)
    report = add_camera_iterations(
        graph, acts, states, transmissions, write_report=False
    )
    return graph, reading, state, transmission, report


def test_official_events_and_supported_end_date():
    graph, reading, state, transmission, report = example()
    event = graph.value(reading, KE.cameraRecordedState)
    assert (event, DCTERMS.source, state) in graph
    event = graph.value(reading, KE.cameraReportedTransmission)
    assert (event, DCTERMS.source, transmission) in graph
    assert str(graph.value(reading, KE.endDate)) == "2022-03-10"
    assert report["duration_eligible"] == 1


def test_mismatching_dates_do_not_create_end_date():
    graph, reading, _, _, report = example(camera_start="2013-09-13", previous_end=True)
    assert (reading, KE.startDateMismatch, Literal(True)) in graph
    assert not list(graph.objects(reading, KE.endDate))
    assert not list(graph.objects(reading, KE.conclusionType))
    assert report["duration_eligible"] == 0


def test_nonapproval_does_not_create_end_date():
    graph, reading, _, _, report = example(approval="In discussione")
    assert not list(graph.objects(reading, KE.endDate))
    assert report["duration_eligible"] == 0
