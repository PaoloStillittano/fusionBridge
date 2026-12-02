# Backend CAD

Tracker: [Attività](#attività)

## Stato — al 2026-12-02

<!-- stato: repo=. branch=main sha=5bdf1f3 data=2026-12-02 -->

- **Fatto** — T-01, T-03, T-04 chiusi. T-05 fasi 1-2: profilo `b360 equipment` con import da Studio, e `b360 recommend` a regole sulle combinazioni possedute. [Evidenze T-05](../../VERIFICATION.md#rule-based-setup-recommendation--2-december-2026)
- **In test** — T-02 attende la riapertura e il salvataggio dalla GUI del nuovo progetto sintetico. [Evidenze](../../VERIFICATION.md#kit-preparation-and-dimensional-fit--25-november-2026)
- **Aperto** — T-05 fase 3 (affettare e confrontare le migliori combinazioni) e fase 4 (TPU, materiali con fibra, altri modelli dopo prova reale).
- **Locale** — `main` avanti su `origin`, nessun push.

### Primo passo alla ripresa

Progettare la fase 3 di T-05: `recommend --slice N` che affetta le prime N combinazioni e ne confronta tempi, grammi e avvisi.

## Attività

| ID | Attività | Stato | Riferimento |
| --- | --- | --- | --- |
| T-01 | SolidCraft predefinito, Fusion legacy compatibile | chiuso | [Uso e architettura](../../README.md) |
| T-02 | Kit da 3MF nativo, verifica impostazioni e percorsi, quote e accoppiamenti | in test | [Uso](../kit-and-fit.md) |
| T-03 | Preparazione automatica per pezzo dagli export CAD con `b360 optimize` | chiuso | [Uso](../kit-and-fit.md#prepare-finished-cad-exports-automatically) |
| T-04 | Controllo di stampabilità indipendente dal backend (`cad360 check`), skill `cad360` autosufficiente | chiuso | `b2c8a11`, [Uso](../../README.md#first-part-a-plate-with-two-holes) |
| T-05 | Profilo locale di stampanti e dotazione, scelta della combinazione per progetto | in corso | fase 1 `2d9b6e9`, fase 2 `5bdf1f3`, [Uso](../../README.md#record-your-equipment) |
