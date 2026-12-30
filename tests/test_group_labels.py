from datetime import date
from rdflib import Graph, RDF, Literal
from rdflib.namespace import RDFS
from pipeline.core import KE, uri
from pipeline.group_labels import add_senate_group_labels, add_camera_group_labels


def row(name, start, end):
    return {
        "group": {"value": "http://dati.senato.it/gruppo/1"},
        "name": {"value": name},
        "start": {"value": start},
        "end": {"value": end},
    }


def test_group_labels_do_not_choose_between_conflicting_names():
    g = Graph()
    group = uri("group", "http://dati.senato.it/gruppo/1")
    g.add((group, RDF.type, KE.ParliamentaryGroup))
    at = date(2022, 1, 1)
    old = row("vecchio", "2018-01-01", "2020-01-01")
    current = row("attuale", "2020-01-01", "2023-01-01")
    add_senate_group_labels(g, at, [old, current])
    assert (group, RDFS.label, Literal("attuale", lang="it")) in g
    g.remove((group, RDFS.label, None))
    add_senate_group_labels(
        g, at, [current, row("ambiguo", "2021-01-01", "2023-01-01")]
    )
    assert (group, RDFS.label, None) not in g


def test_camera_group_label_retains_observation_date_and_rejects_conflict():
    g = Graph()
    source_group = "http://dati.camera.it/ocd/gruppoParlamentare.rdf/gr3070"
    group = uri("group", source_group)
    g.add((group, RDF.type, KE.ParliamentaryGroup))
    record = {
        "group_uri": source_group,
        "name": "LIBERI E UGUALI",
        "observed_at": "2022-01-10",
        "source": "https://www.camera.it/leg18/410?idSeduta=0624",
    }
    add_camera_group_labels(g, date(2022, 1, 1), [record])
    assert (
        group,
        RDFS.label,
        Literal("LIBERI E UGUALI (fonte 10/01/2022)", lang="it"),
    ) in g
    g.remove((group, RDFS.label, None))
    add_camera_group_labels(
        g, date(2022, 1, 1), [record, {**record, "name": "Nome discordante"}]
    )
    assert (group, RDFS.label, None) not in g
