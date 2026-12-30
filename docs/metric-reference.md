# April metric reference

This reference describes the calculations in the shared semantic reporting engine. It covers all
published report types and the account-health view. Product names, event names, thresholds, and
audiences in seed commands are template choices. For external evidence and open parity questions,
see [June research](research/june-platform-research.md). For configuration and transport, see
[Semantic reporting](semantic-reporting.md).

## Rules shared by reports

- **Scope.** Every calculation belongs to one project. Reports resolve published definitions in the
  selected product scope, with project-wide fallback. Behavior conditions determine which events
  qualify. Dashboard profile filters can further narrow the events or eligible groups.
- **Time.** Report windows use event occurrence time and include the start while excluding the end.
  Calendar buckets in this engine use UTC. Week buckets start Monday. Empty and partial bucket
  behavior varies by report.
- **Identity.** A user count uses the producer's exact `distinct_id`. A group count uses the explicit
  key under the selected group type. Multiple users can contribute to one group. Profile update
  events do not count as business activity.
- **State.** Current profile attributes and historic event occurrences serve different purposes.
  Reports below that use current profiles can produce a different historical result after a profile
  changes. See [Architecture](architecture.md) for the separate state-aware group query services.
- **Evidence.** Rates are expressed as percentages. Utilization can exceed 100%, and percentage
  change can be negative or exceed 100%. Bounded lists can omit evidence rows while totals
  still describe the full calculation. See [the runner](../src/analytics_platform/semantics/reporting.py)
  and [configuration validation](../src/analytics_platform/semantics/reporting_contracts.py).

## Activity

| Report | Calculation | Time and edge cases |
| --- | --- | --- |
| KPI (`kpi`) | Count qualifying event occurrences, distinct actors, or distinct group keys, depending on the configured metric. There is no population denominator. | Returns zero for an empty count. Compares with the immediately preceding equal-duration window. Absolute change is current minus previous. Percentage change is 100 × change ÷ previous, or null when previous is zero. |
| Active users or groups (`trend`) | Count distinct qualifying actors or group keys in each UTC calendar bucket. The same entity can count once in each bucket. An event-volume trend counts occurrences instead. | Day, week, or month. Every bucket in the selected range is emitted, including zeros. Partial buckets include only events inside the selected range. |
| New users or groups (`trend`, `cohort_mode: first_seen`) | Find each entity’s earliest matching event in available history, applying the report’s scope. Count the entity once if that event falls inside the selected range. | Uses the same day, week, or month buckets and fills empty buckets with zero. Earlier ingested history can change the first-seen date. Choosing a different behavior changes what being new means. |
| Group ranking (`ranking`) | Count qualifying events or distinct actors per group and rank by the configured direction. | Only groups with matching activity appear. Group key breaks ties. The result list is bounded. |

**Worked example.** Two agents at one account make three calls. One agent made a call before this
week. This week has three calls, two active agents, one active account, and one agent new to calling.
The account is already known to the calling trend.

## Power usage and engagement

**Power usage (`power_usage`).** For the configured behavior, count distinct UTC days per user or
group and bucket entities by the exact day count. A bucket’s percentage is
`100 × entities in bucket ÷ active entities in the window`. An account’s active days are the union
of qualifying days across its users. Ten qualifying events on one day contribute one active day.
The report uses the trailing 7 or 30 complete UTC days within the selected period. If the selected
period contains too few complete days, the window and active population are null. With a full window
and zero activity, bucket counts are zero and percentages are null.

**Engagement tiers (`engagement`).** Classify eligible groups as power, active, light, or dormant
using configurable thresholds for qualifying event counts or distinct active days. Optional
normalization multiplies the observed count by configured normalization days divided by the
selected window’s duration in days. The runner evaluates the power threshold first, then active,
then classifies positive usage as light and zero usage as dormant. Eligibility uses current group
profiles. This is a classification over eligible groups, while the power curve is a distribution
over active entities.

**Fixture.** Two active users use a feature on one and three days respectively. A third eligible user
has no usage. Power usage shows 50% at one day and 50% at three days. An engagement tier report can
include inactive eligible groups in its dormant segment.

## Retention, activation, and funnels

**Retention (`retention`).** The entity can be a user or group. In `first_seen` mode, each entity
enters the weekly or monthly cohort of its earliest matching entry event. In `active_period` mode,
it can enter every interval in which the entry behavior occurs. Set `return_behavior_key` to use a
different qualifying action for returns. The cohort size is the number of entrants. Offset zero is
the acquisition baseline. Each later cell counts distinct entrants with a qualifying return in
that interval and divides by cohort size. Aggregate retention divides the sum of retained counts by
the sum of cohort sizes for each offset. It excludes buckets
that extend past the report end; those cells are returned with `complete: false`. A 2-member cohort with 1 returner and an 8-member cohort with 2
returners give an aggregate of 30%. This measures behavior.

**Activation (`activation`).** Each milestone’s numerator is the count of eligible groups that met
its configurable minimum event count, which defaults to one. Overall activation counts groups that
met every milestone. All rates share the same denominator, including zero-completion groups. By
default, the denominator is the selected current-profile audience and events are measured in the
report window. With `entry_behavior_key` and `window_days`, the denominator is eligible groups whose
first matching entry falls inside the report window. Each group’s countdown starts at entry. Its
events qualify through the earlier of its exclusive deadline and the report end. Recent entrants
can have partial follow-up and are reported as `in_progress` until the report reaches their
deadline, then `not_activated`. Milestones can occur in any order. Empty denominators yield 0%.

