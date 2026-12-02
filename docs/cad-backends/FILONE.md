# Backend CAD

Tracker: [Attività](#attività)

## Stato — al 2026-12-02

<!-- stato: repo=. branch=main sha=b2c8a11 data=2026-12-02 -->

- **Fatto** — T-01, T-03, T-04 chiusi. T-04: `cad360 check` su `.sc` e STL/3MF di qualsiasi backend, skill `cad360` autosufficiente con riferimenti condivisi. [Evidenze T-04](../../VERIFICATION.md#backend-independent-mesh-precheck--2-december-2026)
- **In test** — T-02 attende la riapertura e il salvataggio dalla GUI del nuovo progetto sintetico. [Evidenze](../../VERIFICATION.md#kit-preparation-and-dimensional-fit--25-november-2026)
- **Aperto** — T-05 in analisi: proposta da discutere con l'utente.
- **Locale** — `main` avanti di 3 commit su `origin`, non pushati.

### Primo passo alla ripresa

Decidere con l'utente la proposta T-05 (profili e dotazione stampante) prima di implementare.

## Attività

| ID | Attività | Stato | Riferimento |
| --- | --- | --- | --- |
| T-01 | SolidCraft predefinito, Fusion legacy compatibile | chiuso | [Uso e architettura](../../README.md) |
| T-02 | Kit da 3MF nativo, verifica impostazioni e percorsi, quote e accoppiamenti | in test | [Uso](../kit-and-fit.md) |
| T-03 | Preparazione automatica per pezzo dagli export CAD con `b360 optimize` | chiuso | [Uso](../kit-and-fit.md#prepare-finished-cad-exports-automatically) |
| T-04 | Controllo di stampabilità indipendente dal backend (`cad360 check`), skill `cad360` autosufficiente | chiuso | `b2c8a11`, [Uso](../../README.md#first-part-a-plate-with-two-holes) |
| T-05 | Profilo locale di stampanti e dotazione, scelta della combinazione per progetto | aperto | analisi in corso |
