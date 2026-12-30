# Open University metric stress test

This opt-in test asks whether April can ingest and report on a second domain using
its existing event envelope and semantic configuration. It uses the
[Open University Learning Analytics Dataset](https://research.stem.open.ac.uk/ouanalyse/dataset/),
released under CC BY 4.0 by Jakub Kuzilek, Martin Hlosta, and Zdenek Zdrahal.
Source coverage and table definitions are described in the
[published data descriptor](https://pmc.ncbi.nlm.nih.gov/articles/PMC5704676/).

## CI and local tiers

| Tier | Where | `APRIL_OULAD_LEARNERS` | `APRIL_OULAD_ROUND_TWO` | Runtime (indicative) |
| --- | --- | --- | --- | --- |
| **PR / main** | `.github/workflows/validation.yml` only | — (OULAD not run) | — | ~6 min mock validation |
| **Nightly** | `.github/workflows/validation-oulad.yml` | `24` (default) | off | ~2–3 min ingest + reports |
| **Local smoke** | Your machine | `24` | off | Same as nightly |
| **Deep stress** | Manual workflow dispatch or local | default or raise | `1` | Multi-offering replay; see Round two below |

Pull requests do **not** download OULAD. Use nightly or a local run before large semantic or
reporting changes that affect education mappings or cross-offering identity.

## Run

Use the repository’s local PostgreSQL test setup. Download and keep the archive
outside the repository.

```sh
mkdir -p /tmp/april-oulad
curl --fail --location \
  'https://archive.ics.uci.edu/static/public/349/open+university+learning+analytics+dataset.zip' \
  --output /tmp/april-oulad/oulad.zip
APRIL_OULAD_ZIP=/tmp/april-oulad/oulad.zip \
  uv run pytest -q -s tests/validation/test_oulad_metrics.py
```

The UCI archive used for the first run had SHA-256
`f2ed1902616c1fe8d2824d872c0b7d2d72be435bf0124d077044fe4be2c6d3e4`.
The test is skipped when the environment variable is absent.
Increase `APRIL_OULAD_LEARNERS` to enlarge the deterministic sample. The test writes
to Django’s disposable test database and exercises April’s normal ingestion service.

## Mapping and checks

- The starter slice takes complete histories for a stable sample of registrations
  with recorded registration dates from course offering BBB/2014J. The archive
  uses `?` for some missing dates. The test uses the student ID as the actor, the offering
  as one group, and the offering plus student ID as an enrollment group.
- A registration supplies a registration event and identifies its enrollment.
  All selected registrations form the feature report’s eligibility population,
  independent of activity. Withdrawal and billing status are outside this sample.
- A VLE row becomes one activity event. Its resource identifier, type, and original
  click count are properties. Recorded day offsets are mapped to UTC midnight
  relative to an October 1 test anchor. The timestamps preserve day offsets
  without claiming the actual lesson start date, event time, or within-day order.
- The test compares results from the staff dashboard HTTP endpoint and project-bound
  MCP dashboard tool. A separate Python calculation over the source CSV rows checks
  active learners, first activity, 7- and 30-day power curves, registration-to-use
  retention, activation, and forum adoption, popularity, and frequency.
- The CSV checker counts source rows for milestone frequency and distinct days
  for active-day metrics. Counting clicks requires summing `sum_click`.
  Enrollment-level feature results describe participation in that offering.

## Interpreting run times

The test prints the enrollment and activity row counts, synchronous ingestion time,
dashboard and MCP wall times, and HTTP response size. Ingestion timing includes
normal per-event persistence. Dashboard and MCP are sequential, so a single run
is a smoke measurement and can include cache effects. These figures do not
establish concurrency limits or production latency.

## Recorded runs

| Sample | Activity rows | Result |
| --- | ---: | --- |
| 24 enrollments | 5,000 | All seven reports matched the CSV checks, HTTP, and MCP. |
| 96 enrollments | 18,394 | All seven matched. Ingestion took 114.23 s, HTTP took 0.832 s, and MCP took 0.907 s. The HTTP response was 22,072 bytes. |

## Round two

```sh
APRIL_OULAD_ZIP=/tmp/april-oulad/oulad.zip APRIL_OULAD_ROUND_TWO=1 \
  uv run pytest -q -s tests/validation/test_oulad_metrics.py -k multiple_offerings
uv run pytest -q tests/validation/test_oulad_metrics.py -k timestamp_boundaries
```

The larger run samples 60 DDD, 100 EEE, and 140 CCC enrollments from the same
2014J presentation. It prefers students who registered for more than one of these
offerings to exercise cross-offering identity. This is a stress sample, so its
rates do not estimate population rates for the university. It preserves activity
before the test window and does not load rows from its exclusive end onward.

The checker compares counts across offerings and per offering, checks late
first activity, and verifies that a full replay leaves stored counts and reports
unchanged. It also checks narrow and empty windows and bounded result rows.
The original run compared unfiltered HTTP and MCP results and verified filtered
HTTP results against the CSVs. The harness now sends the same per-offering filters
through MCP and compares each response to the corresponding HTTP result.

The exact-timestamp test uses a small synthetic learning fixture. An enrollment
can complete milestones in reverse order and still activate. A forum event at the
exclusive activation deadline counts toward a later-ending funnel but does not
count toward activation.

### Round-two results

The sample contained 300 enrollments, 158 distinct learners, and 1,260 mapped
learner-days shared across offerings. All seven reports matched the independent
CSV calculations. Per-offering HTTP results matched, and three unfiltered HTTP
and MCP reads returned identical results. Late first activity moved the expected
learner into the earlier bucket, and all 26,661 replays were accepted as
duplicates with identical dashboard results. The exact-timestamp test passed.

| Measurement | Observed |
| --- | ---: |
| Activity rows | 26,061 |
| Events including registrations and profile updates | 26,661 |
| Initial ingestion including withheld activity | 178.46 s |
| Full replay | 33.88 s |
| Median dashboard HTTP, three reads | 1.387 s |
| Median MCP, three reads | 1.389 s |
| HTTP response | 25,861 bytes |

These are local, sequential run times. This round exercised shared learners,
bounded outputs, and replay. Production capacity and concurrent-request
performance remain unmeasured.

After MCP gained dashboard filters, the 300-enrollment run passed again.
For each of DDD/2014J, EEE/2014J, and CCC/2014J, the filtered MCP response
matched the full filtered HTTP response. The independent CSV checks also
passed for each offering.
