# Comparação: Xiao et al. (2024, arXiv:2407.07871) × experimento rag-aging (Qdrant, v6)

Artigo: W. Xiao, Y. Zhan, R. Xi, M. Hou, J. Liao. *Enhancing HNSW Index for
Real-Time Updates: Addressing Unreachable Points and Performance Degradation*.
arXiv:2407.07871v2, jul/2024.

## 1. Resposta curta

**Não é o mesmo ambiente.** O objeto de estudo também é outro: o artigo mexe
dentro da biblioteca `hnswlib` (C++), e este experimento observa um banco
vetorial de produção (Qdrant) só pela API. A **pergunta** é próxima: dá para ver
o mesmo fenômeno, ou suas consequências, num sistema RAG real? A **lógica de
carga** também é parecida: ciclos repetidos de delete e reinserção, medindo
alcançabilidade e recall ao longo do tempo. Instrumento, escala, unidade de
tempo, métricas e desenho experimental diferem bastante.

## 2. Ambiente

| Aspecto | Xiao et al. | Este experimento |
|---|---|---|
| Sistema | `hnswlib` (biblioteca C++), código modificado pelos autores | Qdrant 1.19.1, servidor completo (Rust, implementação HNSW própria), sem modificação |
| Acesso | caixa-branca: leem o grafo e contam arestas | caixa-preta: API REST/gRPC + `/telemetry` + cgroup do container |
| Mecanismo de update | `markDelete` + `replaced_update` (o novo ponto ocupa o slot de um deletado e o grafo é reparado no lugar) | delete marcado no segmento + **otimizador** (vacuum/merge reconstrói segmentos quando os deletados passam de 20 %) |
| Hardware | Intel Xeon E5-2678 v3 @ 2,5 GHz, 110 GB RAM | 16 CPUs lógicas (8 físicas), 16 GB RAM |
| SO / execução | Ubuntu 22.04, binário nativo, 40 threads | Fedora (kernel 7.2), Qdrant em container Podman rootless; workload e coletor em Python 3.14 |
| Embeddings | vetores de benchmark prontos (SIFT, GIST, ImageNet) | all-MiniLM-L6-v2 sobre PDFs reais, chunks de 350 palavras |

## 3. Dados e escala

| Aspecto | Xiao et al. | Este experimento |
|---|---|---|
| Datasets | SIFT1M (128 d), GIST1M (960 d), ImageNet 2,34 M (150 d), SIFT2M (128 d) | 1 corpus: 246 artigos, ≈5.600 chunks ativos, 384 d |
| Tamanho do índice | 1–2,3 milhões de pontos | ≈5,6 mil pontos (≈200–400× menor) |
| Parâmetros HNSW | M=16/32/64; ef_construction=200/600/800 | defaults do Qdrant (M e ef_construct não fixados no `config.py`); ef de busca 32 (escada 16/32/128); `indexing_threshold=1` |
| Domínio | benchmarks ANN genéricos | RAG de domínio (software aging / rejuvenation / concept drift) |

## 4. Carga (churn)

| Aspecto | Xiao et al. | Este experimento |
|---|---|---|
| Unidade de tempo | **iterações** (lotes), sem relógio | **tempo de parede** (72 h, 24 h, 30 min), ciclos de 2 s |
| Padrões | demonstração: 3.000 iterações × 5 % deletado e reinserido (SIFT); `full_coverage`: 100 iterações × 1 % (cobre o dataset inteiro); `random`: 200 iterações × 10.000 rótulos; `new_data`: 10 iterações × 100 mil (substitui por dados **novos**) | C2: 1 artigo/ciclo (constante); C3: rajada `[0,0,3,0,0,1,0,4,0,2]` com a mesma média; artigos completos trocados entre índice e reservatório |
| O que entra | o **mesmo vetor** reinserido (exceto `new_data`) | artigos reais do reservatório; o que sai pode voltar |
| Volume relativo | ≈1× a 150× o dataset | ≈1.275× o corpus ativo em 72 h (7,1 M itens sobre ≈5,6 mil pontos), muito mais rotação relativa num índice muito menor |
| Consultas | separadas das atualizações (fase de busca após os updates) | consultas contínuas simultâneas ao churn (5 por ciclo) |
| Controle | **não há** condição sem update. A comparação é entre algoritmos (HNSW-RU × MN-RU) | C0 (ocioso) e C1 (só consultas) como controles; C2 × C3 isolam a forma do churn |

## 5. Métricas

