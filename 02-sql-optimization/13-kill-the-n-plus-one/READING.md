# Reading guide for 13. Kill the N+1

- [Count statements per request](../lectures/12-application-round-trips.md#count-statements-per-request). Compare the number of calls as the parent result grows.
- [Fetch a set of keys and choose the latest row](../lectures/12-application-round-trips.md#fetch-a-set-of-keys-and-choose-the-latest-row). Check how a batch preserves parent keys and how tied timestamps affect row selection.
- [Verify grouping and measure client latency](../lectures/12-application-round-trips.md#verify-grouping-and-measure-client-latency). Check result parity for ordering, empty child lists, and returned values before comparing timings.
- [Diagnose the join inputs](../lectures/03-join-plans-and-repeated-work.md#diagnose-the-join-inputs). If a batched statement still takes time, inspect the inputs to its join separately from the reduction in statement count.
