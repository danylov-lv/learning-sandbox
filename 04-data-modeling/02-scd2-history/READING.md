# Reading guide for 02. SCD2 History

- [Choose what history to preserve](../lectures/04-scd2-and-point-in-time-state.md#choose-what-history-to-preserve). Distinguish the stable identity of an entity from the identity of one version of its attributes.
- [Fold authorized changes into states](../lectures/04-scd2-and-point-in-time-state.md#fold-authorized-changes-into-states). Identify the baseline, the patches that change state, and any repeated snapshots that only describe it. Check how a partial update affects fields it leaves out.
- [Store nonoverlapping validity intervals](../lectures/04-scd2-and-point-in-time-state.md#store-nonoverlapping-validity-intervals). Trace when a version starts, which version covers a shared boundary, and how the last version stays open.
- [Validate point-in-time lookups](../lectures/04-scd2-and-point-in-time-state.md#validate-point-in-time-lookups). Check what a lookup returns when no version covers the requested instant or when several versions overlap.
- [Equality and effective dates](../../01-sql-for-analytics/lectures/05-as-of-joins.md#equality-and-effective-dates). Pay attention to where the lookup instant comes from in each report, such as a fixed cutoff or the observation's own timestamp.
