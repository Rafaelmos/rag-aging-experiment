"""
Definição formal dos cenários experimentais C0..C3.

Cada cenário responde a uma pergunta distinta, e a progressão C0 → C1 → C2 → C3
permite atribuir uma eventual degradação a uma camada específica:

    C0 — idle          | queries: não  | updates: nenhum          |
         "Existe degradação mesmo sem workload externo?"
         Controle negativo: o serviço fica de pé com o índice carregado, mas
         ocioso. Se uma métrica cresce aqui, o crescimento não pode ser
         atribuído nem a consultas nem a atualizações.

    C1 — stable        | queries: sim  | updates: nenhum          |
         "Consultas repetidas, sem atualizações, provocam degradação?"
         Isola o efeito da operação contínua de consulta.

    C2 — steady_churn  | queries: sim  | updates: k por ciclo     |
         "Inserts/deletes contínuos provocam degradação cumulativa?"
         Cenário principal da hipótese de aging.

    C3 — bursty_churn  | queries: sim  | updates: rajadas, média k|
         "A forma temporal do churn influencia a degradação?"
         Mesmo volume total de C2, distribuído em rajadas.

INVARIANTE CRÍTICO — C2 e C3 precisam ser comparáveis:
Os dois devem diferir APENAS pela distribuição temporal do churn. Por isso a
média de CHURN_BURST_PATTERN é validada contra CHURN_DOCS_PER_CYCLE na
inicialização, e a execução é recusada se não bater. Sem essa checagem, uma
diferença de volume total vira confundidor e impede atribuir qualquer efeito
observado à forma temporal — foi exatamente o que aconteceu nas execuções de
6h do v5 (o modo `natural` churnou 29,4% mais itens que o `artificial`).

NOTA SOBRE C0 E A CARGA DO OBSERVADOR:
C0 não tem workload, mas o collector.py continua rodando e ele próprio emite
consultas (checagem de recall e de sentinelas). Portanto C0 é "ocioso quanto
ao workload", não "ocioso em absoluto". Isso é proposital: a carga de
observação é idêntica nos quatro cenários, então ela não diferencia C0..C3 —
mas deve ser declarada como tal ao reportar os resultados.
"""

C0_IDLE = "c0_idle"
C1_STABLE = "c1_stable"
C2_STEADY = "c2_steady_churn"
C3_BURSTY = "c3_bursty_churn"

ALL_SCENARIOS = [C0_IDLE, C1_STABLE, C2_STEADY, C3_BURSTY]

# Aliases dos modos do v5, aceitos com aviso para não quebrar scripts antigos.
# `natural` NÃO mapeia silenciosamente para C3: a política de churn mudou
# (volume total agora é controlado), então os dados não são comparáveis 1:1
# com as execuções antigas — o aviso emitido em resolve_scenario() diz isso.
LEGACY_ALIASES = {
    "control": C1_STABLE,
    "artificial": C2_STEADY,
    "natural": C3_BURSTY,
}

SCENARIO_INFO = {
    C0_IDLE: {
        "label": "C0 — Idle",
        "queries": False,
        "churn": "none",
        "question": "Existe degradação mesmo sem workload externo?",
    },
    C1_STABLE: {
        "label": "C1 — Stable",
        "queries": True,
        "churn": "none",
        "question": "Consultas repetidas, sem atualizações, provocam degradação?",
    },
    C2_STEADY: {
        "label": "C2 — Steady Churn",
        "queries": True,
        "churn": "steady",
        "question": "Inserts/deletes contínuos provocam degradação cumulativa?",
    },
    C3_BURSTY: {
        "label": "C3 — Bursty Churn",
        "queries": True,
        "churn": "bursty",
        "question": "A forma temporal do churn influencia a degradação?",
    },
}


class ScenarioConfigError(Exception):
    """Configuração de cenário inconsistente — a execução deve parar."""


def resolve_scenario(name: str) -> str:
    """Aceita o nome canônico (c0_idle...) ou um alias do v5, com aviso."""
    if name in SCENARIO_INFO:
        return name
    if name in LEGACY_ALIASES:
        canonical = LEGACY_ALIASES[name]
        print(f"[scenarios] AVISO: '{name}' é nomenclatura do v5; usando '{canonical}'.")
        if name == "natural":
            print("[scenarios] AVISO: o antigo 'natural' NÃO é equivalente a C3. No v5 ele "
                  "executava mais churn TOTAL que o 'artificial' (confundidor); em C3 o "
                  "volume total é igualado ao de C2. Não compare 1:1 com dados do v5.")
        return canonical
    raise ScenarioConfigError(
        f"cenário desconhecido: '{name}'. Use um de {ALL_SCENARIOS} "
        f"(ou um alias do v5: {list(LEGACY_ALIASES)})."
    )


def validate_burst_pattern(pattern, docs_per_cycle) -> float:
    """Garante que a média do padrão de rajada bate com o k de C2.

    É essa igualdade que torna C2 e C3 comparáveis: mesmo volume total de
    churn, distribuição temporal diferente. Sem ela, qualquer diferença
    observada entre os dois cenários fica confundida com volume.
    """
    if not pattern:
        raise ScenarioConfigError("CHURN_BURST_PATTERN está vazio.")
    if any((not isinstance(x, int)) or x < 0 for x in pattern):
        raise ScenarioConfigError("CHURN_BURST_PATTERN deve conter inteiros >= 0.")
    mean = sum(pattern) / len(pattern)
    if abs(mean - docs_per_cycle) > 1e-9:
        raise ScenarioConfigError(
            f"média de CHURN_BURST_PATTERN = {mean:.4f}, mas CHURN_DOCS_PER_CYCLE = "
            f"{docs_per_cycle}. C2 e C3 precisam do MESMO volume total de churn para "
            f"serem comparáveis — ajuste o padrão (soma deve ser "
            f"{docs_per_cycle * len(pattern):g} em {len(pattern)} ciclos) ou o k."
        )
    return mean


class ChurnPolicy:
    """Quantos documentos trocar em cada ciclo, conforme o cenário."""

    def __init__(self, scenario: str, docs_per_cycle: int, burst_pattern):
        self.scenario = scenario
        self.docs_per_cycle = docs_per_cycle
        self.burst_pattern = list(burst_pattern)
        self.mean = None
        if scenario == C3_BURSTY:
            self.mean = validate_burst_pattern(self.burst_pattern, docs_per_cycle)

    @property
    def does_churn(self) -> bool:
        return self.scenario in (C2_STEADY, C3_BURSTY)

    @property
    def does_queries(self) -> bool:
        return SCENARIO_INFO[self.scenario]["queries"]

    def docs_for_cycle(self, cycle_idx: int) -> int:
        if not self.does_churn:
            return 0
        if self.scenario == C2_STEADY:
            return self.docs_per_cycle
        return self.burst_pattern[cycle_idx % len(self.burst_pattern)]

    def describe(self) -> str:
        info = SCENARIO_INFO[self.scenario]
        if self.scenario == C2_STEADY:
            churn = f"steady, {self.docs_per_cycle} doc(s)/ciclo"
        elif self.scenario == C3_BURSTY:
            churn = (f"bursty, padrão {self.burst_pattern} "
                     f"(média {self.mean:g} doc(s)/ciclo, igual a C2)")
        else:
            churn = "nenhum"
        queries = "sim" if info["queries"] else "não"
        return f"{info['label']} | consultas: {queries} | churn: {churn}"
