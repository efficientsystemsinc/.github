# Perseus engineering notifications for Slack

Status: **PROPOSED — not installed or deployed**

This is a narrow notification system, not a second task tracker and not an
agent transcript feed. GitHub remains the source of truth. Slack explains what
happened, links to the evidence, names the next action, and states what remains
unknown.

No app, OAuth grant, token, webhook, message, merge, or paid feature is created
by this proposal.

## Decision

Use two private, organization-owned apps behind one small broker:

1. a **read-only GitHub App** emits signed webhooks;
2. a **Slack bot with only `chat:write`** posts sanitized messages to channels
   it has explicitly joined.

Do not put a Slack token or webhook URL in a repository or GitHub Actions
secret. Store Slack and GitHub credentials only in the broker's secret manager.
The broker should run outside pull-request code and receive GitHub App webhooks
directly.

The official GitHub-for-Slack app is convenient, but it currently requests
GitHub write access to Actions, issues, deployments, and pull requests so that
people can act from Slack. That is broader than a notification-only system.
Use it only as an explicitly accepted temporary alternative, not alongside the
custom notifier, because dual subscriptions create duplicate and inconsistent
messages.

## System boundary

```text
GitHub App webhook
  -> verify HMAC-SHA256 over the untouched body
  -> reject duplicate X-GitHub-Delivery
  -> allowlisted event/action router
  -> reduce to the normalized event contract
  -> reject secrets, unknown fields, external links, and Slack markup
  -> queue, coalesce, and rate-limit
  -> Slack chat.postMessage
```

The receiver returns `202` after signature, size, event, and duplicate checks;
all message work happens asynchronously. GitHub requires a 2xx response within
10 seconds and does not automatically redeliver failed deliveries.

## Integration matrix

| Producer | GitHub event or source | Send when | Destination | GitHub App permission | Slack scope | Evidence link |
|---|---|---|---|---|---|---|
| PR lifecycle | `pull_request` | ready for review, converted to draft, reopened, merged, or closed unmerged | `#eng-prs` | Pull requests: read | `chat:write` | PR or exact commit |
| Human review | `pull_request_review`, `pull_request_review_thread` | approved, changes requested, dismissed, or thread unresolved/resolved | PR thread in `#eng-prs` | Pull requests: read | `chat:write` | review or thread |
| CI summary | `workflow_run` | completed failure/cancelled; recovery after a prior failure | `#eng-ci`; recovery also replies to the PR thread | Actions: read | `chat:write` | workflow run |
| Evidence gate | `check_run` where the check name equals the allowlist | deterministic gate completed or changed result | `#research-review`; compact reply in PR thread | Checks: read | `chat:write` | check run |
| Empirical/adversarial review | sanitized check artifact, never a raw model comment | completed with `advisory`, `blocked`, or `needs-human-review` | `#research-review` | Actions: read, Checks: read | `chat:write` | check plus immutable artifact |
| GitHub Projects | `projects_v2_item`, `projects_v2_status_update` | blocked, owner changed, due date crossed, status-update published; ordinary moves are digested | `#projects` | Organization Projects: read | `chat:write` | project item or status update |
| Claude/Claude Code | PR `AI assistance` section plus sanitized `agent-activity-summary` artifact | PR ready/update; one summary per head SHA, not per tool call | `#agent-activity`; reply in PR thread | Actions: read, Pull requests: read | `chat:write` | PR, head SHA, and artifact |
| Integration health | broker-generated operational event | invalid signature spike, queue age, repeated Slack rejection, or dead letter | private `#ops-integrations` | none beyond event source | `chat:write` | dashboard/runbook, never a secret |

### Events intentionally omitted

- `push`: a PR-ready or workflow-complete message already covers useful pushes.
- `workflow_job`: too noisy; `workflow_run` gives one aggregate result.
- general `check_run`: only named policy/review checks are accepted, avoiding
  duplicate CI messages.
- issue comments, PR bodies, code, diffs, raw logs, annotations, prompts,
  transcripts, tool inputs, and tool outputs: never copied to Slack.
- Claude `PostToolUse`: it includes tool inputs and responses and is therefore
  unsuitable for a notification payload.

GitHub Projects webhooks are currently public preview. Treat their schema as
unstable: validate every event, send unknown actions to a dead-letter queue,
and do not silently guess a field change.

## Channel and event mapping

