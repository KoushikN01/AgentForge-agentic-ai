"""
Test Agent.

Runs real pytest in the sandbox workspace via Phase 2's
test_tools.run_tests() - plain deterministic execution, no LLM. A patch's
explanation is never treated as evidence it works; the real test results
are.

When the Coding Agent proposed a `relevant_test_path`, only that path is
run. sample_project ships with three independent intentional bugs; fixing
one incident should not require the other two bugs' tests to pass. The
demo script pre-fixes the other bugs for the same reason
(scripts/investigate_demo.py). Falling back to the full tests/ directory
keeps older callers / tests that omit relevant_test_path working.
"""

from pathlib import Path

from app.models.agent_outputs import TestOutcome
from app.models.incident_state import IncidentState
from app.tools import test_tools


def build_testing_node(workspace_root: Path):
    def run_tests_node(state: IncidentState) -> dict:
        test_path = "tests"
        if state.patch_proposal and state.patch_proposal.relevant_test_path:
            test_path = state.patch_proposal.relevant_test_path

        result = test_tools.run_tests(workspace_root, test_path=test_path)
        outcome = TestOutcome(
            passed=result.passed,
            failed=result.failed,
            all_passed=result.all_passed,
            summary=f"{result.passed} passed, {result.failed} failed",
        )
        return {
            "test_result": outcome,
            "messages": state.messages
            + [f"Testing ({test_path}): {outcome.summary}"],
        }

    return run_tests_node
