import importlib.util
import sys
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).parents[1] / "scripts" / "pr_evidence_gate.py"
SPEC = importlib.util.spec_from_file_location("pr_evidence_gate", MODULE_PATH)
assert SPEC and SPEC.loader
gate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = gate
SPEC.loader.exec_module(gate)


COMPLETE_BODY = """## What changed
Plain change with a concrete example.

## Why
A real failure case.

## Evidence
| Claim | Status | Evidence |
|---|---|---|
| behavior changed | OBSERVED | commit:file |

## Validation
- Exact commands: `python -m unittest`
- Outcome: PASS

## Risks and limitations
Limited to one input path.

## Non-goals
No deployment.

## Reproducibility
Result-bearing: no — documentation-only change.

## AI assistance
Tool used for draft; human checked the diff.
"""


class GateTests(unittest.TestCase):
    def codes(self, body=COMPLETE_BODY, files=None):
        return {item.code for item in gate.evaluate("Describe behavior change", body, files or ["src/x.py"])}

    def test_complete_non_result_pr_passes(self):
        self.assertEqual(self.codes(), set())

    def test_missing_section_fails(self):
        self.assertIn("PR002", self.codes(COMPLETE_BODY.replace("## Non-goals", "## Scope")))

    def test_evidence_status_is_required(self):
        self.assertIn("PR004", self.codes(COMPLETE_BODY.replace("OBSERVED", "done")))

    def test_validation_requires_command_or_not_run(self):
        body = COMPLETE_BODY.replace("`python -m unittest`", "none").replace("PASS", "pending")
        self.assertTrue({"PR005", "PR006"}.issubset(self.codes(body)))

    def test_research_path_requires_reproducibility_fields(self):
        body = COMPLETE_BODY.replace(
            "Result-bearing: no — documentation-only change.",
            "Result-bearing: yes.",
        )
        self.assertIn("RES002", self.codes(body, ["bench/results.json"]))

    def test_explicit_non_result_exemption_is_advisory(self):
        self.assertIn("RES003", self.codes(COMPLETE_BODY, ["bench/README.md"]))

    def test_secret_shape_is_blocking(self):
        body = COMPLETE_BODY + "\nAKIAABCDEFGHIJKLMNOP\n"
        self.assertIn("SEC001", self.codes(body))

    def test_promotional_language_is_advisory(self):
        self.assertIn("STYLE001", self.codes(COMPLETE_BODY.replace("Plain change", "Robust change")))

    def test_template_comments_do_not_satisfy_evidence_or_validation(self):
        body = COMPLETE_BODY.replace("OBSERVED", "<!-- OBSERVED -->").replace(
            "`python -m unittest`", "<!-- `python -m unittest` -->"
        ).replace("PASS", "<!-- PASS -->")
        self.assertTrue({"PR004", "PR005", "PR006"}.issubset(self.codes(body)))


if __name__ == "__main__":
    unittest.main()
