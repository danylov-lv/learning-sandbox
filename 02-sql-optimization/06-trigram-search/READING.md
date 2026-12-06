# Reading guide for 06. Trigram Search

- [Prefix and substring searches](../lectures/05-jsonb-and-substring-indexes.md#prefix-and-substring-searches). Distinguish the access paths for prefix and substring patterns. Compare the query operator with those supported by the index.
- [Similarity filters and distance ordering](../lectures/05-jsonb-and-substring-indexes.md#similarity-filters-and-distance-ordering). Separate matching a pattern from ordering matches by distance.
- [Bitmap scans and rechecks](../lectures/02-table-scans-and-btree.md#bitmap-scans-and-rechecks). Use the parent heap scan to see how many candidates survived a recheck.
