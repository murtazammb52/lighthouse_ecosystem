---
name: pickup-jira
description: Intelligently select the next Jira ticket to work on and begin implementation. Use this when the developer wants to start the next task from the backlog.
---

# Pick Up the Next Jira Ticket

Select the optimal next ticket from Jira and begin implementing it.

## Step 1 — Fetch Open Tickets

```
get_next_ticket(repo=<current repo owner/name>)
```

This returns open, unassigned tickets ordered by priority. Review the full list.

## Step 2 — Select the Best Next Ticket

Apply these rules in order:

1. **No open blockers** — skip any ticket with unresolved blocking dependencies
2. **Highest priority** — among unblocked tickets, prefer Critical > High > Medium > Low
3. **Right size** — prefer tickets ≤ 5 story points for a single session; skip 13-point tickets unless it is the only option
4. **Type order** — within the same priority, prefer: Bug > Story > Task
5. **Context fit** — if you just implemented something in module X, prefer tickets also in module X (avoids costly context switching)

If multiple tickets score equally, pick the one created earliest.

## Step 3 — Confirm Selection

Before starting, show the developer:
- The selected ticket key and title
- Why you selected it (priority, no blockers, estimated size)
- The 2-3 next tickets you will work on after this one

Wait for the developer to confirm or redirect before proceeding.

## Step 4 — Begin Implementation

Once confirmed, hand off to the implementation workflow:

```
/implement-from-jira <ticket-key>
```
