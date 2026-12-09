import sqlite3
import unittest

from eco_energy_event_ledger import EnergyEventLedger


def meter_event(event_id: str = "evt-001") -> dict[str, object]:
    return {
        "event_id": event_id,
        "asset_id": "solar-north-01",
        "event_type": "meter_reading",
        "occurred_at": "2026-04-03T12:30:00+02:00",
        "source": "site-meter-gateway",
        "source_record_id": "gateway-reading-991",
        "details": {"value": 82.4, "unit": "kWh", "meter": "MTR-9"},
    }


class LedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ledger = EnergyEventLedger(":memory:")

    def tearDown(self) -> None:
        self.ledger.close()

    def test_records_provenance_and_normalizes_timestamp_to_utc(self) -> None:
        first = self.ledger.append(meter_event())
        second = self.ledger.append(
            {
                "event_id": "evt-002",
                "asset_id": "solar-north-01",
                "event_type": "inspection_completed",
                "occurred_at": "2026-04-03T11:00:00Z",
                "source": "field-team",
                "source_record_id": "inspection-71",
                "details": {"result": "pass"},
            }
        )

        self.assertEqual(first["sequence"], 1)
        self.assertEqual(first["event"]["occurred_at"], "2026-04-03T10:30:00Z")
        self.assertNotEqual(first["digest"], second["digest"])
        self.assertEqual(len(self.ledger.events(asset_id="solar-north-01")), 2)
        self.assertEqual(self.ledger.events(asset_id="wind-coast-02"), [])
        self.assertTrue(self.ledger.verify())

    def test_rejects_bad_provenance_and_meter_measurements(self) -> None:
        invalid_events = []
        missing_timezone = meter_event("evt-time")
        missing_timezone["occurred_at"] = "2026-04-03T12:30:00"
        invalid_events.append(missing_timezone)
        negative_reading = meter_event("evt-negative")
        negative_reading["details"] = {"value": -1, "unit": "kWh"}
        invalid_events.append(negative_reading)
        unsupported_unit = meter_event("evt-unit")
        unsupported_unit["details"] = {"value": 10, "unit": "widgets"}
        invalid_events.append(unsupported_unit)
        unsupported_type = meter_event("evt-type")
        unsupported_type["event_type"] = "delete_asset"
        invalid_events.append(unsupported_type)

        for event in invalid_events:
            with self.subTest(event=event["event_id"]), self.assertRaises(ValueError):
                self.ledger.append(event)
        self.assertEqual(self.ledger.events(), [])

    def test_duplicate_ids_and_direct_sql_mutation_are_rejected(self) -> None:
        self.ledger.append(meter_event())
        with self.assertRaises(sqlite3.IntegrityError):
            self.ledger.append(meter_event())
        with sqlite3.connect(self.ledger.database, uri=True) as connection:
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("UPDATE events SET digest = 'forged'")
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("DELETE FROM events")
        self.assertTrue(self.ledger.verify())

    def test_verification_detects_payload_tampering(self) -> None:
        self.ledger.append(meter_event())
        with sqlite3.connect(self.ledger.database, uri=True) as connection:
            connection.execute("DROP TRIGGER events_no_update")
            connection.execute(
                "UPDATE events SET payload = replace(payload, '82.4', '83.4')"
            )
        self.assertFalse(self.ledger.verify())


if __name__ == "__main__":
    unittest.main()
