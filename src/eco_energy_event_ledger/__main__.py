"""Run a self-contained, offline energy provenance example."""

from . import EnergyEventLedger


def main() -> None:
    ledger = EnergyEventLedger(":memory:")
    record = ledger.append(
        {
            "event_id": "evt-demo-001",
            "asset_id": "solar-north-01",
            "event_type": "meter_reading",
            "occurred_at": "2026-01-15T10:30:00Z",
            "source": "site-meter-gateway",
            "source_record_id": "meter-84721",
            "details": {"value": 124.5, "unit": "kWh", "meter": "MTR-9"},
        }
    )
    print(record)
    print(f"ledger_verified={ledger.verify()}")


if __name__ == "__main__":
    main()
