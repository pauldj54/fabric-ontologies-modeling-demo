const assert = require('node:assert/strict');
const { test } = require('node:test');
const runQueue = require('../scripts/agent_ready_queue.cjs');

const bot = { login: 'copilot-swe-agent[bot]' };
const context = { repo: { owner: 'example', repo: 'demo' } };
const issue = (number, overrides = {}) => ({
  number,
  state: 'open',
  labels: [{ name: 'agent-ready' }],
  assignees: [],
  user: { login: 'maintainer' },
  ...overrides,
});

function harness(items, { current, assigned, listError, assignmentError } = {}) {
  const calls = [];
  const logs = [];
  const issues = {
    listForRepo() {},
    async get(params) {
      calls.push(['get', params]);
      return { data: current ?? items.find((item) => item.number === params.issue_number) };
    },
    async addAssignees(params) {
      calls.push(['assign', params]);
      if (assignmentError) throw assignmentError;
      return { data: assigned ?? { assignees: [bot] } };
    },
  };
  const github = {
    rest: { issues },
    async paginate(method, params) {
      assert.equal(method, issues.listForRepo);
      assert.deepEqual(params, {
        ...context.repo, state: 'open', sort: 'created', direction: 'asc', per_page: 100,
      });
      if (listError) throw listError;
      return items;
    },
  };
  return {
    calls,
    logs,
    run: () => runQueue({ github, context, core: { info: (message) => logs.push(message) } }),
  };
}

test('selects lowest issue number, excludes PRs/unready issues, and preserves human assignees', async () => {
  const human = { login: 'maintainer' };
  const h = harness([
    issue(14),
    issue(2, { pull_request: {} }),
    issue(3, { labels: [] }),
    issue(4, { state: 'closed' }),
    issue(11, { assignees: [human] }),
    issue(12),
  ]);
  await h.run();
  assert.deepEqual(h.calls[0], ['get', { ...context.repo, issue_number: 11 }]);
  const [operation, params] = h.calls[1];
  assert.equal(operation, 'assign');
  assert.equal(params.issue_number, 11);
  assert.deepEqual(params.assignees, [bot.login]);
  assert.equal(params.agent_assignment.target_repo, 'example/demo');
  assert.equal(params.agent_assignment.base_branch, 'main');
  assert.match(params.agent_assignment.custom_instructions, /only issue #11/);
  assert.match(params.agent_assignment.custom_instructions, /Closes #11/);
  assert.match(params.agent_assignment.custom_instructions, /Never merge or approve your own pull request/);
  assert.match(params.agent_assignment.custom_instructions, /Do not modify the backlog orchestration workflow or its labels/);
  assert.equal(h.calls.length, 2);
});

test('empty queue and queue containing only labeled PRs make no writes', async () => {
  for (const items of [[], [issue(1, { pull_request: {} })], [issue(1, { labels: [] })]]) {
    const h = harness(items);
    await h.run();
    assert.deepEqual(h.calls, []);
    assert.match(h.logs[0], /No open agent-ready issues/);
  }
});

test('supports case-insensitive labels in object and string API shapes', async () => {
  for (const label of [{ name: 'Agent-Ready' }, 'agent-ready']) {
    const h = harness([issue(1, { labels: [label] })]);
    await h.run();
    assert.equal(h.calls[1][1].issue_number, 1);
  }
});

test('assigned issue blocks another run before a PR exists, even after label removal', async () => {
  for (const login of ['copilot-swe-agent[bot]', 'copilot-swe-agent', 'Copilot']) {
    const h = harness([issue(1), issue(20, { labels: [], assignees: [{ login }] })]);
    await h.run();
    assert.deepEqual(h.calls, []);
    assert.match(h.logs[0], /#20 is still open/);
  }
});

test('open Copilot PR blocks work even when its issue is closed or unassigned', async () => {
  const h = harness([
    issue(1),
    issue(20, { pull_request: {}, draft: true, labels: [], user: { login: 'Copilot' } }),
  ]);
  await h.run();
  assert.deepEqual(h.calls, []);
  assert.match(h.logs[0], /paused/);
});

test('checks blockers beyond the first API page', async () => {
  const items = Array.from({ length: 100 }, (_, index) => issue(index + 1));
  items.push(issue(101, { labels: [], assignees: [bot] }));
  const h = harness(items);
  await h.run();
  assert.deepEqual(h.calls, []);
});

test('a later run does not assign another issue after a successful assignment', async () => {
  const items = [issue(1), issue(2)];
  await harness(items).run();
  items[0].assignees = [bot];
  const next = harness(items);
  await next.run();
  assert.deepEqual(next.calls, []);
});

test('advances after completed issue and merged PR leave the open list', async () => {
  const h = harness([issue(2), issue(3)]);
  await h.run();
  assert.equal(h.calls[1][1].issue_number, 2);
});

test('does not assign an issue closed, relabeled, or assigned during selection', async () => {
  for (const changes of [{ state: 'closed' }, { labels: [] }, { assignees: [bot] }]) {
    const h = harness([issue(1)], { current: issue(1, changes) });
    await h.run();
    assert.equal(h.calls.length, 1);
    assert.match(h.logs[0], /changed during selection/);
  }
});

test('API read failures propagate without assignment', async () => {
  const h = harness([issue(1)], { listError: new Error('Forbidden') });
  await assert.rejects(h.run(), /Forbidden/);
  assert.deepEqual(h.calls, []);
});

test('assignment errors propagate with no retry or next-issue fallback', async () => {
  const h = harness([issue(1), issue(2)], { assignmentError: new Error('API unavailable') });
  await assert.rejects(h.run(), /API unavailable/);
  assert.equal(h.calls.length, 2);
  assert.equal(h.logs.length, 0);
});

test('silent refusal to assign Copilot fails instead of reporting success', async () => {
  const h = harness([issue(1)], { assigned: { assignees: [{ login: 'maintainer' }] } });
  await assert.rejects(h.run(), /assignment for issue #1 was not confirmed/);
  assert.equal(h.logs.length, 0);
});
