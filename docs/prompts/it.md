# GateByKey Free — Italiano

[PROMPTS.md](../../PROMPTS.md#en) · [FREE.md](../../FREE.md)

Apri la cartella dell’applicazione Python in Claude Code o Codex. Copia un solo blocco nella chat. Dove indicato, sostituisci `my-vds` con il tuo alias SSH verificato. Non incollare mai una chiave API nel prompt.
Per l’installazione, usa una copia di sviluppo con l’applicazione arrestata e consulta i [requisiti](../../FREE.md#before-the-agent-runs). GateByKey Free supporta la chat testuale in Python con un unico modello OpenAI predefinito. La registrazione è automatica. I costi del VDS e dell’uso del modello sono a tuo carico.

## Chiave sul VDS

Il proprietario deve prima salvare la chiave API di OpenAI in un file privato sul VDS in `~/.gatebykey/import/openai.key`. Non viene effettuata alcuna chiamata al modello.

```text
Collega questo progetto Python a GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Segui CLAUDE.md e FREE.md. Usa il mio alias SSH verificato my-vds.
La chiave OpenAI è sul VDS. Registra l’applicazione, installa il connettore,
aggiorna il codice e verifica la connessione senza chiamare il modello.
Non aprire né mostrare mai i segreti.
```

## Trasferimento di una chiave da .env

**Una sola chiamata a OpenAI, potenzialmente a pagamento.** Usa un file `.env` privato ed escluso dal controllo di versione. Lo strumento da riga di comando trasferisce la chiave direttamente via SSH. I backup e le altre copie restano invariati.

```text
Collega questo progetto Python a GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Segui CLAUDE.md e FREE.md. Usa il mio alias SSH verificato my-vds.
Autorizzo free.py a trasferire OPENAI_API_KEY da .env direttamente al mio VDS
via SSH e a effettuare una sola breve chiamata a pagamento a OpenAI.
Rimuovi la voce solo a operazione riuscita. Non aprire autonomamente .env e non mostrare segreti.
Esegui free.py check e comunica il risultato. Non ripetere la chiamata al modello.
```

## Applicazione e connettore sullo stesso VDS

Usa questa opzione solo se accetti che l’utente dell’applicazione possa leggere i file del connettore. Account di sistema separati offrono un isolamento maggiore.

```text
Collega questo progetto Python a GateByKey Free su questo VDS.
https://github.com/anshin000/gatebykey-vds
Segui CLAUDE.md e FREE.md. Installa il connettore con --here usando l’account corrente.
La chiave OpenAI è già nel file di importazione del VDS.
Registra l’applicazione, aggiorna il codice e verifica la connessione senza usare SSH né chiamare il modello.
Non aprire né mostrare mai i segreti.
```

## Verifica della compatibilità offline

Servono Git e Python 3.12+. Solo il download del repository richiede la rete. Il piano verifica la compatibilità del codice senza collegarsi a un VDS o a un fornitore.

```text
Verifica se questo progetto Python è compatibile con GateByKey.
https://github.com/anshin000/gatebykey-vds
Segui CLAUDE.md. Clona il repository fuori dal progetto ed esegui solo il piano offline
con integrate.py --project . Indica la compatibilità e il numero di chiamate.
Non applicare modifiche, non effettuare registrazioni, non accedere ai segreti,
non usare SSH e non chiamare alcun modello.
```

## Verifica di una connessione esistente

Usa la cartella originale dell’applicazione e l’account di sistema originale. La verifica controlla la risposta firmata del nodo e la connessione al relay. Non testa la chiave del fornitore.

```text
Verifica la connessione esistente di questo progetto a GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Segui CLAUDE.md e FREE.md. Clona il repository fuori dal progetto.
Dalla cartella dell’applicazione esegui solo free.py check nel suo ambiente Python.
Comunica lo stato senza aprire segreti. Non effettuare registrazioni né reinstallazioni,
non modificare il progetto, non revocare l’accesso e non chiamare alcun modello.
```
