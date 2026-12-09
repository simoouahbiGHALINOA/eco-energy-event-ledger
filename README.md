# eco-energy-event-ledger

An offline, append-only provenance ledger for energy operations. It records
meter readings, asset registration, maintenance, inspection, and status events
with explicit source references and a verifiable SHA-256 chain.

## What it provides

- Validated event IDs, asset IDs, event types, time zones, and JSON details.
- Meter-reading checks for finite, non-negative values and supported energy
  units (`Wh`, `kWh`, `MWh`, `GWh`, `J`, `MJ`, and `GJ`).
- Source system and source-record identifiers retained with each event.
- SQLite persistence, duplicate-event rejection, append-only update/delete
  guards, and integrity verification across the entire ordered ledger.
- An in-memory CLI example; no network, credentials, or external service is
  required.

## Run

Python 3.11 or newer is required. From the repository root:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e '.[dev]'
python -m eco_energy_event_ledger
```

The demo writes only to an in-memory SQLite database. To persist application
events, construct `EnergyEventLedger("energy-events.sqlite3")` and call
`append()` with an event mapping:

```python
from eco_energy_event_ledger import EnergyEventLedger

ledger = EnergyEventLedger("energy-events.sqlite3")
ledger.append({
    "event_id": "evt-001",
    "asset_id": "solar-north-01",
    "event_type": "meter_reading",
    "occurred_at": "2026-04-03T12:30:00Z",
    "source": "site-meter-gateway",
    "source_record_id": "gateway-reading-991",
    "details": {"value": 82.4, "unit": "kWh"},
})
assert ledger.verify()
```

## Tests and checks

```powershell
python -m unittest discover -s tests -v
python -m compileall -q src tests
ruff check .
```

See [architecture](docs/architecture.md) for the hash format, persistence
rules, and operational boundaries. The [project page](docs/index.html) is
published from `docs/` by the Pages workflow.

## Scope and limitations

The chain detects accidental or unauthorized changes within the SQLite
database, but it is not a digital signature or trusted timestamp service.
Anyone able to replace the database and recompute every digest can forge a new
history. External identity, device authentication, distributed replication,
and regulatory certification are intentionally out of scope.