**Funnels (`funnel`).** Count distinct correlation keys that reach each configured step in order.
The key can be a group, actor, or supported event property. A step names either a raw event and
product or a `behavior_key`, which applies that behavior's complete condition. Each step requires a distinct later
occurrence, with timestamp and UUID ordering occurrences. Optional `conversion_window_days`
limits elapsed time between consecutive steps, and repeating a step restarts its window; omitted means no inter-step limit inside the report
window. The denominator is the set that reached the first step. Each step returns conversion from
the start; steps after the first also return `conversion_rate_from_previous`. Overall completion
uses the final step as its numerator. The empty starter cohort yields 0%. The report window bounds
all steps.
Explicit group filters can use supported state bases, and dashboard profile filters use current
state. See [the funnel service](../src/analytics_platform/analytics/group_queries.py).

**Fixture.** Two users enter a flow. Both complete A and B within their allotted windows, but one
does B before A. When represented as two groups, the unordered checklist can show 100% for both
milestones while the ordered funnel shows 50% final conversion.

## Feature adoption and audit

**Eligible adoption (`feature_adoption`).** The numerator is the number of eligible groups that
performed the feature’s configured behavior at least once in the interval. The denominator is
the number of groups in the published audience evaluated against current profiles. Repeated
events increase matching event volume while each group contributes at most one adopter. The
response includes the adoption count, eligible count, total qualifying events, and bounded
group evidence. An empty denominator yields 0% in the current contract.

**Feature audit (`feature_audit`).** The base audit compares adoption and event volume for selected
features. With both `feature_population_behavior_key` and `activity_behavior_key`, the audit adds:

| Metric | Numerator | Denominator |
| --- | --- | --- |
| Popularity | Distinct groups that used the feature and also match the configured feature population. | Distinct groups matching the feature-population behavior in the selected period. Configure it to represent the relevant feature set, including features outside the displayed list. |
| Active-day frequency | Distinct group-day pairs with both feature usage and configured product activity. | All distinct group-day pairs with configured product activity. Every qualifying group-day has equal weight. |

Both calculations use the same current-profile audience and period. Each optional percentage
is null when its denominator is empty. If four accounts are eligible, three use any feature, and
one uses the selected feature, adoption is 25% and popularity is 33.33%. If that feature accounts
for three of ten product-active account-days, frequency is 30%.

**Usage depth and repeat use.** Semantic adoption exposes total volume and per-group counts. The
generic group adoption query also exposes median events per adopting group with explicit state
bases. Feature repeat usage can be configured through retention. The standalone Contact Center
prototype has its own depth, stickiness, and abandonment calculations. Its runtime and rules
are documented separately. [Prototype guide](../prototypes/contact-center-pm/README.md)

## Account usage and risk

**Period comparison (`period_comparison`).** Count qualifying events per eligible group across two
equal windows. Use the preceding window or split the selected period into equal earlier and later
halves. Both populations use current profiles. Percentage change is
`100 × (later − earlier) ÷ earlier`, rounded to two decimals before threshold classification.
Zero earlier activity produces a null percentage and either dormant or newly active status.
A positive earlier count followed by zero yields −100% and became inactive status. With activity
on both sides, inclusive positive and negative thresholds classify increases and declines.
Remaining groups are steady. Newly active here means active compared with the baseline window.

**Slipping away (`slipping_away`).** Count current-profile eligible groups with at least the
configured minimum qualifying events before the inactivity cutoff and zero qualifying events at or
after it. Prior activity is evaluated across ingested history before the cutoff (not only the
selected window). The cutoff is the report end minus configured
inactivity days. Each result exposes its last qualifying occurrence, elapsed whole days, and
prior and recent counts. An account with no observed prior use does not qualify. This is a
behavioral risk signal. Subscription cancellation requires authoritative lifecycle data.

**Seat utilization (`seat_utilization`).** For each eligible group, count distinct active actors
for the configured behavior and divide by the licensed seat count from the current profile.
Roll up licensed and active seats across groups before dividing for the headline utilization rate.
Unused seats in the summary sum each group’s nonnegative `licensed − active` gap. Counts can exceed
the license on a single account, so utilization can exceed 100%. Per-account unused seats are
floored at zero. Missing, boolean,
negative, or nonnumeric license values are excluded and counted as missing. Nonnegative numeric
values are converted to integers. A zero license count yields 0% with the current contract.

**Account health (`get_account_health`).** Composes usage, feature, activation, engagement,
comparison, and inactivity evidence from the configured dashboard. Accounts outside the configured
engagement audience are `not_eligible`. Slipping-away evidence takes precedence over declined or
became-inactive comparison signals (needs attention). Engagement with no observed core usage in the
period is `dormant`. Otherwise the status is healthy. A recent activity
list is separate from the selected-period calculations. Treat the classification as a description
of observed behavior, with no subscription or causality inference.

## Adding or changing a metric

Add its exact entity, event or state inputs, numerator, denominator, comparison or cohort basis,
time boundaries, zero and missing-data behavior, and a hand-calculated example to this reference.
Link the relevant implementation and tests when they live outside the shared runner. For
vendor-influenced metrics, record the evidence and any April-specific decisions in the relevant
research note. See the repository skill [Adding April metrics](../.agents/skills/adding-april-metrics/SKILL.md).