| Fenômeno | Xiao et al. | Este experimento | Relação |
|---|---|---|---|
| Inalcançabilidade | **contagem estrutural** de pontos com in-degree zero em todas as camadas | `sentinel_retrieval_failure_rate`: um artigo nunca tocado deixa de se auto-encontrar no top-1 | proxy comportamental, **não** a mesma métrica. A ideia de "auto-busca" é parecida com o teste de recall deles com K=1 e o dataset inteiro como consulta |
| Qualidade | recall@k contra força bruta, varrendo ef | recall@10 contra busca exata, escada de ef (16/32/128), a cada 60 s | semelhante |
| Desempenho | tempo de update e tempo de consulta (ms) | latência por operação (query/insert/delete; p50/p95/p99), throughput | semelhante, com granularidade maior aqui |
| Resíduo de deleção | implícito (pontos marcados) | `deleted_vectors_total`, `indexed_vector_excess`, segmentos, disco | exclusivo deste experimento |
| Recursos | **não medidos** | RSS, memória do cgroup (anon/file/kernel/slab), CPU, I/O, disco | exclusivo deste experimento |
| Estatística | curvas por iteração, sem testes, sem IC, sem réplicas | HAC, bootstrap em blocos, DiD contra controle, pontos de mudança, replicação 24 h × 72 h | — |

## 6. Resultados lado a lado

| Pergunta | Xiao et al. | Este experimento (72 h) |
|---|---|---|
| A inalcançabilidade cresce com o churn? | **sim, monotonamente**: 3–4 % do dataset após 3.000 iterações (SIFT); 3–4 % (GIST) e 2–3 % (ImageNet) após 200 iterações | **não observado**: falha de sentinela ≤0,05 % e sem tendência; DiD contra controle com IC incluindo zero |
| O recall cai? | **sim**: ≈−3 % (0,999→0,970) em 3.000 iterações, e aumentar ef não compensa | **não**: recall@10 = 0,997 estável (C1: 0,998) na escada de ef |
| O update fica mais lento? | HNSW-RU 5–10× mais lento que a consulta; o tempo de update **cresce** com as iterações em alguns datasets | latência de escrita sobe em **degraus** (C2 em 3,5 h; C3 em 14 h, reproduzidos em 24 h) e depois fica **plana** |
| Resíduo de deleção acumula? | sim, por construção (`replaced_update` reutiliza slots) | não: `deleted_vectors` limitado em ≈1.050–1.150, porque o otimizador acompanha |
| Algo acumula? | — (não medem recursos) | memória de kernel reclamável do container, linear sob churn (ver `final_assessment.md`) |

## 7. Semelhanças

1. Motivação comum: índices HNSW sob inserções e deleções contínuas, com RAG
   citado explicitamente como caso de uso.
2. Mesma família de algoritmo (HNSW) e o mesmo tipo de carga: ciclos repetidos
   de delete e reinserção.
3. Recall contra a verdade exata como métrica de qualidade, avaliado em vários
   valores de ef.
4. Teste de auto-alcançabilidade: eles usam o dataset inteiro como consulta com
   K=1, e aqui se faz isso com as sentinelas.
5. Atenção ao custo das operações de update separado do custo da consulta.

## 8. Diferenças que mais importam para a interpretação

1. **Mecanismo de update diferente.** O fenômeno de Xiao et al. vem
   especificamente do `replaced_update` do `hnswlib`: o reparo local das
   arestas pode deixar um vizinho com in-degree zero. O Qdrant não usa esse
   caminho. Ele marca a deleção e o otimizador **reconstrói segmentos**. Uma
   hipótese plausível para a ausência do fenômeno aqui é que essas
   reconstruções periódicas "rejuvenescem" o grafo. Isso **não foi medido**:
   não se observam arestas nem a contagem de in-degree.
2. **Escala 200–400× menor.** Com ≈5,6 mil pontos e segmentos pequenos, a
   reconstrução é barata e frequente. Em milhões de pontos o comportamento pode
   ser outro.
3. **Métrica de alcançabilidade diferente.** A contagem estrutural deles tem
   resolução fina (milhares de pontos). A sentinela daqui é um proxy
   comportamental com amostra de 30 por checagem. Um fenômeno de 3 % seria
   visível, mas efeitos bem menores podem passar despercebidos.
4. **Eixo temporal.** Eles medem por iteração. Aqui se mede por tempo de
   parede, o que permite falar de *aging* (dependência do tempo de operação)
   e exige separar tempo de carga acumulada.
5. **Controle e estatística.** Eles não têm condição controle nem incerteza
   reportada. Este experimento tem, mas com n=1 run por condição.
6. **Nível de sistema.** Este experimento mede recursos de processo e container,
   e foi aí que apareceu o único sinal cumulativo. O artigo não olha para isso.

## 9. Como usar a comparação no texto

- Formulação recomendada: "O fenômeno de pontos inalcançáveis descrito por Xiao
  et al. no `hnswlib` (via `replaced_update`) **não se manifestou de forma
  observável** no Qdrant 1.19.1 sob 72 h de churn, nesta escala e com o proxy
  comportamental disponível."
- Não afirmar que o Qdrant "não tem" o problema: a métrica estrutural não está
  acessível e a escala é muito menor.
- Experimento que fecharia a lacuna: repetir o protocolo `full_coverage`/`random`
  deles (mesmo SIFT1M/GIST1M) contra o Qdrant, com sentinelas numerosas
  (ex.: dataset inteiro como consulta com K=1, como eles fazem) e variando
  `deleted_threshold` do otimizador. Colocar o otimizador quase desligado é o
  análogo mais próximo do `replaced_update` sem reconstrução.
