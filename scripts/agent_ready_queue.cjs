const { readFileSync } = require('node:fs');
const { join } = require('node:path');

const isCopilot = (user) =>
  /^(copilot|copilot-swe-agent)(\[bot\])?$/i.test(user?.login ?? '');

const isReady = (issue) =>
  issue.state === 'open' &&
  !issue.pull_request &&
  issue.labels.some((label) =>
    (typeof label === 'string' ? label : label.name).toLowerCase() === 'agent-ready');

module.exports = async function runQueue({ github, context, core }) {
  const { owner, repo } = context.repo;
  // Include every open issue/PR, not only ready ones: removing a label must not unlock the queue.
  const items = await github.paginate(github.rest.issues.listForRepo, {
    owner,
    repo,
    state: 'open',
    sort: 'created',
    direction: 'asc',
    per_page: 100,
  });

  const active = items.find((item) =>
    item.assignees.some(isCopilot) || (item.pull_request && isCopilot(item.user)));
  if (active) {
    core.info(`Queue paused: Copilot issue or pull request #${active.number} is still open.`);
    return;
  }

  const issue = items.filter(isReady).sort((a, b) => a.number - b.number)[0];
  if (!issue) {
    core.info('No open agent-ready issues.');
    return;
  }

  const { data: current } = await github.rest.issues.get({
    owner,
    repo,
    issue_number: issue.number,
  });
  if (!isReady(current) || current.assignees.some(isCopilot)) {
    core.info(`Issue #${issue.number} changed during selection; no assignment made. Run the queue again.`);
    return;
  }

  const instructions = readFileSync(
    join(__dirname, '..', '.github', 'copilot-instructions.md'), 'utf8');
  const { data: assigned } = await github.rest.issues.addAssignees({
    owner,
    repo,
    issue_number: issue.number,
    assignees: ['copilot-swe-agent[bot]'],
    agent_assignment: {
      target_repo: `${owner}/${repo}`,
      base_branch: 'main',
      custom_instructions: [
        `Implement only issue #${issue.number} and open a pull request against main.`,
        `Include "Closes #${issue.number}" in the pull request description.`,
        instructions,
      ].join('\n\n'),
    },
  });

  if (!assigned.assignees.some(isCopilot)) {
    throw new Error(`Copilot assignment for issue #${issue.number} was not confirmed. Check agent access and token permissions before retrying.`);
  }
  core.info(`Assigned issue #${issue.number} to Copilot. Waiting for human review and merge.`);
};
