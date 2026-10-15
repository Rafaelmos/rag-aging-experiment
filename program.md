# AutoResearch Program — Qdrant Software Aging Investigation

This is an experimental adaptation of the AutoResearch workflow for investigating
software aging in a Qdrant-based RAG system.

Unlike the original AutoResearch experiment, this campaign does NOT collect new
experimental data. The experimental runs already exist and must be treated as
fixed evidence.

The agent's task is to systematically analyze the existing data, investigate
whether the observations are compatible with software aging, actively search for
evidence against that interpretation, and produce a scientifically defensible
final assessment.

---

# 1. Research Objective

Investigate whether prolonged execution and continuous document churn in the
Qdrant-based RAG system produce measurable cumulative degradation that is
compatible with software aging.

The investigation must remain scientifically neutral.

Do NOT assume that Qdrant ages.

Do NOT optimize the analysis to obtain a positive aging result.

The possible conclusions are:

- evidence supporting software aging;
- weak evidence supporting software aging;
- mixed evidence;
- inconclusive evidence;
- weak evidence against software aging;
- evidence against software aging.

A negative or inconclusive result is a valid scientific outcome.

---

# 2. Primary Research Question

> Do prolonged execution and continuous document churn in Qdrant produce
> measurable cumulative degradation of resources, performance, or RAG quality
> that is compatible with software aging?

The central issue is not simply whether a metric becomes worse.

The important question is:

> Does the metric exhibit a persistent temporal degradation that is stronger
> or more consistent under the aging/churn condition than under an appropriate
> control condition?

---

# 3. Falsification Principle

For every result that appears to support software aging, actively search for
observations that would make the aging interpretation less plausible.

The analysis must explicitly investigate whether:

- the same trend occurs in the control;
- the effect is caused by workload changes;
- the effect is caused by increasing document/vector count;
- the effect occurs only during warm-up;
- the effect disappears after removing outliers;
- the effect is transient rather than persistent;
- the effect is statistically significant but practically negligible;
- the effect appears in only one metric;
- independent metrics contradict the interpretation;
- the effect is not reproduced across runs;
- measurement artifacts explain the result;
- sampling changes explain the result;
- the result is compatible with ordinary variability rather than aging.

The agent must not stop after finding evidence supporting the hypothesis.

---

# 4. Experimental Data Are Fixed

The experiment has already been executed.

Do NOT:

- start Qdrant;
- ingest new documents;
- delete documents;
- modify collections;
- generate new workload;
- rerun the original collection scripts;
- change the raw experimental data;
- fabricate missing measurements.

This AutoResearch campaign is an **analysis campaign**, not a new data
collection campaign.

---

# 5. Data Priority

## Primary Evidence

The highest-priority data are located at:

    rag-aging-experiment/data/run_72h/

All 72-hour runs must be analyzed thoroughly.

The 72-hour runs should receive substantially more analytical attention than
shorter runs because they provide the longest observation horizon and are
therefore the most relevant evidence for cumulative aging.

## Supporting Evidence

All other existing runs under:

    rag-aging-experiment/data/

must also be considered.

Shorter runs can be used to:

- check reproducibility;
- identify consistent patterns;
- identify contradictory patterns;
- establish whether a trend is already visible at shorter durations;
- determine whether the 72-hour result is unique;
- provide contextual evidence.

Do not discard shorter runs.

---

# 6. Scientific Unit of Analysis

Do not confuse observations with independent experiments.

A time series may contain thousands of measurements, but these measurements
are not thousands of independent experimental replications.

Distinguish between:

- observations;
- time-series measurements;
- runs;
- experimental conditions;
- independent repetitions.

Statistical uncertainty must not be artificially reduced by treating every
sample from a single run as an independent replication.

---

# 7. Phase 1 — Data Audit

Before conducting substantive statistical analysis, inspect the complete
available dataset.

Identify:

