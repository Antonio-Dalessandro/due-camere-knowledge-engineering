# Interrogazioni SPARQL in GraphDB

Aprire GraphDB, selezionare il repository `Progetto-KE`, entrare nella sezione SPARQL e incollare una query alla volta. Questi esempi interrogano il grafo integrato caricato dalla pipeline in questa installazione. Un caricamento successivo genera un nuovo IRI: sostituirlo con `graphs.integrated.uri` in `reports/generated/graphdb-load.json`. La clausola GRAPH evita di mescolare lo snapshot aggiornato con i grafi importati in precedenza. Le query sono esplorative: per interpretare correttamente i risultati leggere `limiti.md`.

## Persone attive per Camera

```sparql
PREFIX ke: <https://example.org/due-camere/ontology/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?camera (COUNT(DISTINCT ?persona) AS ?persone) WHERE {
  GRAPH <https://example.org/due-camere/snapshots/0b39dfd5b3de75796ef03a4936e7c64ff9cd8063b102a46f5709f3a8896175f0/integrated> {
    ?mandato a ke:Mandate; ke:hasPerson ?persona;
      ke:inChamber ?ramo; ke:activeAtSnapshot true.
    ?ramo rdfs:label ?camera.
  }
} GROUP BY ?camera ORDER BY ?camera
```

La fotografia predefinita è il 1° gennaio 2022; i mandati incerti sono esclusi.

## Professioni più frequenti

```sparql
PREFIX ke: <https://example.org/due-camere/ontology/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?camera ?professione (COUNT(DISTINCT ?persona) AS ?persone) WHERE {
  GRAPH <https://example.org/due-camere/snapshots/0b39dfd5b3de75796ef03a4936e7c64ff9cd8063b102a46f5709f3a8896175f0/integrated> {
    ?mandato a ke:Mandate; ke:hasPerson ?persona;
      ke:inChamber ?ramo; ke:activeAtSnapshot true.
    ?ramo rdfs:label ?camera.
    ?persona ke:profession ?professione.
  }
} GROUP BY ?camera ?professione ORDER BY DESC(?persone) LIMIT 25
```

I valori provengono da Wikidata e sono multivalore; l'acquisizione riguarda le sole identità confermate, i valori disponibili non sono necessariamente completi né rappresentano necessariamente la situazione nel 2022.

## Voti finali disponibili

```sparql
PREFIX ke: <https://example.org/due-camere/ontology/>
SELECT ?lettura ?data ?favorevoli ?contrari ?astenuti WHERE {
  GRAPH <https://example.org/due-camere/snapshots/0b39dfd5b3de75796ef03a4936e7c64ff9cd8063b102a46f5709f3a8896175f0/integrated> {
    ?lettura ke:hasVote ?voto.
    ?voto ke:voteDate ?data; ke:yesCount ?favorevoli;
      ke:noCount ?contrari; ke:abstainCount ?astenuti.
  }
} ORDER BY ?data
```

I voti effettivamente acquisiti sono del Senato e alcune letture possono essere condivise fra atti abbinati. Non costituiscono un confronto completo fra le due Camere.
