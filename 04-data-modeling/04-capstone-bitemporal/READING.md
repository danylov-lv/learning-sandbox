# Reading guide for 04. Bitemporal Modeling

## Checkpoint 1. Late data

- [Separate the business window from the reporting cutoff](../lectures/07-late-data-and-bitemporal-reporting.md#separate-the-business-window-from-the-reporting-cutoff). Trace which timestamp determines the reporting period, which determines availability, and how the lag threshold affects the numerator and denominator.
- [Validate identities and keep the first receipt](../lectures/02-event-identity-and-ingestion.md#validate-identities-and-keep-the-first-receipt). Check how a later delivery of the same event affects the record of when it first became available.
- [Apply a correction and replay the earlier report](../lectures/07-late-data-and-bitemporal-reporting.md#apply-a-correction-and-replay-the-earlier-report). Follow how the reporting cutoff affects a classification when the system learns of a correction after publication.

## Checkpoint 2. Full battery

- [Read state at a cutoff](../lectures/03-current-state-and-lifecycles.md#read-state-at-a-cutoff). Trace how repeated transitions affect the state of an entity at different points in its lifecycle.
- [Give time-bound relationships their own grain](../lectures/03-current-state-and-lifecycles.md#give-time-bound-relationships-their-own-grain). Track how the comparison history, the relationship period, and the output grain affect the same report.
- [Load the facts and reconcile by source key](../lectures/06-loading-and-reconciling-a-mart.md#load-the-facts-and-reconcile-by-source-key). Compare what checks at the source-event grain and the report grain can tell you about consistency across layers.

## Checkpoint 3. Design review

- [Assign ownership and make rebuilds explicit](../lectures/08-reviewing-a-data-model-at-scale.md#assign-ownership-and-make-rebuilds-explicit). Use the ownership and rebuild questions to evaluate the tradeoffs in your model.
- [Reproduce a publication](../lectures/07-late-data-and-bitemporal-reporting.md#reproduce-a-publication). Identify what a rerun depends on and which versions a publication needs to record.
- [Measure the workload before changing the model](../lectures/08-reviewing-a-data-model-at-scale.md#measure-the-workload-before-changing-the-model) and [preserve event identity when partitioning](../lectures/08-reviewing-a-data-model-at-scale.md#check-partition-pruning-and-preserve-event-identity). Connect each proposed change at higher volume to a measurement and an invariant it must preserve.