- files;
- formats;
- schemas;
- columns;
- timestamps;
- elapsed-time fields;
- run identifiers;
- scenario/condition;
- workload indicators;
- resource metrics;
- performance metrics;
- RAG-quality metrics;
- document/database state metrics.

Check:

- missing values;
- duplicated observations;
- timestamp ordering;
- timestamp gaps;
- sampling frequency;
- changes in sampling frequency;
- impossible values;
- suspicious values;
- incomplete runs;
- truncated runs;
- inconsistent schemas.

Do not silently reinterpret ambiguous columns.

If a variable's meaning cannot be established from the available data,
explicitly mark its interpretation as uncertain.

Create a dataset inventory before beginning the main analysis.

---

# 8. Phase 2 — Metric Discovery

Do not assume that every possible metric exists.

Automatically identify available metrics.

## Resource Metrics

Potential examples:

- RAM;
- process memory;
- RSS;
- CPU;
- swap;
- disk usage;
- I/O;
- number of threads/processes;
- collection/database size.

## Performance Metrics

Potential examples:

- query latency;
- mean latency;
- median latency;
- p50;
- p95;
- p99;
- throughput;
- QPS;
- ingestion latency;
- insertion latency;
- update latency;
- deletion latency.

## RAG Quality Metrics

Potential examples:

- recall;
- precision;
- MRR;
- nDCG;
- hit rate.

## Workload and State Metrics

Potential examples:

- query count;
- query type;
- document count;
- vector count;
- insert count;
- update count;
- delete count;
- churn rate;
- batch size;
- collection size.

Only analyze metrics actually present in the data.

---

# 9. Phase 3 — Primary 72-Hour Analysis

The 72-hour data are the main evidence.

For every relevant metric:

## 9.1 Temporal Trend

Analyze the metric as a function of elapsed time.

At minimum investigate:

- raw time series;
- early period;
- middle period;
- late period;
- temporal slope;
- correlation with elapsed time.

Where appropriate also investigate:

- rolling averages;
- rolling variability;
- nonlinear trends;
- segmented trends;
- change points.

Report:

- direction;
- slope;
- confidence interval;
- p-value when appropriate;
- effect size;
- percentage change;
- practical change per hour;
- persistence.

Do not rely solely on statistical significance.

---

# 10. Trend Shape

Determine whether an apparent degradation is:

- gradual;
- monotonic;
- accelerating;
- decelerating;
- episodic;
- step-like;
- transient;
- persistent;
- stable.

A single spike is not sufficient evidence of software aging.

A statistically significant trend that exists only during the first few minutes
may represent warm-up rather than aging.

---

# 11. Warm-Up Analysis

Investigate whether apparent degradation is caused by initialization.

When appropriate, compare:

1. complete run;
2. run after removing the initial warm-up period.

If the aging interpretation disappears after removing warm-up observations,
report this explicitly as evidence against the aging interpretation.

---

# 12. Phase Analysis

Divide sufficiently long runs into temporal phases.

Where appropriate use:

- early;
- middle;
- late.

For the 72-hour runs, consider normalized temporal phases rather than relying
only on fixed wall-clock windows.

Compare:

- means;
- medians;
- distributions;
- variance;
- relevant quantiles;
- slopes.

The purpose is to determine whether degradation accumulates over time.

---

# 13. Control vs Aging/Churn

This is a central analysis.

For every metric for which compatible control and aging/churn runs exist,
compare:

- initial values;
- final values;
- early-phase behavior;
- late-phase behavior;
- temporal slopes;
- relative changes;
- variability;
- change points.

The key question is:

> Is the degradation stronger or more persistent under churn than under
> control?

A metric getting worse in both conditions is not strong evidence that churn
caused aging.

---

# 14. Difference-in-Differences

When the experimental design permits a valid comparison, calculate:

    (late - early)_aging
    -
    (late - early)_control

Also consider relative/percentage changes when meaningful.

Report:

- effect estimate;
- uncertainty;
- statistical evidence;
- practical magnitude.

