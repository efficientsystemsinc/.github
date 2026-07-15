# Efficient Systems engineering standards

This repository is the public, organization-wide home for contribution policy,
review prompts, and reusable GitHub Actions. It contains no product source,
credentials, customer data, unpublished results, or private operational notes.

The policy is intentionally split into three layers:

1. deterministic checks for PR structure and obvious secret-shaped text;
2. read-only review agents for code, empirical claims, and technical writing;
3. human approval and repository-specific CI as the final authority.

An AI review is advisory evidence, not proof. A green deterministic policy check
only shows that required fields are present; it does not establish that the
claims in those fields are true.

## Reusable PR evidence gate

After this workflow is merged, call it from each repository using a full commit
SHA, not a branch or mutable tag:

```yaml
name: PR evidence gate

on:
  pull_request:
    types: [opened, edited, synchronize, reopened, ready_for_review]

permissions:
  contents: read
  pull-requests: read

jobs:
  evidence:
    permissions:
      contents: read
      pull-requests: read
    uses: efficientsystemsinc/.github/.github/workflows/pr-evidence-gate.yml@FULL_COMMIT_SHA
    with:
      mode: enforce
```

`mode: advisory` reports the same findings without failing. Use it temporarily
for a measured rollout, never as a silent permanent bypass.

## Slack engineering notifications

The proposed read-only GitHub-to-Slack notification boundary, event/channel
matrix, minimal permissions, sanitized message contract, and exact installation
runbook are in [`docs/integrations/slack`](docs/integrations/slack/README.md).
They are staged policy and test code only: no app, OAuth grant, token, webhook,
message, or deployment is created by this repository.

## What this does not do

- It does not run repository tests, linters, benchmarks, or secret scanners.
- It does not verify external citations or reproduce experiments.
- It does not enable Claude, Copilot, or Codex billing or GitHub Apps.
- It does not replace branch protection, CODEOWNERS, or human review.
Organization-wide contribution policy, review agents, and reusable workflows.
