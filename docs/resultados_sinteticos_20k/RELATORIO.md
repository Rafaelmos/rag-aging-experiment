# Teste das configurações, uma por vez (dados sintéticos, 20 mil pontos)

> **Aviso:** estes resultados usam **dados sintéticos** (20 mil vetores de 960
> dimensões com estrutura de clusters, gerados por `datasets.make_synthetic`),
> **uma semente** e **4 CPUs**. O ambiente onde foram rodados não tinha acesso
> aos servidores do GIST. Servem para validar a bancada e indicar tendências,
> **não** como resultado do trabalho. A confirmação exige o GIST
> (`run_prova.sh`, com 3 sementes).

## Configuração

- Qdrant 1.19.1 (binário oficial), reiniciado com storage limpo para cada
  configuração; `hnswlib` 0.8.0.
- Protocolo de Xiao et al.: 5 % dos pontos deletados e reinseridos por
  iteração, só entre pontos ainda alcançáveis.
- M = 32, ef_construct = 200 (reduzido de 600 para caber no tempo), ef de
  busca = 800, recall@100 com 200 consultas.
- 150 iterações por configuração; `frozen` com 50, porque os pontos
  reinseridos saem do grafo (ver README §4.1).

## Resultado por configuração

Valores médios dos primeiros 20 % e dos últimos 20 % das iterações; τ = tau
de Kendall com a iteração (+1 = sobe sempre, −1 = desce sempre). Tabela
completa em `resumo_por_configuracao.csv`.

| Métrica | `hnswlib` (Xiao) | `frozen` (sem manutenção) | `default` | `no_healing` | `no_vacuum` |
|---|---|---|---|---|---|
| Inalcançáveis (início → fim) | 48 → **268** (τ +1,00) | 21 → **966** (τ +1,00); 1.315 na última | 22 → 3 (τ −0,70) | 8 → 9 (τ +0,13) | 19 → 2 (τ −0,78) |
| Já inalcançáveis alguma vez | 274 | 1.315 | 74 | 67 | 69 |
| recall@100 | 0,9990 → **0,9954** (τ −0,96) | 0,9997 → **0,9455** (τ −0,88) | 0,9997 → 0,9999 | 0,9998 → 0,9998 | 0,9997 → 0,9999 |
| recall@10 | 1,000 → 0,999 | 1,000 → **0,953** | 1,000 | 1,000 | 1,000 |
| Latência p95 (ms) | — | 6,5 → **10,0** (+55 %) | 7,5 → 6,7 | 6,6 → 6,6 | 6,9 → 7,0 |
| Latência p99 (ms) | — | 7,9 → **12,2** (+55 %) | 10,8 → 8,3 | 9,5 → 9,2 | 10,1 → 8,9 |
| RSS do Qdrant (MB) | — | 333 → **651** (+96 %) | 286 → 293 | 308 → 296 | 301 → 299 |
| jemalloc alocado (MB) | — | 28 → 31 | 27 → 26 | 27 → 26 | 28 → 27 |
| jemalloc retido (MB) | — | 279 → 355 | 331 → 459 (τ +0,62) | 340 → 455 (τ +0,66) | 362 → 493 (τ +0,65) |
| mmaps abertos | — | 260 → 277 | 271 → 279 | 284 → 288 | 276 → 283 |
| Disco (MB) | — | 290 → **445** (+54 %) | 257 → 272 | 280 → 262 | 268 → 268 |
| Vetores deletados nos segmentos | — | 5.500 → 45.500 | 0 | 0 | 0 |
| Tempo de update (ms/ponto) | 0,50 → 0,47 | 0,14 → 0,14 | 0,15 → 0,14 | 0,15 → 0,14 | 0,14 → 0,15 |
| Espera do otimizador (s) | — | 0 | 3,0 → 3,0 | 5,8 → 5,5 | 2,9 → 3,0 |

## Leitura

1. **O controle positivo funciona.** No `hnswlib`, os inalcançáveis crescem de
   forma monotônica (τ = +1,00) e o recall@100 cai, como no artigo. As três
   medidas (busca exaustiva, BFS no grafo e in-degree zero) acompanham juntas,
   e o grau médio de entrada no nível 0 cai de 21 para 14 nas primeiras 25
   iterações (`fig_hypothesis.png`). A bancada detecta o fenômeno.

2. **Sem manutenção, o Qdrant degrada, e mais rápido que o hnswlib.** No
   `frozen`, 6,6 % dos pontos ficam inalcançáveis em 50 iterações, o
   recall@100 cai 5 %, o recall@10 cai para 0,953, a latência de cauda sobe
   55 %, o RSS dobra e o disco cresce 54 %. Duas causas se somam: os
   deletados nunca saem do grafo, e o Qdrant **não percorre** deletados na
   busca (o hnswlib percorre), então cada deleção corta caminhos. Parte do
   aumento de latência e de memória vem também dos pontos reinseridos, que se
   acumulam num segmento sem índice (17,7 mil ao final).

3. **Com qualquer manutenção ligada, não há degradação.** Em `default`,
   `no_healing` e `no_vacuum`, os inalcançáveis ficam em poucas unidades e não
   acumulam: pontos ficam inalcançáveis temporariamente (67–74 ao longo da
   execução) e se recuperam na otimização seguinte. Recall, latência, RSS,
   memória alocada e disco ficam estáveis.

4. **`no_vacuum` não desliga a limpeza.** Os deletados também saíram dos
   segmentos nessa condição (0 ao final), porque a indexação e o merge
   reescrevem os segmentos. Na prática, nesta escala, ela se comportou como
   `default`.

5. **Healing × reconstrução do zero.** `default` e `no_healing` terminaram
   parecidos (3 e 9 inalcançáveis). Não apareceu sinal de que o healing
   introduza o problema do Xiao; o custo dele é menor (espera de 3 s contra
   5,5 s por iteração).

6. **Único sinal cumulativo nas condições com manutenção:** a memória
   **retida** pelo alocador (`jemalloc_retained_mb`) sobe cerca de 35 % em
   150 iterações nas três condições (τ ≈ +0,65), e os mmaps abertos sobem
   1–3 %. Como o RSS e a memória alocada não sobem, isso é espaço de
   endereçamento reservado que o alocador não devolve, não memória física em
   uso. É compatível com envelhecimento do alocador, mas inconclusivo aqui; é
   o ponto a observar nas execuções longas com o GIST.

## Conclusão (provisória)

Nesta bancada, **a manutenção de índice do Qdrant (reconstrução de
segmentos pelo otimizador) é o que impede o fenômeno de Xiao et al.** Quando
ela é desligada (`frozen`), o Qdrant degrada em alcançabilidade, recall,
latência, memória e disco. Quando qualquer forma dela está ligada, nada
disso acontece. Em termos de software aging: o otimizador funciona como um
**rejuvenescimento contínuo embutido**. Sem ele, o sistema envelhece; com
ele, os efeitos não se acumulam.

Para valer como resultado, falta repetir no GIST, com mais sementes e o
`ef_construct` do artigo (600): `./xiao_gist/run_prova.sh`.

## Arquivos

- `resumo_por_configuracao.csv`: início, fim, variação, Theil-Sen e τ por
  métrica e configuração (horizontes de 50 e 150 iterações);
- `fig_*.png`: figuras geradas por `python -m xiao_gist.analyze`;
- `<configuração>/iterations.csv`: dados brutos por iteração.
