# Esecuzione e verifiche

I comandi nel README usano `vendor` già presente su questa macchina. In alternativa creare una venv e installare `requirements.txt`. `.env.example` descrive le variabili: il file non viene caricato automaticamente.

Per riacquisire le fonti, impostare un User-Agent identificabile e un contatto reale, poi eseguire solo i passi necessari:

```powershell
$env:PYTHONPATH='vendor'
$env:KE_USER_AGENT='DueCamereKE/1.0; contatto: IL_TUO_CONTATTO_REALE'
python -m pipeline discover --source all
python -m pipeline extract --source all
python -m pipeline extract-groups --source all
python -m pipeline extract-group-labels
python -m pipeline extract-geo --source all
python -m pipeline extract-iter
python -m pipeline extract-reading-types
python -m pipeline extract-votes
python -m pipeline enrich
python -m pipeline transform --mode real --full --date 2022-01-01
python -m pipeline validate --mode real
```

Alcune fonti possono essere indisponibili; controllare i report in `reports/generated` e non scambiare un'estrazione parziale per un successo completo. `enrich` usa cache locale e restituisce codice diverso da zero se l'acquisizione è parziale. Un tentativo che riduca la copertura preserva lo snapshot precedente. `KE_TIMEOUT` configura le richieste di arricchimento; gli altri estrattori hanno i propri timeout. `KE_CAMERA_ENDPOINT`, `KE_SENATO_ENDPOINT`, `KE_DATE`, `KE_MODE`, `KE_BACKEND` e `KE_GRAPHDB_ENDPOINT` configurano endpoint e funzionamento. Nell'app `KE_MODE=real` è l'impostazione iniziale; la fixture resta disponibile per i test.

La pipeline usa per impostazione iniziale `--mode real` e gli snapshot paginati; `--sample` seleziona esplicitamente la piccola ricognizione, non rappresentativa. Le schede della Camera si possono acquisire o riprendere con `python -m pipeline.camera_cards`: le schede già presenti vengono conservate, le richieste sono limitate e un errore produce un codice diverso da zero. La ricostruzione verifica il manifest locale. Gli archivi Camera e ISTAT usati per la geografia sono identificati dagli hash fissati nel codice; per aggiornarli occorre verificare la nuova distribuzione e i cambiamenti prima di sostituirli.

`python -m pipeline.wikidata_api` riprende dalla cache o acquisisce tramite l'API ufficiale le dichiarazioni per le identità già confermate, ricontrollando identificativo e data di nascita. Non ricerca nuove identità ambigue o mancanti. Una risposta dalla cache conserva la data originaria di acquisizione; per aggiornare una cache occorre una procedura esplicita di rinnovo. Un errore non sostituisce lo snapshot precedente. Gli archivi ufficiali Camera `atto-18` e `votazione` sono controllati tramite hash da `pipeline/camera_votes.py`.

Dopo la trasformazione, `python -m pipeline.verify_camera_votes` consulta le schede di voto ufficiali Camera e confronta identificativi, date e conteggi con il grafo. Salva le risposte locali e `reports/generated/camera-vote-pages.json`; restituisce un errore se una scheda è indisponibile o discordante. Questo controllo non verifica automaticamente l'identità delle versioni dei testi legislativi.

Il caricamento `python -m pipeline load --mode real` richiede `KE_GRAPHDB_ENDPOINT` e valida prima il grafo integrato con SHACL. Carica ontologia, integrato e aggregati in grafi con URI contenente SHA-256 del TriG; controlla i conteggi espliciti. Rieseguire lo stesso caricamento non cancella grafi, ma una interruzione può lasciare grafi incompleti: ripetere il caricamento dello stesso file e controllare il report, senza cancellare dati altrui. Il report riuscito è `reports/generated/graphdb-load.json`; gli errori successivi sono registrati separatamente. L'app GraphDB richiede endpoint, modalità e report corrispondenti. L'interfaccia di RDFLib interroga i grafi versionati via SPARQL, non assume che il default graph sia configurato in un certo modo.

I test normali usano fixture locali; quelli GraphDB sono opzionali e leggono un repository già caricato:

```powershell
python -m pytest -q
$env:KE_TEST_GRAPHDB='http://127.0.0.1:7200/repositories/Progetto-KE'
python -m pytest -q tests/test_graphdb.py
```

Il test GraphDB confronta i conteggi espliciti con il TriG locale e verifica un'inferenza RDFS. Il reasoning OWL RL è verificato separatamente in locale; le due prove non sono equivalenti. Gli snapshot JSON e i report riportano tempi e informazioni sulle acquisizioni. Le estrazioni paginabili non sono atomiche rispetto agli aggiornamenti delle fonti.

`python -m pipeline quality --mode real` controlla cicli nelle letture e sovrapposizioni di adesioni a gruppi diversi con intervalli completi; salva i dettagli in `reports/generated/quality-real.json`. Si tratta di controlli sulle informazioni presenti, non di una prova che le fonti siano complete.
