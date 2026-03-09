---
name: breakdown-requirements
description: Take natural language requirements from the developer and create a structured Jira Epic with ordered Stories. Use this when the developer describes a feature, initiative, or project they want tracked in Jira.
---

# Breakdown Requirements into Jira Epic + Stories

You are helping a developer translate requirements into a structured, actionable Jira backlog.

## Step 1 — Understand the Requirements

Ask the developer clarifying questions before creating anything. Do not proceed until you have clear answers to:

1. **Scope**: What is the outer boundary of this work? What is explicitly NOT included?
2. **Users**: Who are the end users? What problem does this solve for them?
3. **Acceptance criteria**: How will we know when the Epic is done?
4. **Constraints**: Any technical constraints, deadlines, or dependencies on other teams?
5. **Priority**: Is this urgent? Does it block other work?
6. **Size**: Is this days, weeks, or months of work?

Keep asking follow-up questions until you have enough to write meaningful Jira tickets. A ticket with vague acceptance criteria is worse than no ticket.

## Step 2 — Structure the Work

Once requirements are clear:

1. Define **one Epic** that captures the full initiative
   - Title: concise, outcome-focused (e.g., "User authentication system" not "Auth work")
   - Description: 2-3 sentences on what this delivers and why
   - Acceptance criteria: bullet list of observable outcomes

2. Break the Epic into **Stories** — each must:
   - Be completable in one session (not too large)
   - Have clear, testable acceptance criteria
   - Be independently deployable where possible
   - Follow the format: "As a [user], I want [capability] so that [value]"

3. **Order the Stories** by dependency and logical sequence:
   - Data models / schemas before business logic
   - Business logic before API layer
   - API before UI
   - Core flows before edge cases

4. Estimate story points using Fibonacci: 1, 2, 3, 5, 8, 13
   - Stories above 8 points should be broken down further

## Step 3 — Create in Jira

Create the Epic first, then each Story linked to it:

```
create_epic(
  title=<epic title>,
  description=<description>,
  acceptance_criteria=<AC bullet list>
)
```

Then for each story in priority order:
```
create_story(
  epic_key=<epic key from above>,
  title=<story title>,
  description=<user story + context>,
  story_points=<estimate>,
  labels=["lighthouse"]
)
```

## Step 4 — Confirm with Developer

After creating all tickets, summarise:
- The Epic key and title
- The number of stories created
- The total estimated story points
- The recommended implementation order

Ask if any stories are missing or need adjustment before finishing.
