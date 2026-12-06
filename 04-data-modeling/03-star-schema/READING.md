# Reading guide for 03. Star Schema

- [Start with the business process and grain](../lectures/05-facts-dimensions-and-star-schema.md#start-with-the-business-process-and-grain). Identify what one fact row measures and which events can share dimension keys.
- [Choose dimension keys and shared definitions](../lectures/05-facts-dimensions-and-star-schema.md#choose-dimension-keys-and-shared-definitions). Follow how the model represents an entity, one version of that entity, and the business date of an event.
- [Require one effective version per fact](../lectures/06-loading-and-reconciling-a-mart.md#require-one-effective-version-per-fact). Trace how the loader distinguishes a missing match from an overlap and what each does to the number of fact rows.
- [Load the facts and reconcile by source key](../lectures/06-loading-and-reconciling-a-mart.md#load-the-facts-and-reconcile-by-source-key). Compare the checks that account for individual events with those that compare report totals.
- [Ranking and deterministic row selection](../../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#ranking-and-deterministic-row-selection). Check which rows are ranked together and how tied measures affect the reported order.
