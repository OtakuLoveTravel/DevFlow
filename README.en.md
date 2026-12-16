# DevFlow

**English** · [简体中文](README.zh-CN.md) · [Project home](README.md) · [MulanPSL-2.0](LICENSE)

[Team pilot and support (Chinese)](docs/parallel/pilot.md) · [90-second simulation](docs/parallel/devflow-demo.webm) · [Implementation and validation](docs/parallel/progress.md)

DevFlow is a self-hosted task manager for small software teams. Track a request from the first support ticket to the final review, whether a teammate or an authorized AI agent does the work. Reviewers can compare successive deliveries and check the evidence behind each change.

[Try the English demo](README.md#try-devflow) · [Product tour](#product-tour) · [Documentation in Chinese](docs/README.md)

## Product tour

These screenshots use a fresh English demo database. You can switch languages in the top bar. Your account remembers the choice. Task titles, notes and attachments keep their original content.

### Find documents by project

Open **Collaboration → Documents** and select a project on the left, or use the picker on mobile. Search source files, templates and deliverables by filename, task ID or title. Click a filename to preview it or **Download** to save the original.

You see only authorized files and task links. A file linked to several tasks appears once. Tasks in the recycle bin are excluded. **No linked task** lists your own unattached uploads. Each upload creates a separate file, so **Updated** shows its upload time, newest first.

### Decide what to work on

Start in **Overview**. Select a date under **Next 7 days** to see what is due, or select **Blocked** to find tasks that need help. Open **My reviews** to see deliveries waiting for your decision.

![Overview with priorities, upcoming deadlines and project risks](docs/assets/tour/overview-en.png)

### Follow a task through review

In **Tasks**, filter by status or assignee. For example, link a ticket about incorrect export columns to a bug, assign the fix and submit the result with test evidence. If the reviewer requests changes, the previous delivery remains available.

![Task list with priorities, assignees and actions available to the signed-in user](docs/assets/tour/tasks-en.png)

### Compare project schedules

Open **Timeline** and expand a project to compare individual tasks against its schedule. The bars show when work overlaps and how far it has progressed.

![Expanded project schedules and individual task bars](docs/assets/tour/timeline-en.png)

### Review the week

Open **Reports**, select **Team report**, then **Weekly**. Review completed work, blockers and next steps by project. Export the report to Word or the details to Excel. Weeks run from Monday through Sunday in Beijing time.

![Engineering team weekly report with a summary and work grouped by project](docs/assets/tour/team-week-en.png)

## Running DevFlow

The Vue 3 interface and FastAPI service run together with a local SQLite database. Manual task management works without a model or SMTP server. AI execution requires explicit authorization and a configured client. A person reviews each delivery.

Use a separate data directory for production. Disabling demo mode does not remove existing demo accounts. See the [setup and backup guide](docs/getting-started.md), [agent setup](docs/agent-subscription.md) and [MCP contract](docs/mcp-contract.md) in Chinese.
