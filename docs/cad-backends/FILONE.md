# Backend CAD

Tracker: [Attività](#attività)

## Stato — al 2026-11-25

<!-- stato: repo=. branch=main sha=3bae429 data=2026-11-25 -->

- **Fatto** — T-01 attivo localmente. T-02 verificato con test automatici, CLI native e un progetto già risalvato dalla GUI. T-03 verificato con export sintetici e Bambu Studio CLI. [Evidenze T-03](../../VERIFICATION.md#automatic-preparation-from-cad-exports--25-november-2026)
- **In test** — T-02 attende la riapertura e il salvataggio dalla GUI del nuovo progetto sintetico. [Evidenze](../../VERIFICATION.md#kit-preparation-and-dimensional-fit--25-november-2026)
- **Non committato** — codice, test e guide sono nel working tree insieme alle modifiche preesistenti.

### Primo passo alla ripresa

Ripetere il salvataggio del progetto sintetico nella GUI di Bambu Studio e confrontarlo con quello affettato.

## Attività

| ID | Attività | Stato | Riferimento |
| --- | --- | --- | --- |
| T-01 | SolidCraft predefinito, Fusion legacy compatibile | chiuso | [Uso e architettura](../../README.md) |
| T-02 | Kit da 3MF nativo, verifica impostazioni e percorsi, quote e accoppiamenti | in test | [Uso](../kit-and-fit.md) |
| T-03 | Preparazione automatica per pezzo dagli export CAD con `b360 optimize` | chiuso | [Uso](../kit-and-fit.md#prepare-finished-cad-exports-automatically) |
