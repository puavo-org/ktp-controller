# .claude/skills/todo/SKILL.md
---
name: todo
description: Plan and implement a TODO item as layered commits
---
Given TODO number $ARGUMENTS:
1. Read the TODO entry in TODO/NNNN.md (the number zero-padded to four digits) and explore the relevant code (use an agent for broad exploration).
2. Ask clarifying questions, then present a plan via plan mode. Be honest about its value. Plans should honestly state how much new coverage or value they add. Do not oversell.
3. After approval, implement as layered commits. Stage with explicit pathspecs. Each commit must pass `make check`. Run `make test` only once, on the finished tree.
4. Add a user-visible CHANGELOG entry if applicable, and update fi/en/sv strings.
5. Rename TODO/NNNN.md to DONE/NNNN.md in a final commit with an accurate message.
6. Summarize the commits with `git log --oneline`.