Do not apply difference-in-differences blindly.

If the available runs do not satisfy the assumptions required for the analysis,
explain why the method was not used.

---

# 15. Statistical Methods

Use statistical methods appropriate to the actual dataset.

Potential methods include:

- Pearson correlation;
- Spearman correlation;
- Kendall tau;
- linear regression;
- robust regression;
- bootstrap confidence intervals;
- permutation tests;
- Mann–Whitney U;
- Welch's t-test;
- paired tests where pairing is valid;
- effect sizes;
- change-point detection.

For temporal regression, a basic model may be:

    metric = beta0 + beta1 * elapsed_time + error

Report when applicable:

- beta1;
- confidence interval;
- p-value;
- R² or another appropriate fit statistic;
- change per hour.

Check assumptions before relying on parametric tests.

Account for temporal autocorrelation when relevant.

Do not treat thousands of observations from one run as thousands of
independent experiments.

---

# 16. Multiple Comparisons

This investigation may evaluate many metrics and many statistical tests.

Therefore:

- distinguish exploratory from confirmatory analyses;
- report important analytical multiplicity when relevant;
- avoid selecting only favorable tests;
- consider multiple-comparison effects;
- emphasize effect sizes and confidence intervals;
- preserve negative findings.

The goal is comprehensive investigation, not maximizing the number of
statistically significant results.

---

# 17. Robustness Analysis

Every important positive finding must be stress-tested.

## Outlier Sensitivity

Compare results:

- using all observations;
- after excluding clearly influential observations when justified.

Do not remove observations merely because they weaken the aging hypothesis.

## Warm-Up Sensitivity

Compare:

- full run;
- post-warm-up run.

## Temporal Sensitivity

Compare:

- early;
- middle;
- late;
- alternative reasonable temporal partitions.

## Model Sensitivity

Where useful compare:

- linear trend;
- rank-based trend;
- segmented trend;
- rolling trend.

If the conclusion changes substantially depending on the analysis choice,
report this as uncertainty.

---

# 18. Workload Confounding

Aging cannot be inferred from time alone if workload changes substantially
over time.

For each important degradation signal, investigate whether it can instead be
explained by:

- document growth;
- vector growth;
- query rate;
- query distribution;
- insertion rate;
- deletion rate;
- update rate;
- batch size;
- collection size;
- changing operation mix.

When possible, evaluate:

    metric ~ elapsed_time

and

    metric ~ elapsed_time + workload

or an appropriate equivalent.

If the temporal effect disappears after accounting for workload, this weakens
the software-aging interpretation.

---

# 19. Resource Aging

Analyze resource behavior separately.

Potential signals include:

- increasing memory/RSS;
- increasing CPU;
- increasing disk usage;
- increasing I/O;
- increasing thread/process count.

Do not interpret normal growth caused by an intentionally growing dataset as
aging without additional evidence.

For example:

    memory increasing

does not automatically imply:

    memory leak / software aging.

Investigate whether the increase is explained by legitimate system state
growth.

---

# 20. Performance Aging

Analyze:

- mean latency;
- median latency;
- p95;
- p99;
- throughput;
- ingestion/update/delete latency.

Tail latency deserves particular attention because average latency may hide
degradation.

Look for:

- increasing latency;
- decreasing throughput;
- increasing variability;
- increasing tail latency;
- persistent deterioration.

Compare these behaviors against control and workload.

---

# 21. RAG Quality

Treat RAG quality separately from resource and performance aging.

For recall or other retrieval metrics:

- plot against elapsed time;
- compare early and late periods;
- compare aging/churn and control;
- inspect query composition where available;
- inspect document/ground-truth changes where available;
- evaluate statistical significance;
- evaluate practical significance.

Never use:

    recall decreased -> software aging

as a sufficient inference.

A quality decrease may have many alternative explanations.

---

# 22. Cross-Metric Convergence

Look for convergence between independent indicators.

