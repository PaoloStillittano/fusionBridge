# Backend CAD

Tracker: [Attività](#attività)

## Stato — al 2026-12-02

<!-- stato: repo=. branch=main sha=2e2a0d5 data=2026-12-02 -->

- **Fatto** — T-01…T-05 chiusi. T-02: progetto con impostazioni per oggetto salvato dalla GUI di Studio senza differenze. [Evidenze T-02](../../VERIFICATION.md#gui-round-trip-of-a-per-object-kit--2-december-2026)
- **Aperto** — nessun punto nel tracker. Fuori tracker: prima stampa reale (P0-01 del TODO locale); altri modelli e materiali non verificati.
- **Locale** — `main` avanti su `origin`, nessun push.

### Primo passo alla ripresa

Prima stampa reale (P0-01): scegliere il pezzo con l'utente, affettarlo in GUI e osservare invio, avvio e completamento.

## Attività

| ID | Attività | Stato | Riferimento |
| --- | --- | --- | --- |
| T-01 | SolidCraft predefinito, Fusion legacy compatibile | chiuso | [Uso e architettura](../../README.md) |
| T-02 | Kit da 3MF nativo, verifica impostazioni e percorsi, quote e accoppiamenti | chiuso | [Uso](../kit-and-fit.md), round trip GUI 2026-12-02 |
| T-03 | Preparazione automatica per pezzo dagli export CAD con `b360 optimize` | chiuso | [Uso](../kit-and-fit.md#prepare-finished-cad-exports-automatically) |
| T-04 | Controllo di stampabilità indipendente dal backend (`cad360 check`), skill `cad360` autosufficiente | chiuso | `b2c8a11`, [Uso](../../README.md#first-part-a-plate-with-two-holes) |
| T-05 | Profilo locale di stampanti e dotazione, scelta della combinazione per progetto | chiuso | fase 1 `2d9b6e9`, fase 2 `5bdf1f3`, fase 3 `2016de0`, fase 4 `c724d6a`, [Uso](../../README.md#record-your-equipment) |
