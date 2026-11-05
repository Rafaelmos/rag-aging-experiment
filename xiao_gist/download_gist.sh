#!/usr/bin/env bash
# Baixa o GIST1M do corpus TEXMEX (o mesmo usado por Xiao et al. e pelo
# script shell/downloadDatasets.sh do repositório MN-RU).
#
#   gist_base.fvecs         1.000.000 x 960   (~3,8 GB)
#   gist_query.fvecs            1.000 x 960
#   gist_groundtruth.ivecs      1.000 x 100   (vizinhos exatos, L2)
#   gist_learn.fvecs          500.000 x 960   (não usado)
#
# Uso: ./xiao_gist/download_gist.sh [pasta_destino]   (padrão: data/datasets/gist)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-$ROOT/data/datasets/gist}"
mkdir -p "$DEST"
cd "$DEST"
URL="${GIST_URL:-ftp://ftp.irisa.fr/local/texmex/corpus/gist.tar.gz}"
if [[ ! -f gist_base.fvecs ]]; then
  echo "baixando $URL (~2,6 GB compactado)..."
  # curl em vez de wget: o wget2 do Fedora não suporta FTP
  # ("Failed to parse URI ftp://..."). -C - retoma download interrompido.
  curl -fL -C - --retry 5 -o gist.tar.gz "$URL" || {
    echo "ERRO no download. Baixe gist.tar.gz por outro meio (navegador, outra rede)"
    echo "e coloque em $DEST, depois rode este script de novo."
    exit 1
  }
  tar -xzf gist.tar.gz --strip-components=1
fi
PYTHONPATH="$ROOT" python - <<'PY'
from xiao_gist import datasets as d
b = d.read_fvecs("gist_base.fvecs"); q = d.read_fvecs("gist_query.fvecs"); g = d.read_ivecs("gist_groundtruth.ivecs")
print(f"base {b.shape}  consultas {q.shape}  groundtruth {g.shape}")
assert b.shape == (1_000_000, 960) and q.shape == (1000, 960) and g.shape[0] == 1000
print("ok")
PY
