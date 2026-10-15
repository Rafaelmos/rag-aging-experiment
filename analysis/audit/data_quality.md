# Data Quality & Schema Audit

- **Analysis Version**: `qdrant-aging-autoresearch-v2`
- **Total Datasets/Slices Discovered**: 54
- **Primary (72h) Datasets**: 7
- **Supporting Datasets**: 47

## Dataset Inventory

- `data/pilot_30min/metrics_c0_idle_1800_sec.csv`: 322 rows, 51 cols, priority=`supporting`, run=`pilot_30min`, scenario=`c0_idle`, duration_h=`0.4992`, median_dt_s=`5.5368`, gaps=0, dup_ts=0, impossible=0
- `data/pilot_30min/metrics_c1_stable_1800_sec.csv`: 322 rows, 51 cols, priority=`supporting`, run=`pilot_30min`, scenario=`c1_stable`, duration_h=`0.4992`, median_dt_s=`5.5364`, gaps=0, dup_ts=0, impossible=0
- `data/pilot_30min/metrics_c2_steady_churn_1800_sec.csv`: 321 rows, 51 cols, priority=`supporting`, run=`pilot_30min`, scenario=`aging`, duration_h=`0.4986`, median_dt_s=`5.5442`, gaps=0, dup_ts=0, impossible=0
- `data/pilot_30min/metrics_c3_bursty_churn_1800_sec.csv`: 321 rows, 51 cols, priority=`supporting`, run=`pilot_30min`, scenario=`aging`, duration_h=`0.4985`, median_dt_s=`5.5415`, gaps=0, dup_ts=0, impossible=0
- `data/pilot_30min/query_latency_c1_stable_1800_sec.csv`: 4465 rows, 8 cols, priority=`supporting`, run=`pilot_30min`, scenario=`c1_stable`, duration_h=`0.4999`, median_dt_s=`0.0032`, gaps=892, dup_ts=0, impossible=0
- `data/pilot_30min/query_latency_c2_steady_churn_1800_sec.csv`: 6097 rows, 8 cols, priority=`supporting`, run=`pilot_30min`, scenario=`aging`, duration_h=`0.4996`, median_dt_s=`0.0044`, gaps=1275, dup_ts=0, impossible=0
- `data/pilot_30min/query_latency_c3_bursty_churn_1800_sec.csv`: 5073 rows, 8 cols, priority=`supporting`, run=`pilot_30min`, scenario=`aging`, duration_h=`0.4997`, median_dt_s=`0.0036`, gaps=1432, dup_ts=0, impossible=0
- `data/queries.json`: 1 rows, 4 cols, priority=`supporting`, run=`queries`, scenario=`queries_json`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_24h/metrics_c0_idle_86400_sec.csv`: 15436 rows, 51 cols, priority=`supporting`, run=`run_24h`, scenario=`c0_idle`, duration_h=`23.9985`, median_dt_s=`5.5359`, gaps=0, dup_ts=0, impossible=0
- `data/run_24h/metrics_c1_stable_86400_sec.csv`: 15440 rows, 51 cols, priority=`supporting`, run=`run_24h`, scenario=`c1_stable`, duration_h=`23.9993`, median_dt_s=`5.5341`, gaps=0, dup_ts=0, impossible=0
- `data/run_24h/metrics_c2_steady_churn_86400_sec.csv`: 15387 rows, 51 cols, priority=`supporting`, run=`run_24h`, scenario=`aging`, duration_h=`23.9993`, median_dt_s=`5.5436`, gaps=0, dup_ts=0, impossible=0
- `data/run_24h/metrics_c3_bursty_churn_86400_sec.csv`: 15407 rows, 51 cols, priority=`supporting`, run=`run_24h`, scenario=`aging`, duration_h=`23.9994`, median_dt_s=`5.5413`, gaps=0, dup_ts=0, impossible=0
- `data/run_24h/query_latency_c1_stable_86400_sec.csv`: 214095 rows, 8 cols, priority=`supporting`, run=`run_24h`, scenario=`c1_stable`, duration_h=`23.9998`, median_dt_s=`0.0033`, gaps=42818, dup_ts=0, impossible=0
- `data/run_24h/query_latency_c2_steady_churn_86400_sec.csv`: 290738 rows, 8 cols, priority=`supporting`, run=`run_24h`, scenario=`aging`, duration_h=`23.9999`, median_dt_s=`0.0052`, gaps=78580, dup_ts=0, impossible=0
- `data/run_24h/query_latency_c3_bursty_churn_86400_sec.csv`: 242827 rows, 8 cols, priority=`supporting`, run=`run_24h`, scenario=`aging`, duration_h=`23.9995`, median_dt_s=`0.0036`, gaps=69850, dup_ts=0, impossible=0
- `data/run_72h/metrics_c0_idle_259200_sec.csv`: 46380 rows, 56 cols, priority=`primary`, run=`run_72h`, scenario=`c0_idle`, duration_h=`71.999`, median_dt_s=`5.5315`, gaps=0, dup_ts=0, impossible=0
- `data/run_72h/metrics_c1_stable_259200_sec.csv`: 46385 rows, 56 cols, priority=`primary`, run=`run_72h`, scenario=`c1_stable`, duration_h=`71.9989`, median_dt_s=`5.5303`, gaps=0, dup_ts=0, impossible=0
- `data/run_72h/metrics_c2_steady_churn_259200_sec.csv`: 46249 rows, 56 cols, priority=`primary`, run=`run_72h`, scenario=`aging`, duration_h=`71.9992`, median_dt_s=`5.5357`, gaps=0, dup_ts=0, impossible=0
- `data/run_72h/metrics_c3_bursty_churn_259200_sec.csv`: 46323 rows, 56 cols, priority=`primary`, run=`run_72h`, scenario=`aging`, duration_h=`71.9989`, median_dt_s=`5.5324`, gaps=0, dup_ts=0, impossible=0
- `data/run_72h/query_latency_c1_stable_259200_sec.csv`: 642670 rows, 8 cols, priority=`primary`, run=`run_72h`, scenario=`c1_stable`, duration_h=`71.9997`, median_dt_s=`0.003`, gaps=128537, dup_ts=0, impossible=0
- `data/run_72h/query_latency_c2_steady_churn_259200_sec.csv`: 872907 rows, 8 cols, priority=`primary`, run=`run_72h`, scenario=`aging`, duration_h=`71.9995`, median_dt_s=`0.005`, gaps=249997, dup_ts=0, impossible=0
- `data/run_72h/query_latency_c3_bursty_churn_259200_sec.csv`: 727702 rows, 8 cols, priority=`primary`, run=`run_72h`, scenario=`aging`, duration_h=`71.9997`, median_dt_s=`0.0034`, gaps=215905, dup_ts=0, impossible=0
- `data/run_metadata/c0_idle_collector_20260920-032849.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`c0_idle`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c0_idle_collector_20260920-082330.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`c0_idle`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c0_idle_collector_20261009-193943.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`c0_idle`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c1_stable_collector_20260920-040724.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`c1_stable`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c1_stable_collector_20260921-083205.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`c1_stable`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c1_stable_collector_20261006-193049.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`c1_stable`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c1_stable_workload_20260920-040723.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`c1_stable`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c1_stable_workload_20260921-083203.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`c1_stable`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c1_stable_workload_20261006-193048.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`c1_stable`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_collector_20260919-222710.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_collector_20260920-011104.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_collector_20260920-024246.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_collector_20260920-030339.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_collector_20260920-044610.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_collector_20260922-084051.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_collector_20260930-191251.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_workload_20260919-220949.json`: 1 rows, 11 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_workload_20260919-222710.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_workload_20260920-011103.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_workload_20260920-024246.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_workload_20260920-030338.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_workload_20260920-044609.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_workload_20260922-084049.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c2_steady_churn_workload_20260930-191250.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c3_bursty_churn_collector_20260920-052455.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c3_bursty_churn_collector_20260923-084953.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c3_bursty_churn_collector_20261003-192154.json`: 1 rows, 15 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c3_bursty_churn_workload_20260920-052455.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c3_bursty_churn_workload_20260923-084952.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/run_metadata/c3_bursty_churn_workload_20261003-192153.json`: 1 rows, 17 cols, priority=`supporting`, run=`run_metadata`, scenario=`aging`, duration_h=`None`, median_dt_s=`None`, gaps=0, dup_ts=0, impossible=0
- `data/smoke/metrics_c2_steady_churn_300_sec.csv`: 54 rows, 51 cols, priority=`supporting`, run=`smoke`, scenario=`aging`, duration_h=`0.0827`, median_dt_s=`5.5461`, gaps=0, dup_ts=0, impossible=0
- `data/smoke/query_latency_c2_steady_churn_300_sec.csv`: 1015 rows, 8 cols, priority=`supporting`, run=`smoke`, scenario=`aging`, duration_h=`0.0828`, median_dt_s=`0.0043`, gaps=230, dup_ts=0, impossible=0

## Audit Warnings & Anomalies

- `data/pilot_30min/query_latency_c1_stable_1800_sec.csv`: duplicate_ts=0, gaps=892, impossible_vals=0, truncated_72h=False
- `data/pilot_30min/query_latency_c2_steady_churn_1800_sec.csv`: duplicate_ts=0, gaps=1275, impossible_vals=0, truncated_72h=False
- `data/pilot_30min/query_latency_c3_bursty_churn_1800_sec.csv`: duplicate_ts=0, gaps=1432, impossible_vals=0, truncated_72h=False
- `data/run_24h/query_latency_c1_stable_86400_sec.csv`: duplicate_ts=0, gaps=42818, impossible_vals=0, truncated_72h=False
- `data/run_24h/query_latency_c2_steady_churn_86400_sec.csv`: duplicate_ts=0, gaps=78580, impossible_vals=0, truncated_72h=False
- `data/run_24h/query_latency_c3_bursty_churn_86400_sec.csv`: duplicate_ts=0, gaps=69850, impossible_vals=0, truncated_72h=False
- `data/run_72h/query_latency_c1_stable_259200_sec.csv`: duplicate_ts=0, gaps=128537, impossible_vals=0, truncated_72h=False
- `data/run_72h/query_latency_c2_steady_churn_259200_sec.csv`: duplicate_ts=0, gaps=249997, impossible_vals=0, truncated_72h=False
- `data/run_72h/query_latency_c3_bursty_churn_259200_sec.csv`: duplicate_ts=0, gaps=215905, impossible_vals=0, truncated_72h=False
- `data/smoke/query_latency_c2_steady_churn_300_sec.csv`: duplicate_ts=0, gaps=230, impossible_vals=0, truncated_72h=False

This audit is strictly descriptive and read-only. Raw experimental data were not modified.