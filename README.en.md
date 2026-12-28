# DevFlow user guide

[Project home](README.md) · [简体中文](README.zh-CN.md) · [Run the English demo](README.md#try-with-docker) · [Documentation index](docs/README.md)

**DevFlow is a self-hosted workspace for developers and small teams who work with AI agents.** A developer can plan the day, a lead can find a blocked handoff, and a reviewer can compare two deliveries. They all use the same task, with its source material, acceptance criteria and history.

## Product tour

These screenshots show the current source tree with fictional accounts and projects. The [source demo](README.md#try-devflow) starts with [four desks](docs/assets/ui/office-live-en-6e2057fce3.webp). The seven-person example uses simulated handoffs to show how work moves between teams. The administrator sees the organization. A developer sees their own priorities and the projects they can access.

[Plan your day](#plan-your-day) · [Turn notes into tasks](#turn-notes-into-tasks) · [Coordinate teams](#coordinate-teams) · [Review a delivery](#review-a-delivery) · [Work with AI agents](#work-with-ai-agents) · [Check a report](#check-a-report)

## Plan your day

Open **My tasks → Today**. Add a task with a short title, or choose **Log completed work** if you finished something without an existing task. For an existing assignment, submit your work on the original task. You can do this yourself without granting AI access.

Check deadlines and star up to three priorities. Your order is personal, so moving a task to the top of your day leaves the project priority unchanged.

![A developer’s plan with a starred task, due dates and separate tabs for waiting and completed work](docs/assets/ui/today-en-59725598f9.webp)

For a reminder such as “Ask the customer for a sample this afternoon,” start with a private note. If a teammate needs to follow up, preview the note as a task draft and add the context they need. Private notes stay out of team reports.

If a task needs a customer sample, record the blocker and open **View next item** to find independent work. The blocked task and its dependents keep their current status. Use **Personal briefing** to check who is waiting for review.

Open **Notifications** to separate new assignments, requested changes and deliveries waiting for your review. Marking a message as read leaves the delivery pending. Open the version, check its evidence and record your decision.

[Developer notifications](docs/assets/ui/inbox-en-b5892de8ae.webp) · [Administrator overview](docs/assets/ui/overview-en-ebc1d50e0a.webp)

## Turn notes into tasks

Choose an entry point based on how much work remains to define the task.

| What you have | Where to start | What to check |
| --- | --- | --- |
| A specific defect | New task | Reproduction steps, impact, expected result and sample files |
| A list of agreed actions | Tasks → Batch drafts | One action per line, duplicates removed, owner and date checked |
| A long discussion | Task assistant | Correct project and customer, supporting material and any uncertain details |

![Batch drafts extracted from sample notes for support, engineering and QA](docs/assets/ui/drafts-en-89e4d7b675.webp)

For example, ask the assistant to prepare a list for review.

> Extract the follow-up actions from these notes. Keep owners and dates that people agreed to. Flag missing decisions and let me review the suggestions before publishing anything.

**A suggestion becomes a draft when you confirm creation. Publishing is a separate action.** Before publishing, choose who will do the work and who will review it. Replace “Fix the export” with a testable requirement such as “Single and batch exports must preserve the column order shown on screen. Attach two redacted samples and the regression results.”

![Task list showing identifiers, status, priority, assignees and available actions](docs/assets/ui/tasks-en-db375fa2e4.webp)

Link the customer ticket to the defect and engineering tasks so support can find the fix later. For recurring problems, save a case under **Find solutions** with the affected version, reproduction steps and source.

[Task authoring](docs/member-task-authoring.md) · [Attachments](docs/task-attachments.md) · [Customer and material scope](docs/assistant-customer.md)

## Coordinate teams

Use **Timeline** to check whether development, integration and regression testing overlap. Expand a project for individual dates or choose **Board & calendar** to see the schedule by day.

![Expanded projects and task bars on the same timeline](docs/assets/ui/timeline-en-8b0c24a62d.webp)

Open **Virtual office** to see who needs help now. The office builds a floor plan from visible accounts and team memberships. Each person has one desk, even if they belong to several teams. Desks keep their size and wrap to new rows as the window narrows or the team grows.

![Two departments with seven desks showing current work, review and leave](docs/assets/ui/office-scene-en-2eed197d7c.webp)

- **Find someone.** Open **Find and review** with the magnifying glass. Filter by department, project or role, or search by name or task. Expand the member list to compare workloads.
- **Understand seating.** Explicit job titles place a person at reception, in a management office or with supervisors. An administrator does not automatically occupy the owner’s office. Seating has no effect on access rights.
- **Locate a blocker.** Select a desk to inspect active, queued and waiting work. Check whether someone needs a sample, a scheduling decision or a review. Desk status reflects reported work and cannot establish attendance.
- **Follow a handoff.** When a new handoff arrives, a character carries the file to the recipient and returns to their desk. The office clocks, daylight and weather can follow the city configured on the server.

![A selected desk with a queue of active and waiting tasks](docs/assets/ui/office-drawer-en-77e49bd960.webp)

[Desk animation](docs/assets/ui/office-workstations-d1750e7607.webp) · [Seating and handoffs](docs/office-floor.md) · [Office city and weather](docs/office-floor.md#部署城市与天气) · [Team responsibilities](docs/small-team-workflow.md)

## Review a delivery

Filter tasks by due, creation, update, submission or completion date. For a solo project, select **I'll develop it** after accepting the requirement and **I'll test it** after accepting the development work. Confirm the test outcome before creating an operations ticket. Deployment requires a separate decision.

To involve a teammate, open [completed tasks](docs/member-task-authoring.md), choose **Send for testing** and select a tester or confirm publication for someone to claim. [Team leave](docs/calendar-and-leave.md) is visible when assigning work.

In this example, the developer tested a date filter for a single day. The reviewer asked for a range spanning two months. The developer checked that case and cleared the filter, then submitted a second version.

![Step history for TC-DEMO-002 with the first submission, a request for changes and a second submission](docs/assets/ui/office-steps-en-c5ac7c1e49.webp)

**Step history** shows the sequence of events. **Delivery versions** lets the reviewer inspect what changed between submissions. Version two still needs a decision. Use **Find and review → Replay handoffs** to follow a handoff along the time slider and identify the next person responsible.

![A task handoff with the historical event and next owner visible on the replay timeline](docs/assets/ui/office-replay-en-91f33e0e4b.webp)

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

In **Plugins & subscriptions → Task subscriptions**, open **Assigned to me** to see which tasks are blocked or awaiting review. [Subscription settings](docs/assets/ui/subscription-settings-en-a5137024bd.webp) lets you choose a client and copy the setup instructions. Review and run them in the selected client to enable pickup.

![Assigned tasks with blockers, review status, connected devices and project folders](docs/assets/ui/subscription-en-1d2b6c9763.webp)

Under **Tasks → Execution**, select **Needs attention only** to find blocked, paused or returned tasks, pending handoffs and execution issues. If a device goes offline, inspect the last reported step and confirm whether the process is still running. **A handoff record does not transfer uncommitted local files.**

![Execution filtered to tasks that need attention, with the selected blocker and next step](docs/assets/ui/attention-en-e08883dcfb.webp)

Codex, Claude Desktop, CodeBuddy IDE and CodeBuddy Code CLI have separate setup paths. Cursor support is experimental. Available actions depend on the client and permissions. Planning, rule-based task capture, human review and standard reports work without an AI model.

[Plugins & devices](docs/assets/ui/plugins-en-6c5908227f.webp) · [Client setup](docs/agent-plugins.md) · [Task subscriptions](docs/agent-subscription.md) · [Recorded Codex handoff](docs/parallel/codex-native.md)

## Check a report

Use **Reports** for personal and team results. To verify an item in a weekly report, follow it back to the underlying work.

1. Choose a team, member and period you can access. Dates use Beijing time. Weeks run Monday through Sunday and months follow the calendar.
2. Find the task under its project. Check who contributed, the delivery version and the reviewer’s decision. Assigning or reviewing a task alone does not count as implementing it.
3. Open **Work log → Tasks & commits** to check linked Git activity. Review ambiguous matches when a commit mentions several task IDs. You can also record work manually without a repository connection.
4. Open **Risks** to find overdue work, blockers and delayed reviews. Daily, weekly and monthly reports are available as editable Word documents, both by download and as email attachments. Weekly and monthly reports also offer Excel exports. For scheduled delivery, configure outgoing mail, verify the recipient address and subscribe.

![A weekly team report organized by project, including completed work, outstanding issues and next week’s plan](docs/assets/ui/team-week-en-20d12db9e5.webp)

A commit records a code change. A submission identifies the revision offered for review. Acceptance records the reviewer’s decision. Check **Deployments** separately when you need to establish what reached a customer environment.

Open a [team daily report](docs/assets/ui/daily-en-623da09536.webp) to review work completed or advanced that day. Use [Period analysis](docs/assets/ui/analysis-en-9470128cc3.webp) to compare completed tasks and assignments across a date range.

[Reports and email](docs/weekly-mail-and-manual-refresh.md) · [Setup and backups](docs/getting-started.md) · [Access controls](docs/organization-and-login.md) · [Contributing](CONTRIBUTING.md)

The linked technical guides are primarily in Chinese. The [English quick start](README.md#try-devflow) includes the demo command and a link to the sample accounts.