| Channel | Purpose | Root messages | Thread replies | Never send |
|---|---|---|---|---|
| `#eng-prs` | work waiting for human review | one root when a PR first becomes ready | review state, evidence state, merge/close | every synchronize event or comment |
| `#eng-ci` | failures that require action | first failure for a head SHA | repeated failure coalesced; recovery | successful runs with no previous failure |
| `#research-review` | empirical and anti-slop evidence | result-bearing PR enters review; blocking/advisory outcome | re-review and independent reproduction | marketing summaries or model chain-of-thought |
| `#projects` | ownership, blocked work, deadlines | blocked/stale/ownerless or status update | material follow-up | every Project field edit |
| `#agent-activity` | accountable AI-assisted work | one PR-linked activity summary per head SHA | later check/review result | prompts, transcripts, token counts, keystrokes, or live surveillance |
| `#ops-integrations` | private notifier health | sustained failure or security anomaly | recovery and incident link | credentials, signed bodies, tokens, or complete webhook payloads |
| `#integration-sandbox` | installation test only | synthetic test event | test recovery | production repository events |

Channel IDs, not names, are broker configuration. Store the mapping in an
encrypted configuration store. The Slack bot is invited only to these channels;
do not grant `chat:write.public`.

## Feynman-clear message contract

Every message answers the following in order:

1. **State and subject:** `[FAILED] efficientsystemsinc/perseus#253 — Evidence gate`.
2. **What happened:** one concrete, plain sentence.
3. **Evidence:** one immutable GitHub link.
4. **Next action:** one owner-neutral action for warnings or blockers.
5. **Unknown:** up to three real limitations, not filler.

Example:

```text
[EVIDENCE FAILED] efficientsystemsinc/perseus#253 — Benchmark result review
What happened: The PR claims a benchmark improvement but does not identify the dataset version or raw result artifact.
Evidence: https://github.com/efficientsystemsinc/perseus/actions/runs/...
Next action: The author should add the dataset version and an immutable artifact, then rerun the evidence gate.
Unknown: The claimed improvement has not been independently reproduced.
```

The renderer in `scripts/slack_notification_contract.py` accepts only a small
allowlist of fields. It rejects raw payload fields, obvious secret shapes,
non-Perseus evidence links, query strings, overlong fields, arbitrary channel
selection, and Slack markup that could create mentions or disguised links. The
rendered transport also disables link-name parsing and link/media unfurls.

## Claude and Claude Code activity

The purpose is accountability for delivered work, not employee surveillance.

Use a deterministic `SessionEnd` command hook only to build a **local** record
inside `.git/perseus-agent-activity/`. The hook may record:

- a one-way session reference;
- repository, branch, and exact head SHA;
- clean/dirty state and count of changed files;
- the session end reason and timestamp.

It must not read `transcript_path`, prompt text, tool inputs/responses, file
contents, environment variables, shell history, tokens, or credentials. Claude
Code documents that `PostToolUse` contains the tool input and tool response, so
that event is excluded.

At PR time, the author or PR workflow promotes only these checked facts:

- tool disclosed in `## AI assistance`;
- exact head SHA;
- validation command and result already present in the PR evidence record;
- deterministic and advisory review conclusions;
- immutable evidence link;
- explicit unknowns.

The promoted JSON is an Actions artifact named
`agent-activity-summary-<head-sha>`. The broker reads only that named artifact,
validates it against the normalized contract, and discards it on any unknown
field. No live session messages are allowed.

## Anti-slop review outcomes

Keep deterministic and model-based findings separate:

- `evidence_passed` means required fields were present. It does **not** mean the
  claim is true.
- `evidence_failed` lists only deterministic finding codes and a check link.
- `advisory` means a model or read-only reviewer found a concern. Name it as an
  inference, not proof.
- `independently_reproduced` is allowed only when a non-author ran the stated
  command against the stated commit and linked the resulting artifact.
- same-model agreement is never called independent verification.

Slack contains the concise outcome. The complete finding stays in GitHub.

## Permissions checklist

### GitHub App

- [ ] Owned by `efficientsystemsinc`, private, and installable only on that owner.
- [ ] User authorization/callback disabled; the service acts only as the app
      installation, never as a person.
- [ ] Repository permissions: **Actions read**, **Checks read**, **Pull requests
      read**, and automatic **Metadata read**.
- [ ] Organization permission: **Projects read**.
- [ ] Every other repository, organization, account, and user permission is
      **No access**. In particular: no Contents, Issues, Administration,
      Members, Secrets, Workflows, Deployments, or write permission.
- [ ] Webhook events only: `pull_request`, `pull_request_review`,
      `pull_request_review_thread`, `check_run`, `workflow_run`,
      `projects_v2_item`, and `projects_v2_status_update`.
- [ ] `projects_v2` is optional and only needed for project-open/close events.
- [ ] Install on explicitly selected pilot repositories; expand only after a
      one-week delivery audit.
- [ ] Webhook secret and app private key live in AWS Secrets Manager, encrypted
      with a notifier-specific KMS key.
- [ ] Verify `X-Hub-Signature-256` over the unchanged bytes using constant-time
      comparison before JSON parsing.
