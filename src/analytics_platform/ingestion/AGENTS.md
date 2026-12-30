# Ingestion guidance

Repository entry: `AGENTS.md` and `docs/README.md`. Read `docs/event-contract.md` and the ingestion
sections of `docs/architecture.md` before editing.

- Keep `/capture/` and `/bulk/` as thin adapters over the same ingestion service.
- Authenticate the credential before accepting data; the credential determines the project.
- Reject a producer-supplied project identifier instead of trusting it.
- Store only credential hashes and identifying prefixes. Reveal a complete secret only when it is
  created or rotated.
- Require a non-empty actor identifier and validate `groups` as a bounded object of group-type to
  group-key associations.
- Preserve per-event atomicity in bulk requests. One rejected item must not roll back accepted items.
- Keep project-plus-event-UUID retry behavior stable: identical retries succeed without another row;
  conflicting content returns a conflict.
- Catalog discovery and group-profile changes must occur in the same transaction as event storage.
- Treat the reserved group-identification event as an explicit current-profile update while retaining
  its immutable event history.
- Do not log raw payloads, secrets, actor identifiers, group identifiers, or database exceptions.
- Flexible properties are intentional. Ingestion observes property metadata but does not enforce a
  strict per-event property schema.
- A queue changes the meaning of an accepted response. Do not add one without documenting whether
  acceptance means queued, persisted, or fully processed.
- Bulk requests authenticate once and return one ordered result per input item.

Tests should cover validation, authentication, retries, conflicts, bulk partial failure, transaction
rollback, concurrency, and sanitized rejection metadata.
