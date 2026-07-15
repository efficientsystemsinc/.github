#!/usr/bin/env python3
"""Validate and render sanitized engineering events for Slack.

This module is deliberately transport-free: it never reads a GitHub webhook,
calls Slack, or loads credentials.  A broker must first reduce a verified event
to this small contract.  Rejecting arbitrary fields makes it harder to forward
PR bodies, comments, logs, prompts, transcripts, or tool output by accident.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse


class ContractError(ValueError):
    """Raised when a normalized event is unsafe or ambiguous."""


CATEGORY_CHANNEL = {
    "pull_request": "eng-prs",
    "ci": "eng-ci",
    "project": "projects",
    "agent_activity": "agent-activity",
    "anti_slop": "research-review",
    "integration_health": "ops-integrations",
}

ALLOWED_SEVERITIES = {"info", "action", "warning"}
ALLOWED_KEYS = {
    "schema_version",
    "event_id",
    "category",
    "severity",
    "state",
    "repo",
    "title",
    "plain_result",
    "evidence_url",
    "actor",
    "pr_number",
    "next_action",
    "unknowns",
}
REQUIRED_KEYS = {
    "schema_version",
    "event_id",
    "category",
    "severity",
    "state",
    "repo",
    "title",
    "plain_result",
    "evidence_url",
}

FIELD_LIMITS = {
    "event_id": 128,
    "state": 48,
    "repo": 128,
    "title": 180,
    "plain_result": 500,
    "actor": 80,
    "next_action": 300,
}

SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
)

REPO = re.compile(r"^efficientsystemsinc/[A-Za-z0-9_.-]+$")
STATE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
EVENT_ID = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")


def _plain_string(name: str, value: object, *, required: bool = False) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise ContractError(f"{name} must be a string")
    value = value.strip()
    if required and not value:
        raise ContractError(f"{name} is required")
    if "\n" in value or "\r" in value:
        raise ContractError(f"{name} must be one plain line")
    if len(value) > FIELD_LIMITS[name]:
        raise ContractError(f"{name} exceeds {FIELD_LIMITS[name]} characters")
    if any(pattern.search(value) for pattern in SECRET_PATTERNS):
        raise ContractError(f"{name} contains secret-shaped text")
    return value


def _safe_evidence_url(value: object) -> str:
    if not isinstance(value, str):
        raise ContractError("evidence_url must be a string")
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.hostname != "github.com":
        raise ContractError("evidence_url must be an HTTPS github.com link")
    if not parsed.path.casefold().startswith("/efficientsystemsinc/"):
        raise ContractError("evidence_url must point inside efficientsystemsinc")
    if parsed.username or parsed.password or parsed.query:
        raise ContractError("evidence_url must not contain credentials or a query string")
    return value


def _slack_escape(value: object) -> str:
    """Escape Slack mrkdwn control characters, including mention syntax."""

    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def validate(record: object) -> dict[str, object]:
    if not isinstance(record, dict):
        raise ContractError("event must be a JSON object")
    extra = set(record) - ALLOWED_KEYS
    missing = REQUIRED_KEYS - set(record)
    if extra:
        raise ContractError("unsupported fields: " + ", ".join(sorted(extra)))
    if missing:
        raise ContractError("missing fields: " + ", ".join(sorted(missing)))
    if record["schema_version"] != 1:
        raise ContractError("schema_version must be 1")

    category = record["category"]
    if category not in CATEGORY_CHANNEL:
        raise ContractError("unsupported category")
    severity = record["severity"]
    if severity not in ALLOWED_SEVERITIES:
        raise ContractError("unsupported severity")

    event_id = _plain_string("event_id", record["event_id"], required=True)
    if not EVENT_ID.fullmatch(event_id):
        raise ContractError("event_id has an unsafe shape")
    state = _plain_string("state", record["state"], required=True)
    if not STATE.fullmatch(state):
        raise ContractError("state must be a lower-case machine name")
    repo = _plain_string("repo", record["repo"], required=True)
    if not REPO.fullmatch(repo):
        raise ContractError("repo must be efficientsystemsinc/NAME")

    normalized: dict[str, object] = {
        "schema_version": 1,
        "event_id": event_id,
        "category": category,
        "severity": severity,
        "state": state,
        "repo": repo,
        "title": _plain_string("title", record["title"], required=True),
        "plain_result": _plain_string(
            "plain_result", record["plain_result"], required=True
        ),
        "evidence_url": _safe_evidence_url(record["evidence_url"]),
        "actor": _plain_string("actor", record.get("actor")),
        "next_action": _plain_string("next_action", record.get("next_action")),
    }

    pr_number = record.get("pr_number")
    if pr_number is not None:
        if isinstance(pr_number, bool) or not isinstance(pr_number, int) or pr_number < 1:
            raise ContractError("pr_number must be a positive integer")
        normalized["pr_number"] = pr_number
    if category in {"pull_request", "agent_activity", "anti_slop"} and pr_number is None:
        raise ContractError(f"{category} requires pr_number")
    if severity in {"action", "warning"} and not normalized["next_action"]:
        raise ContractError("action and warning events require next_action")

    unknowns = record.get("unknowns", [])
    if not isinstance(unknowns, list) or len(unknowns) > 3:
        raise ContractError("unknowns must be a list of at most three items")
    safe_unknowns = []
    for item in unknowns:
        if not isinstance(item, str):
            raise ContractError("every unknown must be a string")
        item = item.strip()
        if not item or len(item) > 180 or "\n" in item or "\r" in item:
            raise ContractError("unknowns must be non-empty plain lines under 181 characters")
        if any(pattern.search(item) for pattern in SECRET_PATTERNS):
            raise ContractError("unknowns contain secret-shaped text")
        safe_unknowns.append(item)
    normalized["unknowns"] = safe_unknowns
    return normalized


def render(record: object) -> dict[str, object]:
    event = validate(record)
    repo = str(event["repo"])
    pr_number = event.get("pr_number")
    subject = repo + (f"#{pr_number}" if pr_number else "")
    state = str(event["state"]).replace("_", " ").upper()
    heading = f"[{state}] {subject} — {event['title']}"

    text_lines = [_slack_escape(heading), f"What happened: {_slack_escape(event['plain_result'])}"]
    if event["actor"]:
        text_lines.append(f"Actor: {_slack_escape(event['actor'])}")
    text_lines.append(f"Evidence: {event['evidence_url']}")
    if event["next_action"]:
        text_lines.append(f"Next action: {_slack_escape(event['next_action'])}")
    for unknown in event["unknowns"]:
        text_lines.append(f"Unknown: {_slack_escape(unknown)}")
    text_value = "\n".join(text_lines)
    if len(text_value) > 4000:
        raise ContractError("rendered fallback text exceeds Slack's recommended 4,000 characters")

    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": heading[:150]}},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*What happened*\n{_slack_escape(event['plain_result'])}",
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"<{event['evidence_url']}|Open immutable evidence>",
            },
        },
    ]
    details = []
    if event["actor"]:
        details.append(f"*Actor:* {_slack_escape(event['actor'])}")
    if event["next_action"]:
        details.append(f"*Next action:* {_slack_escape(event['next_action'])}")
    details.extend(f"*Unknown:* {_slack_escape(item)}" for item in event["unknowns"])
    if details:
        blocks.append(
            {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(details)}}
        )

    thread_key = f"{repo}#{pr_number}" if pr_number else ""
    return {
        "channel_key": CATEGORY_CHANNEL[str(event["category"])],
        "dedupe_key": str(event["event_id"]),
        "thread_key": thread_key,
        "text": text_value,
        "blocks": blocks,
        "mrkdwn": False,
        "link_names": 0,
        "unfurl_links": False,
        "unfurl_media": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("event", type=Path, help="normalized event JSON")
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.event.read_text(encoding="utf-8"))
        print(json.dumps(render(payload), indent=2, sort_keys=True))
    except (OSError, json.JSONDecodeError, ContractError) as error:
        print(f"contract error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
