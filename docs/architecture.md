# Energy Event Ledger Architecture

## Purpose and record shape

This service preserves **how an operational fact was reported**, rather than
maintaining a searchable asset catalogue. Each event contains an event ID,
asset ID, one of the supported lifecycle event types, an occurrence timestamp,
a source-system label, a source-record ID, and a JSON details object. Timestamps
must carry a timezone and are normalized to UTC. Meter readings require a
finite, non-negative value and an explicit supported energy unit.

## Append path

1. Validate identifiers, event type, timestamp, details, and reading-specific
   constraints before touching SQLite.
2. Serialize the normalized event as canonical UTF-8 JSON (sorted keys, compact
   separators, and no non-finite numbers).
3. Start an immediate SQLite transaction, allocate the next sequence, and
   persist both the event and the digest linking it to the previous record.
4. Reject duplicate event IDs. SQLite triggers prevent ordinary `UPDATE` and
   `DELETE` operations on committed ledger rows.

The digest is SHA-256 over canonical JSON containing `sequence`,
`previous_hash`, and the canonical event payload. The first record uses 64
zeroes as its previous hash. `verify()` checks sequence continuity, payload
normalization, event validity, stored previous hashes, and every digest.

## Storage and use

SQLite is the only persistence dependency. A file path gives the caller a
durable local ledger; `:memory:` creates an isolated in-memory database for
examples and tests. Writes use SQLite transactions and a bounded lock wait.
The library does not open network connections or read credentials.

## Trust boundaries

The hash chain detects changes relative to the stored chain; it does not prove
who created an event or when it was first recorded. A privileged actor can
replace the database or recompute a forged chain. Production deployments that
need stronger evidence should separately manage signing keys, trusted time,
backups, access controls, and independent checkpoints. Those integrations are
not part of this offline project.
