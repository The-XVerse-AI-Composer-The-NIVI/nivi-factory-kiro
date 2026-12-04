---
description: NIVI step A1 — review and approve the NIVI Factory constitution (once; changes later only as a new factory version)
argument-hint: "[change you want in the constitution]"
allowed-tools: Bash, Read, Edit, AskUserQuestion
model: opus
---
Step **A1** of The NIVI Factory. Input (optional): **$ARGUMENTS**

1. Read `~/xverse-factory/constitution.md`. Summarise it for the user in at most 8 bullets: golden rule, classification (ECU first), documents and IDs, gates, models and escalation, knowledge sources.
2. If the input asks for a change, propose the exact edit and apply it after the user agrees.
3. AskUserQuestion with the options:
   - **Approve (Recommended)**;
   - **Change something**;
   - **Not now**.
4. On approval, set `Status | approved`, bump the version to `1.0` (or minor +1 for later changes), and append a line "Approved by the PO on <date>".
5. Log it: `~/xverse-factory/scripts/journal.py add --req ${REQ:-none} --role conductor --task-class triage --model claude-opus-5-5 --attempt 1 --outcome pass --summary "A1 constitution approved v<x>"`.

Never weaken the golden rule. If the user asks to, explain the risk and ask for an explicit confirmation.
