# Modello RDF

Il namespace di sviluppo `https://example.org/due-camere/` non è un dominio pubblicato. L'ontologia `ontology/parliament.ttl` distingue persona, mandato, gruppo, adesione, procedimento, lettura, voto e classificazione politica. `ke:Person` specializza `foaf:Person`; `hasReading` e `isReadingOf` sono inverse. Le classificazioni sono datate e documentate, senza inferire convinzioni personali.

Gli IRI locali derivano da identificativi delle fonti, non dal solo nome. Le relazioni Wikidata conservano evidenza e criterio. Una lettura può essere condivisa da atti abbinati senza affermare che le versioni del testo siano identiche. Le proprietà multivalore non sono dichiarate funzionali.

Il TriG contiene `graph/ontology`, `graph/integrated` e `graph/aggregates`. Le risposte originali rimangono in JSON separati in `data/raw`; non vengono aggiunte al grafo canonico per evitare doppi conteggi. La fixture e i dati reali hanno file separati. La modalità GraphDB carica copie in grafi versionati, identificati dall'hash del TriG.

`ontology/shapes.ttl` valida il grafo integrato esplicito, non la chiusura inferita. I test provano in locale l'inversa OWL RL; il test GraphDB verifica separatamente una deduzione RDFS. Vedi `mapping.md` e `limiti.md` per le proprietà effettivamente alimentate e quelle ancora incomplete.