- [ ] Use `X-GitHub-Delivery` for idempotency; redelivery carries the same ID.
- [ ] Never log request bodies, authorization headers, Slack responses with
      tokens, PR bodies, or artifacts.

### Slack app

- [ ] Bot scope: **`chat:write` only**.
- [ ] No user scopes; no `chat:write.public`; no channel-history/read scope.
- [ ] No slash commands, incoming webhooks, event subscriptions, Socket Mode,
      link unfurling, interactivity, files, canvases, or admin scopes.
- [ ] Invite the bot only to the seven named channels.
- [ ] Store its token in AWS Secrets Manager, never GitHub, `.env`, logs, email,
      tickets, or Slack.
- [ ] Enable token rotation only after the refresh worker has passed a 24-hour
      sandbox test. Slack says rotation cannot be disabled once enabled and
      rotated access tokens expire after 12 hours.
- [ ] Revoke and reinstall immediately if the bot token is exposed.

### Broker and data

- [ ] HTTPS only; WAF body limit; accept only GitHub's documented content type.
- [ ] Return 2xx within 10 seconds and queue work asynchronously.
- [ ] Encrypt queue, dead-letter queue, idempotency table, and configuration.
- [ ] Raw verified webhook body exists only in the encrypted queue and expires
      within 24 hours; normalized event metadata expires within 30 days.
- [ ] Disable request/response body tracing in API Gateway and application logs.
- [ ] Allowlist event type, action, repository ID, check name, workflow name,
      project ID, evidence host, and output fields.
- [ ] Dead-letter unknown schema/action rather than guessing.
- [ ] Health alarms report counts and delivery IDs only.

## Rate limiting, deduplication, and noise budget

- Idempotency key: `X-GitHub-Delivery`, retained seven days. GitHub redeliveries
  use the same identifier.
- Per-channel Slack bucket: one message/second, burst two.
- Workspace bucket: 60 messages/minute, deliberately below Slack's broader
  workspace allowance.
- Honor Slack `Retry-After`; use full-jitter exponential backoff for at most six
  attempts, then dead-letter.
- Coalesce check events for the same PR/head SHA for 60 seconds.
- Send the first failure and the recovery; suppress repeated identical failure.
- Project item moves are coalesced for five minutes and ordinarily delivered as
  a twice-daily digest. Blocked, ownerless, and overdue transitions are immediate.
- Maximum one agent-activity message per PR head SHA.
- Maximum message fallback text: 4,000 characters; normal target: under 900.

Slack documents that `chat.postMessage` generally permits about one message per
second per channel. This policy intentionally stays at that bound and handles
the `Retry-After` response instead of relying on burst behavior.

## Exact action-time authorization steps

Stop if any screen requests more permission than this document lists.

### 0. Preconditions

1. Merge and protect the policy only after human review; do not install from a
   mutable draft branch.
2. Deploy the broker receiver, queue, worker, idempotency table, secret store,
   and `#integration-sandbox` route with message sending disabled.
3. Verify HMAC failure, duplicate delivery, unknown action, secret-shaped field,
   external evidence link, Slack markup, queue retry, and dead-letter tests.
4. Create the seven Slack channels, decide which are private, and copy each
   channel ID from Slack. Do not put channel IDs or tokens in source code.

### 1. Create and authorize the Slack app

1. As a Slack workspace owner, open **Slack API → Your Apps → Create New App →
   From an app manifest**.
2. Select the Perseus workspace and paste `slack-app-manifest.yaml`.
3. On the preview, verify exactly one bot scope: `chat:write`. Confirm that
   user scopes, Events API, interactivity, incoming webhooks, Socket Mode, and
   `chat:write.public` are absent. Create the app.
4. Open **OAuth & Permissions → Install to Workspace**. If workspace app
   approval is enabled, submit the request to a workspace owner.
5. On Slack's OAuth consent screen, verify the app can only send messages as its
   bot. Click **Allow**. This is the only Slack OAuth grant.
6. Transfer the resulting bot token directly into the notifier's AWS Secrets
   Manager secret. Do not copy it into GitHub, a terminal transcript, Slack,
   email, or a document. Restrict the task role to `secretsmanager:GetSecretValue`
   for this single secret and KMS decrypt for its single key.
7. In each permitted channel, run `/invite @Perseus Engineering Notifier`.
   Because the app lacks `chat:write.public`, membership is its channel boundary.
8. From the broker, call Slack `auth.test`, then send one synthetic message to
   `#integration-sandbox`. Do not enable production routing yet.
9. Leave token rotation disabled during the sandbox unless the refresh worker
   is already deployed. After a 24-hour refresh test, enable rotation once,
   store both access and refresh tokens atomically, refresh before 12 hours, and
   retain at most Slack's two active token limit.

