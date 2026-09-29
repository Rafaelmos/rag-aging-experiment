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
        "label": "C0 - Idle",
        "queries": False,
        "churn": "none",
        "question": "Does degradation occur even without an external workload?",
    },
    C1_STABLE: {
        "label": "C1 - Stable",
        "queries": True,
        "churn": "none",
        "question": "Do repeated queries without updates cause degradation?",
    },
    C2_STEADY: {
        "label": "C2 - Steady Churn",
        "queries": True,
        "churn": "steady",
        "question": "Do continuous inserts/deletes cause cumulative degradation?",
    },
    C3_BURSTY: {
        "label": "C3 - Bursty Churn",
        "queries": True,
        "churn": "bursty",
        "question": "Does the temporal shape of churn influence degradation?",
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
        print(f"[scenarios] WARNING: '{name}' is v5 naming; using '{canonical}'.")
        if name == "natural":
            print("[scenarios] WARNING: the old 'natural' is NOT equivalent to C3. In v5 it "
                  "performed more TOTAL churn than 'artificial' (a confounder); in C3 total "
                  "volume is matched to C2. Do not compare 1:1 with v5 data.")
        return canonical
    raise ScenarioConfigError(
        f"unknown scenario: '{name}'. Use one of {ALL_SCENARIOS} "
        f"(or a v5 alias: {list(LEGACY_ALIASES)})."
    )


def validate_burst_pattern(pattern, docs_per_cycle) -> float:
    """Garante que a média do padrão de rajada bate com o k de C2.

    É essa igualdade que torna C2 e C3 comparáveis: mesmo volume total de
    churn, distribuição temporal diferente. Sem ela, qualquer diferença
    observada entre os dois cenários fica confundida com volume.
    """
    if not pattern:
        raise ScenarioConfigError("CHURN_BURST_PATTERN is empty.")
    if any((not isinstance(x, int)) or x < 0 for x in pattern):
        raise ScenarioConfigError("CHURN_BURST_PATTERN must contain integers >= 0.")
    mean = sum(pattern) / len(pattern)
    if abs(mean - docs_per_cycle) > 1e-9:
        raise ScenarioConfigError(
            f"mean of CHURN_BURST_PATTERN = {mean:.4f}, but CHURN_DOCS_PER_CYCLE = "
            f"{docs_per_cycle}. C2 and C3 require the SAME total churn volume to be "
            f"comparable - adjust the pattern (sum must be "
            f"{docs_per_cycle * len(pattern):g} over {len(pattern)} cycles) or adjust k."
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
            churn = f"steady, {self.docs_per_cycle} doc(s)/cycle"
        elif self.scenario == C3_BURSTY:
            churn = (f"bursty, pattern {self.burst_pattern} "
                     f"(mean {self.mean:g} doc(s)/cycle, matched to C2)")
        else:
            churn = "none"
        queries = "yes" if info["queries"] else "no"
        return f"{info['label']} | queries: {queries} | churn: {churn}"
