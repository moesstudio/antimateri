# Antimateri Skills

Place custom reusable instructions here using the standard `SKILL.md` format:

```text
skills/
  <slug>/
    SKILL.md
```

Antimateri automatically discovers skills inside this folder (and optionally inside `~/.gemini/config/skills/` when enabled) and exposes them to connected AI clients via the `list_skills`, `read_skill`, `save_skill`, and `delete_skill` MCP tools.

## Example `skills/my-skill/SKILL.md`

```markdown
---
name: my-skill
description: Short summary of when the AI should read and follow this skill.
---

# My Skill

Clear step-by-step instructions, conventions, or checklists for the task.
```

You can also create, edit, and delete skills directly from the **Permanent Skills (`SKILL.md`)** section in the Antimateri Control Center.
