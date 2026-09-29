"""
Verifica se a instalação está completa e coerente, antes de gastar horas.

    python check_install.py

Sai com código 1 se algo estiver errado, para poder ser encadeado com &&.
"""
import sys

EXPECTED = {
    "SEARCH_HNSW_EF": 32,
    "RECALL_EF_LADDER": [16, 32, 128],
    "RECALL_QUERY_COUNT": 50,
    "RECALL_CHECK_EVERY_N_POLLS": 12,
    "SENTINEL_CHECK_EVERY_N_POLLS": 12,
    "STORAGE_CHECK_EVERY_N_POLLS": 3,
}
EXPECTED_CSV_COLUMNS = 56
EXPECTED_QUERIES = 60

problems = []
ok = []


def check(label, got, want):
    if got == want:
        ok.append(f"  [ok] {label:26s} {got}")
    else:
        problems.append(f"  [XX] {label:26s} {got}   (esperado: {want})")


print("=" * 62)
print(" VERIFICAÇÃO DA INSTALAÇÃO")
print("=" * 62)

for mod in ["config", "scenarios", "queryset", "embeddings", "resilience",
            "run_metadata", "qdrant_telemetry", "container_stats", "collector",
            "workload", "ingest", "validate"]:
    try:
        __import__(mod)
        ok.append(f"  [ok] módulo {mod}")
    except Exception as e:
        problems.append(f"  [XX] módulo {mod} NÃO importa: {e}")

if not any("config" in p for p in problems):
    import config
    for k, v in EXPECTED.items():
        check(k, getattr(config, k, None), v)

try:
    import queryset
    check("consultas no arquivo", len(queryset.load_query_texts()), EXPECTED_QUERIES)
except Exception as e:
    problems.append(f"  [XX] conjunto de consultas: {e}")

try:
    import collector
    check("colunas do CSV", len(collector.FIELDNAMES), EXPECTED_CSV_COLUMNS)
    for c in ["recall_ef_16", "recall_ef_128", "opt_fail_ratio", "opt_new_vacuum",
              "shard_vector_excess", "container_mem_file_mb", "container_io_write_mb",
              "segment_vectors_mb"]:
        if c in collector.FIELDNAMES:
            ok.append(f"  [ok] coluna {c}")
        else:
            problems.append(f"  [XX] coluna AUSENTE: {c}")
    for c in ["segment_ram_mb", "segment_disk_mb"]:
        if c in collector.FIELDNAMES:
            problems.append(f"  [XX] coluna obsoleta ainda presente: {c} "
                            f"(qdrant_telemetry.py desatualizado)")
except Exception as e:
    problems.append(f"  [XX] collector: {e}")

import os
for f in ["run_experiment.sh", "telemetry_probe.py", "container_stats.py",
          "data/queries.json"]:
    if os.path.exists(f):
        ok.append(f"  [ok] arquivo {f}")
    else:
        problems.append(f"  [XX] arquivo AUSENTE: {f}")

if os.environ.get("QDRANT_CONTAINER"):
    ok.append(f"  [ok] QDRANT_CONTAINER = {os.environ['QDRANT_CONTAINER']}")
else:
    problems.append("  [XX] QDRANT_CONTAINER não definida — o container não será "
                    "reiniciado entre cenários e as métricas de processo\n"
                    "       (qdrant_rss_mb, container_*, total_optimized_points, opt_*)\n"
                    "       vão carregar estado de um cenário para o outro.\n"
                    "       Corrija:  echo 'export QDRANT_CONTAINER=qdrant-aging' >> env-aging.sh")

print("\n".join(ok))
if problems:
    print()
    print("-" * 62)
    print(" PROBLEMAS")
    print("-" * 62)
    print("\n".join(problems))
    print()
    sys.exit(1)

print()
print("Instalação completa e coerente.")
sys.exit(0)
