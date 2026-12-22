# DevFlow user guide

[Project home](README.md) · [简体中文](README.zh-CN.md) · [Run the English demo](README.md#try-with-docker) · [Documentation index](docs/README.md)

**DevFlow is a self-hosted workspace for developers and small teams who work with AI agents.** A developer can plan the day, a lead can find a blocked handoff, and a reviewer can compare two deliveries. They all use the same task, with its source material, acceptance criteria and history.

## Product tour

These screenshots come from an isolated English demo with fictional accounts and projects. The administrator sees the organization. A developer sees their own priorities and the projects they can access.

[Plan your day](#plan-your-day) · [Turn notes into tasks](#turn-notes-into-tasks) · [Coordinate teams](#coordinate-teams) · [Review a delivery](#review-a-delivery) · [Work with AI agents](#work-with-ai-agents) · [Check a report](#check-a-report)

## Plan your day

Open **My tasks → Today**. Check deadlines and star up to three priorities. Your order is personal, so moving a task to the top of your day leaves the project priority unchanged.

![A developer’s plan with a starred task, due dates and separate tabs for waiting and completed work](docs/assets/ui/today-en-e952899e2f.png)

For a reminder such as “Ask the customer for a sample this afternoon,” start with a private note. If a teammate needs to follow up, preview the note as a task draft and add the context they need. Private notes stay out of team reports.

Open **Notifications** to separate new assignments, requested changes and deliveries waiting for your review. Marking a message as read leaves the delivery pending. Open the version, check its evidence and record your decision.

[Developer notifications](docs/assets/ui/inbox-en-213d36d558.png) · [Administrator overview](docs/assets/ui/overview-en-7de60335da.png)

## Turn notes into tasks

Choose an entry point based on how much work remains to define the task.

| What you have | Where to start | What to check |
| --- | --- | --- |
| A specific defect | New task | Reproduction steps, impact, expected result and sample files |
| A list of agreed actions | Tasks → Batch drafts | One action per line, duplicates removed, owner and date checked |
| A long discussion | Task assistant | Correct project and customer, supporting material and any uncertain details |

![Batch drafts extracted from sample notes for support, engineering and QA](docs/assets/ui/drafts-en-1b91da8ae5.png)

For example, ask the assistant to prepare a list for review.

> Extract the follow-up actions from these notes. Keep owners and dates that people agreed to. Flag missing decisions and let me review the suggestions before publishing anything.

**A suggestion becomes a draft when you confirm creation. Publishing is a separate action.** Before publishing, choose who will do the work and who will review it. Replace “Fix the export” with a testable requirement such as “Single and batch exports must preserve the column order shown on screen. Attach two redacted samples and the regression results.”

![Task list showing identifiers, status, priority, assignees and available actions](docs/assets/ui/tasks-en-cda179fc3f.png)

Link the customer ticket to the defect and engineering tasks so support can find the fix later. For recurring problems, save a case under **Find solutions** with the affected version, reproduction steps and source.

[Task authoring](docs/member-task-authoring.md) · [Attachments](docs/task-attachments.md) · [Customer and material scope](docs/assistant-customer.md)

## Coordinate teams

Use **Timeline** to check whether development, integration and regression testing overlap. Expand a project for individual dates or choose **Board & calendar** to see the schedule by day.

![Expanded projects and task bars on the same timeline](docs/assets/ui/timeline-en-cffd2c5091.png)

Open **Virtual office** to see who needs help now. The office builds a floor plan from visible accounts and team memberships. It supports layouts for 1–100 people, reorganizes rooms as departments grow and counts a cross-team member once on the full map.

![Office floor plan showing reception, a meeting room, management offices and team desks](docs/assets/ui/office-scene-en-bbf7f2e39f.png)

- **Find someone.** Filter by department, project or role. Search for a name or task. Zoom and drag the map, then use **Fit all** to return to the full layout. The [member list](docs/assets/ui/office-members-en-6483e9d058.png) makes it easy to compare workloads.
- **Understand seating.** Explicit job titles place a person at reception, in a management office or with supervisors. An administrator does not automatically occupy the owner’s office. Seating has no effect on access rights.
- **Locate a blocker.** Select a desk to inspect active, queued and waiting work. Check whether someone needs a sample, a scheduling decision or a review. Desk status reflects reported work and cannot establish attendance.
- **Choose a layout.** Under **Layout and appearance**, switch between the floor plan and list views, choose illustrated avatars, pixel art or initials, and change the desk colors. The browser remembers preferences for each account.

![A selected desk with a queue of active and waiting tasks](docs/assets/ui/office-drawer-en-b0be08b8ae.png)

[Floor plan and zoom controls](docs/office-floor.md) · [Workflow preview](docs/assets/ui/office-design-case-en-dc8585c087.png) · [Team responsibilities](docs/small-team-workflow.md)

## Review a delivery

Filter tasks by due, creation, update, submission or completion date. From [completed tasks](docs/member-task-authoring.md), send an accepted item to testing. Leave the ticket open for pickup or select a tester. [Team leave](docs/calendar-and-leave.md) is visible when assigning work.

In this example, the developer tested a date filter for a single day. The reviewer asked for a range spanning two months. The developer checked that case and cleared the filter, then submitted a second version.

![Step history for TC-DEMO-002 with the first submission, a request for changes and a second submission](docs/assets/ui/office-steps-en-c27198bb8d.png)

**Step history** shows the sequence of events. **Delivery versions** lets the reviewer inspect what changed between submissions. Version two still needs a decision. Use **Animation and replay** to follow a handoff along the time slider and identify the next person responsible.

![A task handoff with the historical event and next owner visible on the replay timeline](docs/assets/ui/office-replay-en-86448b674f.png)

## Work with AI agents

Use the web app for project administration, assignment and acceptance. The desktop workspace connects to your team’s service for daily work and device operations. You can build the macOS client locally. For a Windows trial, choose the x64 or ARM64 package for your device. A plugin lets you ask about tasks inside a development tool. Check that each client uses the intended service, account and project before granting access.

| Goal | What to do |
| --- | --- |
| Check assigned work | Open **Plugins & subscriptions → Plugins & devices**. Pair the client with read access and verify which projects it can see. |
| Manage teams, customers, Git branches and deployments | Choose **Use my account permissions** when pairing. The [action catalog](docs/plugin-frontend-actions.md) follows your current permissions. |
| Prepare tasks | Grant draft access if needed. Review suggestions, owners and acceptance criteria before publishing. |
| Set up scheduled pickup | Under **Task subscriptions**, check task approval, the local directory and a separate personal credential. Open **Subscription settings**, acknowledge the first scan and copy the instructions into your client. |
| Continue one task in Codex | Give the task number in the project chat. Open **Codex handoff** to review the device, time limit and handoff count before approving. |
| Continue in another session | Record the branch, commit, tests and remaining work. Confirm the previous executor stopped, then verify the receiving workspace. |

The subscription and plugin screenshots below show an earlier version. In the current interface, open **Plugins & subscriptions** and select the tab listed above.

![Earlier member view with assigned work, client activity and available actions](docs/assets/ui/subscription-en-fa0080b1be.png)

Under **Tasks → Execution**, select **Needs attention only** to find blocked, paused or returned tasks, pending handoffs and execution issues. If a device goes offline, inspect the last reported step and confirm whether the process is still running. **A handoff record does not transfer uncommitted local files.**

![Execution filtered to tasks that need attention, with the selected blocker and next step](docs/assets/ui/attention-en-48a7bfd52b.png)

Codex, Claude Desktop, CodeBuddy IDE and CodeBuddy Code CLI have separate setup paths. Cursor support is experimental. Available actions depend on the client and permissions. Planning, rule-based task capture, human review and standard reports work without an AI model.

[Earlier plugin screen](docs/assets/ui/plugins-en-37021e33a0.png) · [Client setup](docs/agent-plugins.md) · [Task subscriptions](docs/agent-subscription.md) · [Recorded Codex handoff](docs/parallel/codex-native.md)

## Check a report

Use **Reports** for personal and team results. To verify an item in a weekly report, follow it back to the underlying work.

1. Choose a team, member and period you can access. Dates use Beijing time. Weeks run Monday through Sunday and months follow the calendar.
2. Find the task under its project. Check who contributed, the delivery version and the reviewer’s decision. Assigning or reviewing a task alone does not count as implementing it.
3. Open **Work log → Tasks & commits** to check linked Git activity. Review ambiguous matches when a commit mentions several task IDs. You can also record work manually without a repository connection.
4. Open **Risks** to find overdue work, blockers and delayed reviews. Daily, weekly and monthly reports are available as editable Word documents, both by download and as email attachments. Weekly and monthly reports also offer Excel exports. For scheduled delivery, configure outgoing mail, verify the recipient address and subscribe.

![A weekly team report organized by project, including completed work, outstanding issues and next week’s plan](docs/assets/ui/team-week-en-78698be696.png)

A commit records a code change. A submission identifies the revision offered for review. Acceptance records the reviewer’s decision. Check **Deployments** separately when you need to establish what reached a customer environment.

Open a [team daily report](docs/assets/ui/daily-en-d247900e53.png) to review work completed or advanced that day. Use [Period analysis](docs/assets/ui/analysis-en-14cc3e16c0.png) to compare completed tasks and assignments across a date range.

[Reports and email](docs/weekly-mail-and-manual-refresh.md) · [Setup and backups](docs/getting-started.md) · [Access controls](docs/organization-and-login.md) · [Contributing](CONTRIBUTING.md)

The linked technical guides are primarily in Chinese. The [English quick start](README.md#try-devflow) includes the demo command and a link to the sample accounts.
