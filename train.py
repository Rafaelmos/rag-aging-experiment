"""
Agent-editable entry point for the Qdrant software-aging AutoResearch.

IMPORTANT:
- The research agent may modify ONLY the ANALYSIS_PLAN below.
- Do NOT modify prepare.py.
- Do NOT modify raw experimental data.
- Do NOT collect new experimental data.
- Do NOT optimize toward evidence for aging.
- The purpose of each attempt is to answer a different scientific question
  or improve the robustness of an existing conclusion.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from prepare import evaluate


# ============================================================
# AGENT-EDITABLE SECTION
# ============================================================
#
# The AutoResearch agent should change this plan between attempts.
#
# The plan determines WHICH analysis should be emphasized.
# It does not change the evaluator itself.
#
# Valid profiles currently implemented by prepare.py:
#
#   "full"
#       Complete discovery + descriptive + temporal analysis.
#
#   "primary_only"
#       Focus only on data/run_72h/.
#
#   "temporal_only"
#       Focus on temporal trend analysis.
#
# The broader research campaign should progressively expand
# prepare.py in later iterations with additional fixed analyses
# such as:
#
#   - control_vs_aging
#   - difference_in_differences
#   - phase_analysis
#   - workload_adjusted
#   - robustness
#   - replication
#   - cross_metric
#   - shorter_runs
#   - falsification
#   - synthesis
#
# The agent must never use an analysis profile merely because
# it produces a result favorable to the aging hypothesis.
#

ANALYSIS_PLAN = {
    "profile": "full",

    "research_question": (
        "Does the existing experimental evidence support or contradict "
        "the software-aging hypothesis?"
    ),

    "primary_scope": "data/run_72h/",

    "secondary_scope": "data/",

    "direction": "neutral",

    "requirements": [
        "look_for_evidence_for_aging",
        "look_for_evidence_against_aging",
        "separate_temporal_trends_from_causal_claims",
        "avoid_unmeasured_mechanism_claims",
        "treat_rag_quality_separately_from_system_aging",
        "preserve_raw_data",
        "do_not_collect_new_data",
    ],
}


# ============================================================
# DO NOT MODIFY BELOW THIS LINE
# ============================================================


ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "autoresearch_results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a fixed analysis over existing aging data."
    )

    parser.add_argument(
        "--smoke",
        action="store_true",
        help=(
            "Run the evaluator and verify that the analysis pipeline "
            "can execute. Does not collect new experimental data."
        ),
    )

    parser.add_argument(
        "--show-plan",
        action="store_true",
        help="Print the current analysis plan and exit.",
    )

    return parser.parse_args()


def validate_plan() -> None:
    required_keys = {
        "profile",
        "research_question",
        "primary_scope",
        "secondary_scope",
        "direction",
        "requirements",
    }

    missing = required_keys - set(ANALYSIS_PLAN)

    if missing:
        raise ValueError(
            f"ANALYSIS_PLAN is missing required fields: "
            f"{sorted(missing)}"
        )

    valid_directions = {
        "neutral",
    }

    if ANALYSIS_PLAN["direction"] not in valid_directions:
        raise ValueError(
            "The analysis direction must remain 'neutral'. "
            "The research agent must not optimize toward a "
            "positive or negative aging conclusion."
        )

    if not isinstance(ANALYSIS_PLAN["requirements"], list):
        raise ValueError(
            "ANALYSIS_PLAN['requirements'] must be a list."
        )


def write_attempt_record(result: dict) -> Path:
    record = {
        "analysis_plan": ANALYSIS_PLAN,
        "result": result,
    }

    attempt_id = len(
        list(RESULTS_DIR.glob("attempt_*.json"))
    ) + 1

    path = RESULTS_DIR / f"attempt_{attempt_id:04d}.json"

    path.write_text(
        json.dumps(
            record,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    return path


def print_result(result: dict) -> None:
    print()
    print("=" * 60)
    print("AUTORESEARCH ANALYSIS RESULT")
    print("=" * 60)

    print(f"valid: {str(result['valid']).lower()}")
    print(
        f"analysis_profile: "
        f"{result['analysis_profile']}"
    )
    print(
        f"primary_72h_datasets: "
        f"{result['primary_72h_datasets']}"
    )
    print(
        f"supporting_datasets: "
        f"{result['supporting_datasets']}"
    )
    print(
        f"temporal_analyses: "
        f"{result['temporal_analyses']}"
    )
    print(
        f"evidence_items: "
        f"{result['evidence_items']}"
    )
    print(
        f"analysis_coverage: "
        f"{result['analysis_coverage']:.4f}"
    )

    print()
    print("Scientific safeguards:")
    print("  aging_confirmed: false")
    print("  aging_score: None")
    print(
        "  raw_data_modified: "
        f"{str(result['raw_data_modified']).lower()}"
    )
    print(
        "  new_experiment_executed: "
        f"{str(result['new_experiment_executed']).lower()}"
    )

    print()
    print(
        f"analysis_dir: "
        f"{result['analysis_dir']}"
    )


def main() -> None:
    args = parse_args()

    validate_plan()

    if args.show_plan:
        print(
            json.dumps(
                ANALYSIS_PLAN,
                indent=2,
                ensure_ascii=False,
            )
        )
        return

    result = evaluate(
        analysis_profile=ANALYSIS_PLAN["profile"],
        output=RESULTS_DIR,
    )

    attempt_path = write_attempt_record(result)

    print_result(result)

    print()
    print(f"attempt_record: {attempt_path}")

    if args.smoke:
        print()
        print("Smoke test completed successfully.")


if __name__ == "__main__":
    main()