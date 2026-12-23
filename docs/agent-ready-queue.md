# Agent-ready issue queue

The [Agent-ready queue](../.github/workflows/agent-ready-queue.yml) assigns the
oldest open issue labeled `agent-ready` to GitHub Copilot. Issue number determines
age (lowest first). Pull requests with that label are never selected. It uses
GitHub's documented
[Copilot issue-assignment API](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/cloud-agent/use-cloud-agent-via-the-api#using-the-issues-api).
That API is in public preview and can change.

## One-time setup

1. Enable Copilot cloud/coding agent access for this repository and the user
   whose token will assign issues. A supported Copilot plan and available usage
   allowance are required.
2. Create a fine-grained personal access token limited to this repository with
   **Metadata: read** and **Actions, Contents, Issues, Pull requests: read/write**,
   as required by GitHub's Copilot assignment documentation. Store it as the
   Actions repository secret `COPILOT_ASSIGNMENT_TOKEN`. Use a user with write
   access; obtain organization approval/SSO authorization if required.
   The workflow's read-only `GITHUB_TOKEN` and GitHub App installation tokens
   cannot assign Copilot. Never put the personal token in source code.
3. Use the existing `agent-ready` label on issues with clear acceptance criteria.
   No workflow creates, removes, or changes labels.
4. Configure repository **Watch > Custom > Pull requests** and your GitHub
   notification delivery preferences so new agent PRs reach you. Notifications
   use GitHub's normal subscription/review-request system, not an external
   notification service.
5. Protect `main` with a ruleset requiring human approval before merge. Agent
   instructions are not a substitute for branch protection. Restrict changes to
   Actions workflows and access to the assignment secret to trusted maintainers.
6. Push the feature branch and open a PR into `main`. Wait for the
   **Validate agent queue / validate** check to pass and review the changes
   before manually merging. This validation runs before merge without the PAT
   or live assignments; see below for what it covers.
   After merging, inspect **Actions > Agent-ready queue**. If the merge has not
   already started the queue, choose **Run workflow**, select `main`, and run it.
   Subsequent merges into `main` trigger it automatically. Merely labeling an
   issue does not start a run.

## Review cycle and serialization

- Every PR merged into `main` triggers a queue check. Closing an unmerged PR does
  not advance it. Manual dispatch is provided only for bootstrap and recovery;
  dispatches on branches other than `main` are skipped.
- Actions concurrency permits one queue run at a time without cancelling an
  active run. Any open Copilot-authored PR (including drafts) or open
  Copilot-assigned issue blocks new work, even without `agent-ready`. The issue
  assignment acts as the persistent busy marker before Copilot opens its PR;
  concurrency alone would only serialize the short workflow runs.
- The queue preserves existing assignees and passes the issue number, base
  branch, closing reference, and
  [repository instructions](../.github/copilot-instructions.md) to Copilot.
  Copilot implements the issue and opens its PR; this workflow does not implement
  issues itself.
- Review the PR. To send work back, leave a PR comment mentioning `@copilot`
  with concrete changes. The queue stays blocked throughout revisions.
  Approve and **manually merge** when satisfied; approval alone does not advance
  the queue. The `Closes #N` reference closes the issue on merge into `main`,
  allowing the next issue to start.
- There is no auto-approval or auto-merge. The workflow never checks out a PR
  head or executes issue text. `pull_request_target` lets a merged PR from a
  fork trigger a run with repository secrets, but only trusted `main` code runs.

## Failures and recovery

Check the Actions run log for the selected issue number, a busy/empty queue
message, or an API error. A missing/expired token, denied assignment, or API
failure fails the run rather than advancing to another issue. There are no
automatic assignment retries. After an ambiguous network failure, inspect the
issue, agent session, and PR before manually rerunning to avoid duplicate work.

If work fails, is cancelled, or a PR is closed without merge, the open assigned
issue deliberately keeps the queue paused. First stop any remaining agent
session and resolve/close its PR. Then either retry that issue with Copilot, or
remove Copilot's assignment and remove `agent-ready` (or close the issue) to
skip it. Manually run the queue on `main` to resume. Never clear a busy marker
while its agent is still running. If a merged PR lacks a working closing
reference, close the completed issue manually before rerunning.

The serial guarantee applies to this workflow; manual assignments, other
automations, or humans changing assignments while a run is in progress are
outside its lock. API visibility delays can temporarily pause the queue; rerun
after confirming the previous work is complete. An empty queue stays idle until
another merge or manual dispatch. The workflow does not poll, schedule runs,
or manage repository notification preferences or branch protection for you.

## Testing before merge

The [Validate agent queue](../.github/workflows/validate-agent-queue.yml) workflow
runs on pushes to the initial `feature/agent-ready-queue` branch and on PRs into
`main`. It validates the proposed workflow files with `actionlint`, runs the
queue tests with mocked GitHub API responses, and runs existing Python tests.
The branch-push trigger lets the initial workflow run before it exists on
`main`. Open the PR's **Checks** tab to see results before deciding to merge.
You can make this check required in the `main` ruleset after its first run.

Validation has read-only repository permissions and never reads the assignment
PAT, assigns an issue, or starts a Copilot session. It covers oldest-first
selection, busy guards, repeat runs, changed issues, and API error handling.
It does not prove that the real PAT has permission, Copilot can start, or your
notification settings deliver messages. An end-to-end live test needs an
isolated test repository with Copilot enabled and its own token/test issues;
running a live assignment against this backlog would start real work.

### Local checks

The queue uses the Node.js runtime bundled with `actions/github-script`; it
needs no package installation. Run its mocked API tests locally with Node.js
22 or later:

```powershell
node --test tests\test_agent_ready_queue.cjs
```

These tests never assign live issues or start billable agent sessions.
