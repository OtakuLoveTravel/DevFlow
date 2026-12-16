# DevFlow

**English** · [简体中文](README.zh-CN.md) · [Project home](README.md) · [MulanPSL-2.0](LICENSE)

DevFlow is a self-hosted workspace for developers and small teams. Use it on your own to plan the day and look back on the week. With a team, keep assignments, handoffs, test results and review decisions on the same task. You can also authorize AI agents to carry out specific work.

[Try the English demo](README.md#try-devflow) · [90-second simulation](docs/parallel/devflow-demo.webm) · [Documentation in Chinese](docs/README.md)

## Product tour

A customer reports that an exported spreadsheet has its columns in the wrong order. Follow the ticket from support to engineering, through review and into the weekly report. The screenshots use demo data.

### Plan the day

Support links the ticket to a bug and records the expected column order and steps to reproduce it. A developer picks the fix as one of three priorities in **Today’s plan**. To check competing deadlines, select a day in the seven-day overview.

![Overview with priorities, upcoming deadlines and project risks](docs/assets/tour/overview-en.png)

### Find the next person to act

In the **Virtual office**, the team lead can see whether anyone has picked up the fix. If the reviewer is waiting for a sample file, the lead can open the task and add it. Expand the project in **Timeline** to see whether the schedule leaves time for regression testing.

[View the virtual office in Chinese](docs/parallel/office-scene.png)

![Expanded project schedules and individual task bars](docs/assets/tour/timeline-en.png)

### Review the fix

The developer submits change notes, a sample export and test results. The reviewer checks the columns against the original ticket. If single exports pass but batch exports still fail, the reviewer can describe the failing case and request changes. The first delivery stays available for comparison when the next revision arrives.

![Task list with priorities, assignees and actions available to the signed-in user](docs/assets/tour/tasks-en.png)

In **Documents**, search by project, task ID or filename. Each upload preserves a separate file. Only files and task links you have permission to see appear in the results.

### Trace the weekly report back to the task

In **Reports**, choose **Team report** and **Weekly**. Check what shipped and what remains blocked by project. Open a task to verify the details, export the report to Word or download the data as Excel. Weeks run from Monday through Sunday in Beijing time.

![Engineering team weekly report with a summary and work grouped by project](docs/assets/tour/team-week-en.png)

## Bring an AI agent into the workflow

Once you connect a client, try a read-only request.

> Review my plan for today. Suggest three priorities based on deadlines and blockers. Leave the plan unchanged.

Before authorizing an agent to work on the fix, confirm the scope, workspace and acceptance criteria. Check **Execution and handoff** for progress and next steps. A person reviews the result. See the [client matrix](docs/parallel/client-matrix.md) and [two-session Codex handoff test](docs/parallel/codex-native.md) for tested capabilities. Both documents are in Chinese.

## Running DevFlow

The Vue 3 interface and FastAPI service run together with a local SQLite database. Manual task management works without a model or SMTP server. AI execution requires explicit authorization and a configured client. A person reviews each delivery.

Use a separate data directory for production. Disabling demo mode does not remove existing demo accounts. See the [setup and backup guide](docs/getting-started.md), [agent setup](docs/agent-subscription.md) and [MCP contract](docs/mcp-contract.md) in Chinese.