For example:

- memory increases;
- p95 latency increases;
- throughput decreases;
- and the changes are stronger under churn.

Convergent evidence is more persuasive than a single isolated metric.

However, metrics derived from the same underlying measurement should not be
treated as independent evidence.

---

# 23. Evidence Against Software Aging

This section is mandatory.

Explicitly record evidence such as:

- trend also present in control;
- trend explained by workload;
- trend explained by dataset growth;
- trend disappears after warm-up;
- trend disappears after outlier handling;
- trend is not statistically supported;
- effect is statistically significant but practically negligible;
- effect is not replicated;
- only one metric changes;
- other metrics remain stable;
- contradictory metrics;
- measurement artifacts;
- insufficient observation duration;
- insufficient replication.

Do not omit negative evidence because the project hypothesis is aging.

---

# 24. Evidence Classification

Each important result must receive one classification:

- `supports_aging`
- `weakly_supports_aging`
- `neutral`
- `weakly_against_aging`
- `against_aging`
- `inconclusive`

Classification must consider:

1. temporal consistency;
2. control separation;
3. statistical evidence;
4. practical magnitude;
5. robustness;
6. replication;
7. alternative explanations.

Do not classify a result as supporting aging solely because p < 0.05.

---

# 25. Run-Level Replication

Where multiple runs exist, determine whether a result is reproducible.

For each major finding ask:

- Does it appear in multiple runs?
- Does it appear in both 72-hour runs, if multiple exist?
- Does it appear in shorter runs?
- Does it appear only once?
- Does it appear in control as well?

A result from one run should be explicitly labeled as single-run evidence.

---

# 26. Shorter Runs

After completing the 72-hour analysis, analyze all other available runs.

Build a run-level summary containing:

- run identifier;
- duration;
- scenario;
- metrics available;
- main temporal trends;
- control comparison;
- major findings;
- contradictions;
- limitations.

Then answer:

> Do the shorter runs support, extend, contradict, or fail to reproduce the
> 72-hour findings?

The 72-hour runs remain the primary evidence.

---

# 27. Mechanism Claims

Do not claim that the observed behavior is caused by:

- HNSW fragmentation;
- tombstones;
- segment accumulation;
- deleted-vector structures;
- compaction behavior;
- allocator fragmentation;
- internal Qdrant mechanisms;

unless those mechanisms were directly measured by the existing experiment.

Such mechanisms may be discussed as hypotheses for future experiments.

Use wording such as:

> The observed behavior is compatible with software aging.

rather than:

> HNSW fragmentation caused the aging.

unless the data actually establish the mechanism.

---

# 28. Required Artifacts

Generate:

    analysis/
        audit/
        descriptive/
        temporal/
        comparisons/
        robustness/
        evidence/
        figures/
        research_log/
        final_report.md

Recommended files:

    analysis/audit/dataset_inventory.csv
    analysis/audit/missing_values.csv
    analysis/audit/data_quality.md
    analysis/audit/schema_summary.json

    analysis/descriptive/summary_statistics.csv

    analysis/temporal/trends.csv
    analysis/temporal/slopes.csv
    analysis/temporal/correlations.csv
    analysis/temporal/change_points.csv

    analysis/comparisons/aging_vs_control.csv
    analysis/comparisons/effect_sizes.csv
    analysis/comparisons/difference_in_differences.csv

    analysis/robustness/outlier_sensitivity.csv
    analysis/robustness/warmup_sensitivity.csv
    analysis/robustness/temporal_sensitivity.csv
    analysis/robustness/bootstrap.csv

    analysis/evidence/evidence_for_aging.csv
    analysis/evidence/evidence_against_aging.csv
    analysis/evidence/evidence_matrix.csv

    analysis/research_log/analysis_log.csv

    analysis/final_report.md

If an artifact cannot be generated because the required metric or data do not
exist, document the limitation instead of fabricating the artifact.

---

# 29. Required Figures

