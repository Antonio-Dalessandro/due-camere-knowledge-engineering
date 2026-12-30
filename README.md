# Due Camere, un Parlamento

Progetto di Knowledge Engineering sulla XVIII legislatura: integra dati istituzionali di Camera e Senato con collegamenti controllati a Wikidata, li rappresenta in RDF e offre interrogazioni e un'interfaccia locale. Il progetto è utilizzabile, ma **non tutte le analisi previste sono complete**: leggere [limiti](docs/limiti.md) prima di interpretare i risultati.

## Avvio in Windows

Aprire PowerShell nella cartella `PROGETTO`. Con le dipendenze già presenti in questa macchina:

```powershell
$env:PYTHONPATH='vendor'
$env:KE_MODE='real'
python -m app
```

Aprire http://127.0.0.1:5000 . Per fermare il server premere `Ctrl+C`. Per ripartire su un'altra macchina, installare Python 3.10+ e le dipendenze di `requirements.txt` in un ambiente virtuale. L'app usa dati reali per impostazione predefinita; la modalità `fixture`, da selezionare esplicitamente, usa soltanto dati inventati per i test e non va mescolata con quella reale.

Il dataset da importare manualmente in GraphDB è `data/processed/real.trig`: contiene ontologia, dati integrati e aggregati in grafi distinti. È un risultato della pipeline, non l'intero progetto: codice, query, ontologia, controlli, documentazione e dati grezzi sono conservati nelle rispettive cartelle. L'export contiene dati parziali e non è una pubblicazione ufficiale.

**Dopo un clone:** gli archivi in `data/raw`, il grafo in `data/processed`, i report generati e le dipendenze in `vendor` sono esclusi dal repository. La modalità reale non può partire né essere ricostruita da un clone privo di questi file: occorre procurarsi gli snapshot documentati in [fonti](docs/fonti.md) e i relativi report di acquisizione, oppure trasferirli dalla copia locale esistente. Installare inoltre le dipendenze da `requirements.txt`. I dati fixture, inclusi nei test, sono sintetici e non sostituiscono le fonti reali.

## Usare il repository GraphDB locale

Il caricamento seguente aggiunge grafi identificati dall'hash dello snapshot e non cancella i grafi già presenti nel repository. La UI userà solo i grafi registrati nell'ultimo caricamento riuscito:

```powershell
$env:PYTHONPATH='vendor'
$env:KE_GRAPHDB_ENDPOINT='http://127.0.0.1:7200/repositories/Progetto-KE'
python -m pipeline load --mode real
$env:KE_BACKEND='graphdb'
$env:KE_MODE='real'
python -m app
```

Se si usa l'import manuale in GraphDB, un vecchio grafo con lo stesso nome potrebbe contenere dati precedenti: verificare i contesti nel Workbench. Lo script usa grafi versionati, i cui IRI sono in `reports/generated/graphdb-load.json`; non modifica quelli caricati prima. In modalità `local` l'app legge il file TriG, senza bisogno di GraphDB. Vedi [esecuzione](docs/esecuzione.md).

Dopo aver ricostruito `real.trig`, ripetere il caricamento GraphDB: l'app rifiuta uno snapshot GraphDB il cui hash non corrisponda al file locale, evitando di mostrare risultati precedenti come se fossero aggiornati.

## Ricostruire e verificare

```powershell
$env:PYTHONPATH='vendor'
python -m pipeline transform --mode real --full --date 2022-01-01
python -m pipeline validate --mode real
python -m pytest -q
```

La trasformazione usa gli snapshot locali e rigenera `real.trig` e gli aggregati. `python -m pipeline enrich` interroga Wikidata per gli identificativi; `python -m pipeline.wikidata_api` acquisisce le dichiarazioni biografiche per le identità già confermate. Entrambi usano cache e le richieste possono fallire o risultare parziali: consultare i report e [esecuzione](docs/esecuzione.md). `all` esegue soltanto la trasformazione della modalità scelta, non scarica le fonti.

Per ripetere la ricognizione limitata del laboratorio ELI-DL della Camera usare `python -m pipeline.eli_probe`; il risultato è in `reports/generated/eli-lab-coverage.json` e non viene importato automaticamente nel grafo. I riscontri sugli stati e le trasmissioni Camera sono in `reports/generated/camera-iterations-quality.json`. Gli iter sono ricostruiti retrospettivamente e possono includere eventi successivi alla fotografia parlamentare del 2022.

La trasformazione reale completa richiede anche il riscontro degli URI degli iter e delle loro fasi: `python -m pipeline.senate_iter_sources` interroga l'endpoint del Senato e registra risposta e report. Se il riscontro attuale non coincide con lo snapshot storico, interrompe l'operazione invece di introdurre collegamenti incerti. I titoli differenti sono mostrati sulle rispettive letture.

Gli snapshot reali sono destinati a uso locale: verificare le licenze delle singole distribuzioni prima di redistribuirli. L'app è un server di sviluppo locale, non un servizio pubblico.

Per iniziare a interrogare i grafi caricati, vedere gli [esempi SPARQL](docs/interrogazioni.md).
