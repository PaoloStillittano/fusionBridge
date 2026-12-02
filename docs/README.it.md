# FusionBridge — guida rapida

FusionBridge usa **SolidCraft come CAD predefinito**, attraverso `cad360`. Autodesk Fusion resta un backend **legacy compatibile**: `f360`, add-in, script Python e comandi esistenti mantengono il loro comportamento. `b360` prepara progetti Bambu Studio dagli STL/3MF prodotti da entrambi.

**Oggi il percorso supportato è macOS; la preparazione di stampa riguarda Bambu Lab A1**, ugelli 0.4/0.2 mm e preset compatibili PLA, PETG, TPU, TPU for AMS, PLA-CF e PETG-CF. I filamenti con fibra richiedono un ugello temprato (`--hardened-nozzle` o profilo dell'attrezzatura); il TPU normale va alimentato dalla bobina esterna. SolidCraft fornisce la propria CLI e il proprio server MCP; `cad360` li richiama. Il progetto non implementa un altro server MCP o un agente autonomo.

[README completo](../README.md) · [Installazione e problemi comuni](installation.md) · [Skill predefinita](../skill/cad360/SKILL.md) · [Skill Fusion legacy](../skill/fusion360/SKILL.md)

## Installazione

Servono Git, Python **3.9+** e [SolidCraft](https://solidcraft.io/) installato separatamente; l'integrazione è stata provata con **0.30.1**. Fusion serve solo per il percorso legacy. Bambu Studio è necessario per preparare lo slicing; account cloud e stampante configurata servono per l'invio dall'interfaccia ufficiale.

```bash
git clone https://github.com/PaoloStillittano/fusionBridge.git
cd fusionBridge
./install.sh --dry-run
./install.sh --agent codex
export PATH="$HOME/.local/bin:$PATH"
```

Puoi scegliere `--agent claude`, `--agent both` oppure `--agent none` per usare soltanto le CLI. Per gli agenti scelti vengono installate le skill `cad360` e `fusion360`. L'installer crea collegamenti nella cartella utente, senza scaricare programmi, sostituire file estranei o modificare la configurazione della shell o dei client MCP. La cartella clonata deve restare al suo posto. `--skip-fusion` salta l'add-in legacy opzionale.

Verifica il backend predefinito e lo slicer opzionale:

```bash
cad360 doctor
b360 doctor
```

`cad360 doctor` individua la CLI SolidCraft e legge la versione. Se l'app è in un percorso diverso, usa `cad360 --solidcraft '/percorso/SolidCraft.app' doctor` oppure `SOLIDCRAFT_CLI`. `b360 doctor` controlla Studio, senza verificare account cloud o stato della stampante.

## Primo esempio

Dalla cartella della repo, con percorsi di output nuovi:

```bash
mkdir -p outputs
cad360 run examples/plate.json --save outputs/plate.sc \
  --out outputs/plate.stl --out outputs/plate.3mf
cad360 eval outputs/plate.sc
cad360 snapshot outputs/plate.sc --out outputs/plate.png --view iso
cad360 check outputs/plate.sc --bed 256x256x256 --strict
b360 optimize outputs/plate.stl --out outputs/jobs/plate-01 \
  --nozzle 0.4 --purpose balanced --plate textured
```

L'esempio crea una piastra **40 × 30 × 4 mm**, con due fori passanti da **3.4 mm** a interasse **24 mm**. Lo spessore è parametrico; le dimensioni dello schizzo sono numeriche. Il processo CLI crea un disegno isolato. Conserva `.sc` per la cronologia modificabile e apri l'immagine prima dello slicing. `cad360 check` controlla mesh chiusa e orientata, gusci sospesi, appoggio sul piatto, sbalzi, ponti e ingombro, su `.sc` o su STL/3MF di qualsiasi CAD; usa la stessa analisi di `f360 fdm`.

Registra una volta la tua dotazione: `b360 equipment set --printer A1 --model 'Bambu Lab A1' --nozzle 0.4 --plate textured --slot 1 'NOME PRESET ESATTO'`, oppure, dopo Sync nel pannello Prepara di Studio, `b360 equipment sync`. Il profilo sta in `~/.config/fusionbridge/equipment.json`, fuori dalla repo. `sync` legge solo stampante/ugello selezionati, filamenti e colori; mai account, codici d'accesso o identificativi del dispositivo. Il piatto resta una tua dichiarazione. Con il profilo, ugello, piatto e filamento omessi seguono la configurazione montata e ogni job elenca in `equipment.physical_changes` gli interventi fisici necessari. Non è telemetria in tempo reale.

Per scegliere la combinazione adatta a un pezzo: `b360 recommend pezzo.sc --needs outdoor,impact`. Considera solo ciò che possiedi e usa i dati dei preset installati (materiale, varianti per ugello, piatti supportati, durezza richiesta, temperatura di rammollimento), la geometria e i requisiti indicati. Restituisce motivazioni, avvertenze, cambi fisici, il comando `b360 optimize` pronto e, se nulla di tuo va bene, cosa valutare di acquistare. È una classifica spiegabile, non un ottimo: affetta e controlla la Preview. Con `--slice 2 --out <nuova-cartella>` affetta le combinazioni migliori, diversificate per ugello e filamento, più quella montata come riferimento, e scrive in `comparison.json` tempi, grammi, avvisi, supporti e compromessi. La scelta resta quella della classifica: un'alternativa più veloce viene segnalata, non scelta in automatico.

Senza profilo, il comando usa il filamento predefinito del preset macchina: per sceglierne un altro, cerca i nomi con `b360 presets filament --search PLA` e passa `--filament 'NOME ESATTO'`. Verifica che ugello, materiale e piatto corrispondano alla tua dotazione reale. Ogni lavoro richiede una cartella nuova.

Usa il percorso `job` da `optimization.json` con `b360 handoff` e apri il file `project` **come progetto** in Bambu Studio. Controlla Preview e seleziona la stampante nell'interfaccia **Print plate** quando vuoi avviare la stampa. Lo stato del collaudo è nella [documentazione di verifica](../VERIFICATION.md).

Per portare gli export CAD in Bambu Studio, usa `b360 optimize <file...> --out <nuova-cartella>`. Il comando affetta, verifica gli interventi per pezzo e restituisce il 3MF scelto. `--parts` registra eventuali requisiti già noti su pareti, riempimento e layer. Per un kit con disposizione e modificatori già definiti puoi usare un progetto Studio nativo. Gli schemi e gli esempi sono nella [guida a kit e accoppiamenti](kit-and-fit.md).

## Uso su progetti esistenti e dati privati

Per modificare un disegno SolidCraft, indica il file: `cad360 run modifiche.json --in disegno.sc --save disegno-modificato.sc`. `cad360` conserva argomenti, output e codici di uscita nativi. Non traduce gli script fra CAD e non passa automaticamente a Fusion se SolidCraft manca. `cad360 mcp --headless` avvia il server nativo per un client stdio compatibile, senza configurarlo automaticamente.

Per Fusion legacy, attiva **Utilities → Add-Ins → Scripts and Add-Ins → Add-Ins → FusionBridge → Run** e usa i comandi `f360` esistenti. L'esempio [plate.py](../examples/plate.py) resta disponibile. Su un documento esistente, copia `document_id` da `f360 ping` o `tree` e usa `f360 --document-id ID ...`; lo stesso comando è accessibile come `cad360 --backend fusion --document-id ID ...`.

I controlli geometrici e i preset non certificano resistenza o ottimalità. Un timeout non garantisce l'annullamento del comando; controlla lo stato prima di ripeterlo. `b360 record` registra osservazioni effettive e `status` legge il registro locale, senza telemetria live.

Salva modelli personali, foto, export, screenshot e lavori di stampa sotto `outputs/` o fuori dalla repo. Non pubblicare credenziali, file di connessione o log non ripuliti. Le regole per contributori e agenti sono in [AGENTS.md](../AGENTS.md).

Per disinstallare i collegamenti: `./install.sh --uninstall --dry-run`, poi `./install.sh --uninstall`. Codice, modelli e dati delle applicazioni vengono conservati.
