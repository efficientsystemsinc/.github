#!/usr/bin/env python3
"""Deterministic PR-body policy gate.

This checks structure and obvious unsafe text. It does not verify that claims are
true, reproduce results, or inspect the source diff.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path


REQUIRED_SECTIONS = (
    "what changed",
    "why",
    "evidence",
    "validation",
    "risks and limitations",
    "non-goals",
    "ai assistance",
)

RESEARCH_PATH = re.compile(
    r"(^|/)(lab|labs|bench|benches|benchmark|benchmarks|eval|evals|evaluation|"
    r"experiment|experiments|paper|papers|research|results?)(/|$)",
    re.IGNORECASE,
)
RESEARCH_BODY = re.compile(
    r"\b(benchmark|evaluation|experiment|ablation|dataset|accuracy|precision|"
    r"recall|f1|pass@k|p[- ]?value|confidence interval|effect size|statistically|"
    r"research finding|empirical result)\b",
    re.IGNORECASE,
)
STATUS = re.compile(r"\b(OBSERVED|INFERRED|HYPOTHESIZED|PROPOSED|UNKNOWN)\b")
VALIDATION_RESULT = re.compile(r"\b(PASS|FAIL|NOT RUN\s*[\u2014:\-])\b", re.IGNORECASE)
COMMAND = re.compile(
    r"(`[^`\n]*(pytest|unittest|make|npm|pnpm|yarn|uv|python|go test|cargo|ruff|mypy|"
    r"docker|terraform|gh |curl)[^`\n]*`|```(?:bash|sh|shell)?\s*[\s\S]*?```)",
    re.IGNORECASE,
)
RESULT_BEARING_NO = re.compile(r"result-bearing\s*:\s*no\s*[\u2014:\-]\s*\S", re.IGNORECASE)
PROMOTIONAL = re.compile(
    r"\b(revolutionary|game[- ]changing|world[- ]class|bulletproof|flawless|"
    r"production[- ]ready|fully verified|comprehensive|robust)\b",
    re.IGNORECASE,
)
REPRO_FIELDS = (
    "question or hypothesis:",
    "dataset/task set, version, split, sample count, exclusions:",
    "source commit and exact commands:",
    "configuration, dependencies, environment, and hardware:",
    "model/provider/version and prompt/protocol version:",
    "seeds:",
    "raw artifacts/logs and checksums:",
    "metrics, judges, baseline, uncertainty/variance:",
    "negative/failed runs and deviations from plan:",
    "independent verification status and command:",
)

SECRET_PATTERNS = (
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("github-token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("openai-style-key", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
)


@dataclass(frozen=True)
class Finding:
    level: str
    code: str
    message: str


def parse_sections(body: str) -> dict[str, str]:
    matches = list(re.finditer(r"^##\s+(.+?)\s*$", body, re.MULTILINE))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        name = match.group(1).strip().casefold()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        sections[name] = body[match.end() : end].strip()
    return sections


def visible(text: str) -> str:
    return re.sub(r"<!--[\s\S]*?-->", "", text)


def meaningful(text: str) -> bool:
    text = visible(text)
    text = re.sub(r"[-*\s|:]", "", text)
    return len(text) >= 3


def evaluate(title: str, body: str, changed_files: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    sections = parse_sections(body)

    if not body.strip():
        return [Finding("error", "PR001", "PR body is empty.")]

    for section in REQUIRED_SECTIONS:
        if section not in sections:
            findings.append(Finding("error", "PR002", f"Missing `## {section.title()}` section."))
        elif not meaningful(sections[section]):
            findings.append(Finding("error", "PR003", f"`## {section.title()}` still contains only template text."))

    evidence = visible(sections.get("evidence", ""))
    if not STATUS.search(evidence):
        findings.append(
            Finding("error", "PR004", "Evidence must label at least one claim OBSERVED, INFERRED, HYPOTHESIZED, PROPOSED, or UNKNOWN.")
        )

    validation = visible(sections.get("validation", ""))
    if not VALIDATION_RESULT.search(validation):
        findings.append(Finding("error", "PR005", "Validation needs PASS, FAIL, or `NOT RUN — reason`."))
    if "not run" not in validation.casefold() and not COMMAND.search(validation):
        findings.append(Finding("error", "PR006", "Validation must include at least one exact command, or `NOT RUN — reason`."))

    for secret_name, pattern in SECRET_PATTERNS:
        if pattern.search(body):
            findings.append(Finding("error", "SEC001", f"PR body contains {secret_name}-shaped text; redact it and rotate if real."))

    visible_body = visible(body)
    path_trigger = any(RESEARCH_PATH.search(path) for path in changed_files)
    body_trigger = bool(RESEARCH_BODY.search(visible_body))
    explicit_non_result = bool(RESULT_BEARING_NO.search(visible(sections.get("reproducibility", ""))))
    result_bearing = (path_trigger or body_trigger) and not explicit_non_result

    if result_bearing:
        repro = sections.get("reproducibility")
        if repro is None:
            findings.append(Finding("error", "RES001", "Result-bearing work requires `## Reproducibility`."))
        else:
            repro_folded = visible(repro).casefold()
            for field in REPRO_FIELDS:
                if field.casefold() not in repro_folded:
                    findings.append(Finding("error", "RES002", f"Reproducibility is missing `{field}`"))
    elif (path_trigger or body_trigger) and explicit_non_result:
        findings.append(
            Finding("warning", "RES003", "Research/result keywords were detected, but the PR declares it is not result-bearing; reviewer should confirm the exemption.")
        )

    promo = sorted({match.group(0).casefold() for match in PROMOTIONAL.finditer(visible_body)})
    if promo:
        findings.append(
            Finding("warning", "STYLE001", "Potentially promotional or overbroad terms require scoped evidence: " + ", ".join(promo))
        )

    if len(title.strip()) < 8:
        findings.append(Finding("warning", "STYLE002", "PR title is too short to describe the behavior change."))
    if len(title) > 120:
        findings.append(Finding("warning", "STYLE003", "PR title exceeds 120 characters; use a plain, testable summary."))

    return findings


def render(findings: list[Finding], mode: str) -> str:
    errors = [item for item in findings if item.level == "error"]
    warnings = [item for item in findings if item.level == "warning"]
    verdict = "FAIL" if errors and mode == "enforce" else "PASS"
    lines = ["# PR evidence gate", "", f"Verdict: **{verdict}**", ""]
    if not findings:
        lines.append("No deterministic policy findings.")
    for heading, items in (("Blocking findings", errors), ("Advisories", warnings)):
        if items:
            lines.extend((f"## {heading}", ""))
            lines.extend(f"- `{item.code}` {item.message}" for item in items)
            lines.append("")
    lines.extend(
        (
            "This gate checks structure and obvious secret-shaped text only. It does not verify claims, run tests, inspect source changes, or reproduce results.",
            "",
        )
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--event", type=Path, required=True)
    parser.add_argument("--files", type=Path, required=True)
    parser.add_argument("--mode", choices=("enforce", "advisory"), default="enforce")
    args = parser.parse_args(argv)

    payload = json.loads(args.event.read_text(encoding="utf-8"))
    pull_request = payload.get("pull_request") or {}
    title = str(pull_request.get("title") or "")
    body = str(pull_request.get("body") or "")
    changed_files = [line.strip() for line in args.files.read_text(encoding="utf-8").splitlines() if line.strip()]

    findings = evaluate(title, body, changed_files)
    report = render(findings, args.mode)
    print(report)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write(report)

    has_error = any(item.level == "error" for item in findings)
    return 1 if has_error and args.mode == "enforce" else 0


if __name__ == "__main__":
    sys.exit(main())
