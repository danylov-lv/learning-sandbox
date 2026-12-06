# Reading guide for 04. Idempotent upsert

- [Define the identity and version contract](../lectures/05-idempotent-upserts.md#define-the-identity-and-version-contract). Identify the grain of each target and what a repeated event means under the exercise's input contract.
- [Choose a conflict target](../lectures/05-idempotent-upserts.md#choose-a-conflict-target). Match each intended conflict to the key that PostgreSQL enforces.
- [Apply only newer revisions](../lectures/05-idempotent-upserts.md#apply-only-newer-revisions). Trace the inserted, newer, older, and equal-version cases and predict the committed result after a replay.
