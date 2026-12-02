# Backend CAD

Tracker: [Attività](#attività)

## Stato — al 2026-12-02

<!-- stato: repo=. branch=main sha=2d9b6e9 data=2026-12-02 -->

- **Fatto** — T-01, T-03, T-04 chiusi. T-05 fase 1: profilo `b360 equipment` con import della selezione GUI di Studio, default e cambi fisici nei job. [Evidenze T-05](../../VERIFICATION.md#equipment-profile-and-studio-gui-import--2-december-2026)
- **In test** — T-02 attende la riapertura e il salvataggio dalla GUI del nuovo progetto sintetico. [Evidenze](../../VERIFICATION.md#kit-preparation-and-dimensional-fit--25-november-2026)
- **Aperto** — T-05 fasi 2-4: `recommend` a regole, confronto affettato delle combinazioni, altri materiali/modelli dopo prova reale.
- **Locale** — `main` avanti su `origin`, nessun push.

### Primo passo alla ripresa

Dichiarare il piatto montato (`b360 equipment set --plate ...`), poi progettare `b360 recommend` (fase 2 di T-05).

## Attività

| ID | Attività | Stato | Riferimento |
| --- | --- | --- | --- |
| T-01 | SolidCraft predefinito, Fusion legacy compatibile | chiuso | [Uso e architettura](../../README.md) |
| T-02 | Kit da 3MF nativo, verifica impostazioni e percorsi, quote e accoppiamenti | in test | [Uso](../kit-and-fit.md) |
| T-03 | Preparazione automatica per pezzo dagli export CAD con `b360 optimize` | chiuso | [Uso](../kit-and-fit.md#prepare-finished-cad-exports-automatically) |
| T-04 | Controllo di stampabilità indipendente dal backend (`cad360 check`), skill `cad360` autosufficiente | chiuso | `b2c8a11`, [Uso](../../README.md#first-part-a-plate-with-two-holes) |
| T-05 | Profilo locale di stampanti e dotazione, scelta della combinazione per progetto | in corso | fase 1 `2d9b6e9`, [Uso](../../README.md#record-your-equipment) |
