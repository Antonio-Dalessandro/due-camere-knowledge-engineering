# Verifiche puntuali sulle fonti

Queste verifiche riguardano singoli casi, non dimostrano l'esaustività del dataset né sostituiscono il confronto completo con gli elenchi istituzionali. Le estrazioni sono riferite alla XVIII legislatura e la fotografia dei mandati al 1° gennaio 2022.

| Caso | Dato nel progetto | Riscontro ufficiale | Esito |
|---|---|---|---|
| Giuseppe Basini, Camera | Nascita 10 febbraio 1947 a Reggio nell'Emilia; mandato della XVIII | [Portale storico Camera](https://storia.camera.it/deputato/giuseppe-basini-19470210/) | Nome, data, luogo e legislatura concordano. La data di inizio del mandato nel dataset non va automaticamente interpretata come data di inizio della legislatura. |
| Maurizio Gasparri, Senato | Nascita 18 luglio 1956 a Roma; regione elettorale Lazio; gruppo Forza Italia Berlusconi Presidente-UDC | [Scheda Senato della XVIII legislatura](https://www.senato.it/legislature/18/composizione/senatori/elenco-alfabetico/scheda-attivita?did=00001103) | Data, luogo, territorio e denominazione del gruppo nel periodo indicato concordano. |
| Atto Camera 1813, voto finale | 2 dicembre 2021: 383 favorevoli, 0 contrari, 0 astenuti | [Scheda Camera dell'atto](https://www.camera.it/leg18/126?idDocumento=1813&leg=18&sede=&tab=&tipo=), [scheda Senato della lettura Camera](https://www.senato.it/legislature/18/leggi-e-documenti/disegni-di-legge/scheda-ddl?did=51734&tab=trattazioni_aula) | I conteggi e la data concordano. |
| Atto Camera 3156-B, voto finale | 8 febbraio 2022: 468 favorevoli, 1 contrario, 6 astenuti | [Scheda Senato della lettura Camera](https://www.senato.it/legislature/18/leggi-e-documenti/disegni-di-legge/scheda-ddl?did=54547&tab=trattazioni_aula), [Presidenza del Consiglio](https://www.riformeistituzionali.pcm.gov.it/it/ac-3156-b-seconda-lettura-camera/) | I conteggi e la data concordano. |

Le 18 votazioni finali Camera associate automaticamente sono state confrontate anche con le rispettive schede ufficiali della Camera: in tutti i 18 casi, identificativo dell'atto, data e conteggi di favorevoli, contrari e astenuti concordano. Il dettaglio, gli URL e gli hash delle risposte sono in `reports/generated/camera-vote-pages.json`; le pagine sono conservate in `data/raw/camera-vote-pages`. Si tratta di una verifica automatica su una seconda rappresentazione della stessa istituzione, non di una revisione manuale esaustiva degli iter.

La selezione delle letture con voti Camera usa identificativo, voto finale e data dello stato coincidenti, come descritto in `mapping.md`. Gli atti abbinati possono condividere una lettura: non contare più volte uno stesso voto come evento indipendente. La disponibilità del conteggio non prova che i testi votati nei due rami coincidano.
