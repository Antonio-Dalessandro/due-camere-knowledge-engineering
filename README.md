# Due Camere, un Parlamento

Progetto di Knowledge Engineering sulla XVIII legislatura. Integra dati di Camera e Senato con informazioni Wikidata, li rappresenta in RDF e permette di confrontare rappresentanza, territorio e un campione di iter e votazioni. La fotografia dei mandati è riferita al **1° gennaio 2022**.

Il progetto è un prototipo: alcune analisi e verifiche previste dalla proposta non sono ancora complete. Gli iter raccolti sono un campione esplorativo e non rappresentano tutte le leggi.

## Avvio

Per usare gli snapshot già presenti in questa cartella, da **PowerShell**:

```powershell
cd C:\Users\Utente\Desktop\KE\PROGETTO
$env:PYTHONPATH='vendor'
$env:KE_BACKEND='local'
python -m app
```

Aprire [http://127.0.0.1:5000](http://127.0.0.1:5000); per fermare l'app premere `Ctrl+C`. Su un altro computer installare Python 3.10 o successivo e le dipendenze di `requirements.txt` in un ambiente virtuale. Su **WSL/Linux**, ad esempio:

```bash
cd /mnt/c/Users/Utente/Desktop/KE/PROGETTO
python3 -m venv .venv-wsl
source .venv-wsl/bin/activate
python -m pip install -r requirements.txt
export KE_BACKEND=local
python -m app
```

La modalità disponibile usa i dati reali. Il server Flask è pensato per l'uso locale, non per la pubblicazione su Internet. `.env.example` elenca le variabili disponibili, ma non viene caricato automaticamente.

**Dopo un clone Git:** `data/raw`, `data/processed`, `reports/generated` e `vendor` sono esclusi dal repository. Per eseguire l'app con la fotografia attuale occorre trasferire dalla copia locale esistente almeno `data/processed/real.trig` e installare le dipendenze. Per ricostruire il grafo servono anche gli snapshot grezzi, i report e gli archivi documentati sotto: non tutti sono scaricati automaticamente dalla pipeline.

## Dati e fonti

- [Camera dei deputati](https://dati.camera.it/): anagrafiche, mandati, gruppi, schede dei deputati, atti, stati, trasmissioni e voti. Per gli atti sono usati gli archivi [XVIII legislatura](https://dati.camera.it/dataset/5271), [votazioni](https://dati.camera.it/ocd/dump/votazione.rdf.zip), [stati](https://dati.camera.it/ocd/dump/statoIter.rdf.zip) e [trasmissioni](https://dati.camera.it/ocd/dump/trasmissione.rdf.zip).
- [Senato della Repubblica](https://dati.senato.it/): mandati, gruppi, territorio, iter, letture e votazioni; le query usano l'[endpoint SPARQL](https://dati.senato.it/sparql).
- [Wikidata](https://www.wikidata.org/): collegamenti a professioni, istituti e titoli. Le identità richiedono identificativo istituzionale e data di nascita corrispondenti; valori ambigui o mancanti non sono associati.
- [ISTAT 2022](https://www.istat.it/storage/cartografia/confini_amministrativi/generalizzati/Limiti01012022_g.zip): comuni, province e regioni per i confronti territoriali. La regione usata è quella della classificazione 2022, non necessariamente quella alla nascita.

Le condizioni di riutilizzo dipendono dalle singole fonti: verificare le licenze prima di ridistribuire gli snapshot. Gli endpoint possono essere indisponibili; i file acquisiti in momenti diversi non formano una fotografia atomica. Il [laboratorio ELI-DL](https://dati.camera.it/eli-dl-lab/) è sperimentale: nelle verifiche svolte non sono emersi URI della XVIII con i criteri interrogati; un risultato con lo stesso numero nella XIX non è stato associato al progetto.

## Pipeline e GraphDB

Con i file grezzi e i relativi report già disponibili, si possono ricostruire e controllare i dati:

```bash
python -m pipeline.senate_iter_sources
python -m pipeline transform --mode real --full --date 2022-01-01
python -m pipeline validate --mode real
python -m pipeline quality --mode real
python -m pipeline.verify_senate_iter_pages
python -m pipeline.verify_camera_votes
```

Il primo e gli ultimi due comandi richiedono la rete. Il riscontro degli iter interrompe la ricostruzione se la risposta corrente non coincide con lo snapshot storico. `python -m pipeline.eli_probe` verifica separatamente il laboratorio ELI-DL. Gli altri comandi di acquisizione sono elencati con `python -m pipeline --help`; `python -m pipeline.camera_cards`, `python -m pipeline enrich` e `python -m pipeline.wikidata_api` riguardano rispettivamente schede Camera e collegamenti e dichiarazioni Wikidata. Controllare sempre gli esiti in `reports/generated`.

Per GraphDB, impostare l'URL del repository e caricare lo snapshot. In PowerShell:

```powershell
$env:PYTHONPATH='vendor'
$env:KE_GRAPHDB_ENDPOINT='http://127.0.0.1:7200/repositories/Progetto-KE'
python -m pipeline load --mode real
$env:KE_BACKEND='graphdb'
python -m app
```

La pipeline carica grafi distinti e identificati dall'hash dello snapshot senza svuotare quelli esistenti. Dopo aver ricostruito `real.trig`, occorre ripetere il caricamento: l'app rifiuta uno snapshot GraphDB diverso dal file locale. Il caricamento non è una transazione unica; in caso di interruzione verificare il report prima di ripetere.

## Modello e struttura

`ontology/parliament.ttl` descrive persone, mandati, gruppi, adesioni, procedimenti, letture e voti; `ontology/shapes.ttl` contiene i vincoli SHACL. Il file `data/processed/real.trig` separa ontologia, grafo integrato e aggregati. `pipeline/` contiene acquisizione e trasformazioni, `queries/` le query SPARQL, `app/` l'interfaccia, `data/reference/` le tabelle di riferimento e `reports/generated/` gli esiti delle verifiche.

Gli URI `https://example.org/due-camere/` sono identificativi locali del modello, non pagine pubblicate. Gli URI delle fonti ufficiali sono conservati come provenienza. Per interrogare GraphDB usare i file in `queries/` e, nelle query con `GRAPH`, l'URI `graphs.integrated.uri` indicato in `reports/generated/graphdb-load.json`: cambia quando cambia lo snapshot.

## Interpretazione e limiti

- I conteggi riguardano persone distinte attive nel ramo e nella data scelta; i casi con estremi temporali non verificabili restano incerti. I dati dei due rami non sono fusi in un'unica anagrafica.
- Le percentuali delle categorie conosciute usano le persone con un valore disponibile; la quota dei mancanti usa il totale. Professioni, istituti e titoli Wikidata possono essere multivalore e non riferirsi al 2022. Sei identità ambigue e una non trovata restano escluse.
- Le aree politiche non sono ancora verificate né applicate. I nomi di nove gruppi Camera sono attestati dal resoconto del 10 gennaio 2022, data distinta dalla fotografia del 1° gennaio.
- Il confronto nascita/elezione copre 600 persone su 629 alla Camera e 307 su 320 al Senato nella fotografia attuale; i casi non riconciliati sono esclusi. La categoria Italia/estero riguarda la nascita, non la cittadinanza.
- I 20 procedimenti sono esplorativi e possono includere eventi successivi al 1° gennaio 2022. Sono stati riscontrati gli URI dei 20 iter e 52 associazioni a fasi e titoli; per due procedimenti i titoli differiscono tra letture e sono mostrati separatamente. Una lettura può essere condivisa da atti abbinati.
- I voti sono associati solo con criteri di fonte, data e conteggi documentati. Sono presenti 18 voti Camera e 9 voti Senato distinti; 10 procedimenti hanno almeno un voto collegato per ciascun ramo. Le 18 schede Camera sono state confrontate automaticamente con data, atto e conteggi. Un voto condiviso non è un evento indipendente e non dimostra l'identità dei testi.
- La durata riguarda una singola lettura e richiede un inizio tipizzato e una conclusione coerente. Per C.2 la Camera indica il 2013 e la fonte Senato il 2018: la durata resta non calcolata. La successione tra letture è indicata solo con progressivi consecutivi e non ambigui.
- SHACL controlla vincoli sui dati espliciti; non prova la completezza o la verità delle fonti. Le deduzioni OWL e le derivazioni procedurali sono concetti distinti. I risultati e le coperture vanno verificati prima di essere usati come statistiche.
