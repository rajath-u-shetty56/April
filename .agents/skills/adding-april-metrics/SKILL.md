---
name: adding-april-metrics
description: Use when researching, adding, or changing an April analytics metric, including vendor parity, report formulas, eligibility, and dashboard or MCP results.
---

# Adding April metrics

Start at [AGENTS.md](../../../AGENTS.md), [docs/README.md](../../../docs/README.md), [the metric reference](../../../docs/metric-reference.md), and [semantics AGENTS.md](../../../src/analytics_platform/semantics/AGENTS.md). For June-related work, read the relevant row in [june-feature-parity.md](../../../docs/research/june-feature-parity.md) before proposing a new report type. Check the current branch and inspect the runner, configuration, seeds, and focused tests for the metric. Identify whether the request is research, implementation, or both. End a research-only pass with the evidence and open decisions.

## Research the metric

When a metric has an external precedent, browse the web before proposing its contract.
Search the vendor’s metric name and synonyms, then search for the confusing parts
directly, such as `denominator`, `active days`, `first event`, `exact period`, or
`historical audience`. Open the sources and read the relevant sections.

- Use primary material. Check the help articles against dated release notes, launch posts,
  founder playbooks, screenshots, demos or transcripts, and published query examples.
  Choose sources that can clarify the disputed behavior. A launch post can establish
  what shipped, while a worked example can establish the denominator.
- If a relevant page is gone or changed, try the Wayback Machine or another public
  archive and note access gaps. Use secondary reporting for corroboration and context.
- Record source URLs, dates when known, and what each source establishes. Separate
  confirmed behavior, inference, and April’s decision. Flag disagreements and unknowns.
  Distinguish vendor product behavior from a playbook’s recommendations.
- Stop when the formula and meaningful alternatives have evidence or the remaining
  uncertainty is documented. A live comparison with equivalent inputs can establish
  observed parity for those inputs. A literature review establishes documented behavior.

For a June-style feature audit, check the popularity denominator separately from the
eligible adoption denominator. Look for the day-based frequency example and verify whether
the source specifies how it aggregates across accounts. See
[june-feature-parity.md](../../../docs/research/june-feature-parity.md) and
[june-platform-research.md](../../../docs/research/june-platform-research.md).

## Define, implement, and verify

1. Write the proposed contract before changing the code. Specify entity and identity key,
   qualifying events or state, numerator and denominator, current or historical eligibility,
   time boundaries and timezone, cohort or comparison basis, and missing/zero behavior.
   Make the default behavior and compatibility with existing definitions explicit.
2. Add a hand-calculated failing test through the existing service entry point. Choose a
   fixture that distinguishes plausible implementations. For example, include inactive
   eligible accounts, a feature outside the displayed list, and repeat events on the same
   day so adoption, popularity, and frequency can each have a different answer.
3. Implement the smallest reusable calculation in the shared service. Put product-specific
   choices in published definitions or seed templates. Keep dashboard and MCP on the same
   runner and keep identity handling, evidence, and results bounded by the existing
   contracts. Apply model changes through migrations.
4. Update the metric reference and add or update the relevant research note with source
   findings and April-specific decisions. Exercise the normal dashboard or MCP path when
   the interface changes and run the checks in [the repository guide](../../../AGENTS.md).
   Report verified results and any remaining evidence gaps.
