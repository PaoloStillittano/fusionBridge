# Backend CAD

Tracker: [Attività](#attività)

## Stato — al 2026-12-02

<!-- stato: repo=. branch=main sha=c724d6a data=2026-12-02 -->

- **Fatto** — T-01, T-03, T-04, T-05 chiusi. T-05: profilo `b360 equipment`, `recommend` con `--slice`, materiali TPU, TPU-AMS, PLA-CF e PETG-CF affettati per davvero. [Evidenze materiali](../../VERIFICATION.md#tpu-and-fibre-filled-materials--2-december-2026)
- **In test** — T-02 attende la riapertura e il salvataggio dalla GUI del nuovo progetto sintetico. [Evidenze](../../VERIFICATION.md#kit-preparation-and-dimensional-fit--25-november-2026)
- **Aperto** — nessun punto nel tracker oltre a T-02. Altri modelli di stampante restano fuori finché l'utente non ne possiede uno; ASA, ABS, PA e PC non verificati su A1 a telaio aperto.
- **Locale** — `main` avanti su `origin`, nessun push.

### Primo passo alla ripresa

Chiudere T-02 con il salvataggio dalla GUI di Studio; poi la prima stampa reale (P0-01 del TODO locale).

## Attività

| ID | Attività | Stato | Riferimento |
| --- | --- | --- | --- |
| T-01 | SolidCraft predefinito, Fusion legacy compatibile | chiuso | [Uso e architettura](../../README.md) |
| T-02 | Kit da 3MF nativo, verifica impostazioni e percorsi, quote e accoppiamenti | in test | [Uso](../kit-and-fit.md) |
| T-03 | Preparazione automatica per pezzo dagli export CAD con `b360 optimize` | chiuso | [Uso](../kit-and-fit.md#prepare-finished-cad-exports-automatically) |
| T-04 | Controllo di stampabilità indipendente dal backend (`cad360 check`), skill `cad360` autosufficiente | chiuso | `b2c8a11`, [Uso](../../README.md#first-part-a-plate-with-two-holes) |
| T-05 | Profilo locale di stampanti e dotazione, scelta della combinazione per progetto | chiuso | fase 1 `2d9b6e9`, fase 2 `5bdf1f3`, fase 3 `2016de0`, fase 4 `c724d6a`, [Uso](../../README.md#record-your-equipment) |