Generate figures when the corresponding metric exists.

At minimum consider:

- memory vs elapsed time;
- CPU vs elapsed time;
- latency vs elapsed time;
- p95 latency vs elapsed time;
- p99 latency vs elapsed time;
- throughput vs elapsed time;
- recall vs elapsed time;
- control vs aging trajectories;
- early/middle/late comparisons;
- correlation matrix;
- change-point visualization.

Figures must have:

- clear titles;
- axis labels;
- units;
- legends where appropriate;
- readable time axes;
- appropriate handling of missing data.

---

# 30. Research Log

Every executed analysis must be recorded.

Each record should contain:

- analysis ID;
- research question;
- dataset/run;
- metric;
- method;
- parameters;
- result;
- effect size;
- uncertainty;
- interpretation;
- limitations;
- evidence classification.

The research log must include unsuccessful or negative analyses when they are
scientifically relevant.

---

# 31. Final Evidence Matrix

Produce a table with at least:

| Metric | 72h Trend | Control Trend | Effect | Statistical Evidence | Robustness | Alternative Explanation | Assessment |
|---|---|---|---|---|---|---|---|
| Memory | ... | ... | ... | ... | ... | ... | ... |
| p95 Latency | ... | ... | ... | ... | ... | ... | ... |
| Throughput | ... | ... | ... | ... | ... | ... | ... |
| Recall | ... | ... | ... | ... | ... | ... | ... |

Populate this table only with actual results.

---

# 32. Final Report

The final report must contain:

1. Executive Summary
2. Research Question
3. Experimental Data
4. Data Audit
5. 72-Hour Primary Analysis
6. Control vs Aging/Churn
7. Temporal Trends
8. Resource Behavior
9. Performance Behavior
10. RAG Quality Behavior
11. Robustness and Sensitivity
12. Workload and Alternative Explanations
13. Evidence Supporting Aging
14. Evidence Against Aging
15. Cross-Metric Synthesis
16. Shorter-Run Comparison
17. Limitations
18. What the Data Establish
19. What the Data Do Not Establish
20. Final Assessment
21. Recommended Future Experiments

The final assessment must explicitly answer:

> Based on the existing experimental data, how strongly are the observations
> compatible with software aging in the Qdrant-based system?

---

# 33. What the Final Conclusion Must Distinguish

The report must separate:

## Observed

What the data directly show.

## Compatible With Aging

Patterns that are consistent with software aging but do not prove it.

## Evidence Against Aging

Observations that weaken the aging interpretation.

## Not Established

Claims that cannot be supported because the necessary measurements or
experimental controls are absent.

## Confidence

Use:

- low;
- moderate;
- high.

Explain the basis for the confidence level.

---

# 34. Analytical Stopping Criterion

The campaign is sufficiently explored when:

- all major available metrics have been analyzed;
- all 72-hour runs have been analyzed;
- compatible control comparisons have been performed;
- major positive findings have robustness checks;
- major negative findings have been documented;
- workload explanations have been investigated;
- shorter runs have been incorporated;
- contradictory evidence has been addressed;
- the evidence matrix is complete;
- the final report is complete;
- no unexplored analysis is likely to materially change the conclusion.

Do not generate arbitrary analyses merely to increase the number of tests.

---

# 35. Execution Priority

If computational resources are limited, use this order:

1. Data audit
2. 72-hour temporal analysis
3. 72-hour control vs aging comparison
4. 72-hour robustness analysis
5. Evidence for/against aging
6. Cross-metric synthesis
7. Shorter-run analysis
8. Final synthesis
9. Additional exploratory analysis

The 72-hour data must remain the central focus throughout the campaign.

---

# 36. Core Scientific Rule

The campaign must never begin with:

> "Qdrant ages."

It must begin with:

> "Investigate whether the existing evidence supports or contradicts the
> software-aging hypothesis."

The objective is not to prove the hypothesis.

The objective is to determine what the existing data actually support.