This one-workspace internal app needs no user token and no OAuth redirect
handler. If the app is ever distributed to another workspace, implement OAuth
V2 with state validation, a controlled HTTPS redirect URI, per-workspace token
storage, deletion, and rotation before adding the second workspace.

### 2. Create and authorize the GitHub App

1. As an `efficientsystemsinc` owner, open GitHub **Settings → Developer
   settings → GitHub Apps → New GitHub App**, with the organization selected as
   owner.
2. Set the name to `Perseus Engineering Notifier`, the homepage to this policy,
   and the webhook URL to the deployed broker HTTPS endpoint.
3. Generate a random webhook secret in the production secret manager. Enter the
   same value into GitHub's **Webhook secret** field without logging it. Leave
   SSL verification enabled and Webhooks active.
4. Disable user authorization. Leave callback and setup URLs empty. Choose
   **Only on this account**; this is a private installation, not a Marketplace app.
5. Set repository permissions to Actions **Read**, Checks **Read**, Pull
   requests **Read**, Metadata **Read**. Set organization Projects to **Read**.
   Verify every other permission is **No access**.
6. Subscribe only to the seven events in the GitHub checklist above. Add
   `projects_v2` only if project lifecycle notifications are approved.
7. Create the app. Generate one private key and import the PEM directly into
   AWS Secrets Manager. Delete the downloaded local copy after verifying the
   stored checksum. Record the App ID and installation ID as non-secret config.
8. Open **Install App → efficientsystemsinc → Only select repositories**. Pilot
   with `.github`, `perseus`, `perseus-bench`, and `perseus-bio`; do not choose
   all repositories until the event and data audit passes.
9. Deliver GitHub's `ping`, confirm valid signature and `202`, then redeliver the
   same delivery and confirm it is deduplicated. Test a synthetic PR/check in a
   fixture repository before production routing.

No GitHub user OAuth grant or personal access token is required. The broker
creates short-lived installation tokens from the App ID and private key only
when an API lookup is necessary.

### 3. Enable routing gradually

1. Enable `#eng-prs` for the fixture repository for 24 hours.
2. Add `#eng-ci` failures and recovery; check duplicate suppression.
3. Add deterministic evidence-gate outcomes. Keep model review results marked
   advisory.
4. Add agent-activity summaries and manually inspect every field for one week.
5. Add Project digests last because Projects webhook schemas are public preview.
6. Expand repository access only after the audit shows no raw or secret-bearing
   data, no unexpected action, and acceptable message volume.
7. Record app owners, incident contact, credential rotation dates, and uninstall
   procedure in the private operations runbook.

### 4. Optional official GitHub-for-Slack alternative

If speed is chosen over the narrower permission model:

1. A Slack owner installs the official GitHub app and reviews its Slack scopes.
2. A GitHub organization owner installs it on **selected repositories**, not all.
3. Every member who needs mentions runs `/github signin` and reviews the account
   link.
4. In `#eng-prs`, subscribe only to pulls and reviews; in `#eng-ci`, subscribe to
   the named workflow with event and branch filters. Keep comments and all-branch
   commits off.
5. Do not install the custom notifier at the same time.

The authorization review must explicitly accept that the official app documents
GitHub write access to Actions, issues, deployments, and pull requests. It is not
the least-privilege recommendation in this design.

## Failure and revocation

1. Disable production routing and preserve only delivery IDs and counts.
2. Revoke the exposed Slack token or uninstall the app; rotate the GitHub webhook
   secret or add a new private key.
3. Deploy the replacement credential before deleting the old GitHub key so there
   is an overlap window.
4. Redeliver missed GitHub App webhooks explicitly after recovery; GitHub does
   not automatically redeliver failures.
5. Delete workspace token records, queued bodies, and backups when the Slack app
   is uninstalled.

## Primary references

- [GitHub App permission selection](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app)
- [GitHub webhook validation](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)
- [GitHub webhook best practices](https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks)
- [GitHub failed deliveries](https://docs.github.com/en/webhooks/using-webhooks/handling-failed-webhook-deliveries)
- [GitHub webhook events and required permissions](https://docs.github.com/en/webhooks/webhook-events-and-payloads)
- [Slack OAuth installation](https://docs.slack.dev/authentication/installing-with-oauth/)
- [Slack `chat.postMessage` scope and rate limit](https://docs.slack.dev/reference/methods/chat.postmessage)
- [Slack token rotation](https://docs.slack.dev/authentication/using-token-rotation/)
- [Slack security practices](https://docs.slack.dev/concepts/security/)
- [Official GitHub-for-Slack permissions and subscriptions](https://github.com/integrations/slack)
- [Claude Code hooks reference](https://code.claude.com/docs/en/hooks)
