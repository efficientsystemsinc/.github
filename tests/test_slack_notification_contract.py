import importlib.util
import sys
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).parents[1] / "scripts" / "slack_notification_contract.py"
SPEC = importlib.util.spec_from_file_location("slack_notification_contract", MODULE_PATH)
assert SPEC and SPEC.loader
contract = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = contract
SPEC.loader.exec_module(contract)


BASE_EVENT = {
    "schema_version": 1,
    "event_id": "delivery-01234567",
    "category": "pull_request",
    "severity": "action",
    "state": "ready_for_review",
    "repo": "efficientsystemsinc/perseus",
    "pr_number": 252,
    "title": "Require evidence before review",
    "plain_result": "The pull request is ready, and its deterministic evidence gate passed.",
    "evidence_url": "https://github.com/efficientsystemsinc/perseus/pull/252/checks",
    "actor": "samrathchadha",
    "next_action": "A non-author reviewer should inspect the diff and evidence.",
    "unknowns": ["The benchmark has not been independently reproduced."],
}


class ContractTests(unittest.TestCase):
    def event(self, **changes):
        value = dict(BASE_EVENT)
        value.update(changes)
        return value

    def test_renders_feynman_clear_pr_message(self):
        rendered = contract.render(self.event())
        self.assertEqual(rendered["channel_key"], "eng-prs")
        self.assertEqual(rendered["thread_key"], "efficientsystemsinc/perseus#252")
        self.assertIn("What happened:", rendered["text"])
        self.assertIn("Evidence:", rendered["text"])
        self.assertIn("Next action:", rendered["text"])
        self.assertFalse(rendered["mrkdwn"])
        self.assertFalse(rendered["unfurl_links"])

    def test_rejects_raw_body_and_transcript_fields(self):
        with self.assertRaisesRegex(contract.ContractError, "unsupported fields"):
            contract.render(self.event(raw_body="do not forward me", transcript="private"))

    def test_rejects_secret_shaped_text(self):
        with self.assertRaisesRegex(contract.ContractError, "secret-shaped"):
            contract.render(self.event(plain_result="Token xoxb-" + "a" * 30))

    def test_rejects_external_or_query_string_evidence(self):
        with self.assertRaises(contract.ContractError):
            contract.render(self.event(evidence_url="https://example.com/proof"))
        with self.assertRaises(contract.ContractError):
            contract.render(
                self.event(
                    evidence_url="https://github.com/efficientsystemsinc/perseus/actions?token=no"
                )
            )

    def test_action_requires_a_next_action(self):
        with self.assertRaisesRegex(contract.ContractError, "require next_action"):
            contract.render(self.event(next_action=""))

    def test_agent_and_review_events_require_a_pr(self):
        for category in ("agent_activity", "anti_slop"):
            with self.subTest(category=category):
                event = self.event(category=category)
                event.pop("pr_number")
                with self.assertRaisesRegex(contract.ContractError, "requires pr_number"):
                    contract.render(event)

    def test_anti_slop_routes_to_research_review(self):
        rendered = contract.render(
            self.event(category="anti_slop", state="evidence_passed", severity="info")
        )
        self.assertEqual(rendered["channel_key"], "research-review")

    def test_unknowns_are_bounded(self):
        with self.assertRaisesRegex(contract.ContractError, "at most three"):
            contract.render(self.event(unknowns=["one", "two", "three", "four"]))

    def test_slack_markup_is_escaped(self):
        rendered = contract.render(
            self.event(plain_result="No alert for <!channel> or <https://evil.example>.")
        )
        blocks = str(rendered["blocks"])
        self.assertNotIn("<!channel>", blocks)
        self.assertNotIn("<https://evil.example>", blocks)


if __name__ == "__main__":
    unittest.main()
