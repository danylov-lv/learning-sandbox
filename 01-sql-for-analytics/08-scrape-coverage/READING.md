# Reading guide for 08. Scrape coverage

- [Half-open reporting intervals](../lectures/03-dates-and-time-buckets.md#half-open-reporting-intervals). Check which observations belong to the reporting window, especially at the final boundary.
- [Series endpoints](../lectures/03-dates-and-time-buckets.md#series-endpoints). Check which bucket starts the series produces when its step lands on the stop.
- [Expected keys and dense time series](../lectures/07-coverage-and-missing-observations.md#expected-keys-and-dense-time-series). Identify the expected report keys before attaching observed rows.
- [Missing rows, zero counts, and undefined ratios](../lectures/07-coverage-and-missing-observations.md#missing-rows-zero-counts-and-undefined-ratios). Distinguish an empty bucket from one with a measured share of zero.
