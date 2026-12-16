# DevFlow

**English** · [简体中文](README.zh-CN.md) · [Project home](README.md) · [MulanPSL-2.0](LICENSE)

DevFlow is a self-hosted workspace for developers and small teams. Use it on your own to plan the day and look back on the week. With a team, keep assignments, handoffs, test results and review decisions on the same task. You can also authorize AI agents to carry out specific work.

[Try the English demo](README.md#try-devflow) · [90-second simulation](docs/parallel/devflow-demo.webm) · [Documentation in Chinese](docs/README.md)

## Product tour

### Start with your own day

Pin up to three priorities in **My tasks → Today** without changing the team’s priorities. Record who you are waiting for, defer an item or set a reminder while the page is open. Private notes stay out of team reports. When an idea needs input from others, preview it as a draft before sharing it.

Use **My tasks → Notifications** to separate reviews from changes requested on your own work. Preview a recurring reminder before enabling it. Planning, rule-based task capture and standard reports work without a model.

Ask the assistant to organize meeting notes or use **Batch drafts** in the task center to review multiple items. Open **Execution** to check the current device and review the branch, commit and tests before switching devices. **Needs attention only** includes blocked, paused and returned tasks, pending handoffs and execution issues. Manage plugins, devices and external integrations under **Plugins & devices** in the subscriptions workspace.

![Overview with priorities, upcoming deadlines and project risks](docs/assets/tour/overview-en.png)

### Follow a customer issue through delivery

Suppose the columns in an exported spreadsheet appear in the wrong order.

1. **Define the result.** Support attaches a sample to the ticket. A product manager extracts action items from meeting notes, checks the proposed owners and saves drafts. The linked bug specifies that both single and batch exports must preserve the column order shown on screen.
2. **Plan the work.** Assign a developer and a reviewer. Expand the project in **Timeline** to check whether the schedule leaves time for regression testing.
   ![Expanded project schedules and individual task bars](docs/assets/tour/timeline-en.png)

3. **Find the bottleneck.** The **Virtual office** shows unclaimed, queued and active work alongside pending reviews. If testing is waiting for a batch sample, the lead can see who needs to supply it. The office uses reported task events. Private notes, screens and full agent conversations stay out of the replay.
4. **Compare revisions.** The first delivery passes the single export test but fails the batch test. The reviewer records the failing case and requests changes. Both versions remain available when the developer resubmits.
5. **Reuse the solution.** Save the reproduction steps, affected version and fix as a case for review. Preview a workflow template with roles for support, engineering and testing. A preview lets the team check the sequence before anyone starts work.

[View a handoff replay](docs/assets/tour/office-replay-en.png) · [Explore workflow design](docs/assets/tour/office-design-case-en.png)

![Task list with priorities, assignees and actions available to the signed-in user](docs/assets/tour/tasks-en.png)

![Virtual office with the active tasks, queues and review status of each team member](docs/assets/tour/office-scene-en.png)

### Choose how much work to delegate

DevFlow manages permissions, task history and review. A connected AI client performs authorized work in a configured workspace. Start with a read-only request such as “List the three tasks that have waited longest for review and include links.” With draft access, ask the agent to turn meeting notes into proposed tasks and flag missing owners.

Autonomous execution requires explicit authorization. An agent can submit results for human review. Submission alone does not merge code or deploy it.

| Entry point | What to expect |
| --- | --- |
| Web app | Plan, assign, review and report without an AI client. |
| Codex and Claude Desktop | Request access to tasks, drafts and authorized work through a paired client. |
| CodeBuddy IDE and Code CLI | Install separately. Available interface components vary by client. |
| Cursor | Experimental MCP access for queries and optional drafts. Dispatch and conversational execution are unavailable. |
| Subscription client | Pick up eligible assignments in a configured workspace and submit results for review. |

In a [recorded Codex handoff test](docs/parallel/codex-native.md), session A checked the baseline, saved the handoff and confirmed it had stopped. Session B verified the project, Git revision and workspace. Once the operator approved the switch, B ran regression tests and submitted the results. A supervisor accepted the delivery in the web app. The test used demo data and made no remote code changes.

When a device goes offline, check its last reported step and confirm that execution has stopped before switching devices. See the [client matrix](docs/parallel/client-matrix.md), [plugin guide](docs/agent-plugins.md) and [MCP reference](docs/mcp-contract.md) for permissions and tested capabilities. These guides are in Chinese.

### Check what the weekly report actually proves

After a repository is connected, DevFlow uses explicit task IDs to link commits to tasks. Ambiguous matches need review. Unmatched changes stay out of evidence reports. You can also record work manually.

A commit shows that code changed. A submission identifies the revision offered for review. Acceptance records a reviewer’s decision. Check deployment records separately to establish what reached production.

Use **Reports → Work log → Risks** to investigate overdue work, blockers, review delays and capacity issues. In **Reports**, review daily, weekly or monthly results by project. Personal reports count work you performed or contributed to. Assigning or reviewing a task alone does not count as implementing it. Weeks run Monday through Sunday in Beijing time. Export weekly and monthly reports to Word or Excel, or configure email delivery with a verified address.

![Engineering team weekly report with a summary and work grouped by project](docs/assets/tour/team-week-en.png)

## Running DevFlow

The Vue 3 interface and FastAPI service run together with a local SQLite database. Manual task management works without a model or SMTP server. AI execution requires explicit authorization and a configured client. A person reviews each delivery.

Use a separate data directory for production. Disabling demo mode does not remove existing demo accounts. See the [setup and backup guide](docs/getting-started.md), [agent setup](docs/agent-subscription.md) and [MCP contract](docs/mcp-contract.md) in Chinese.
