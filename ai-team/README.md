# AI team definitions

These files configured the Claude Code workers that built, reviewed, researched and monitored Tideline. In the
original project they lived under `.claude/` (agents, skills and the guard hook); they are published here as
reference. See [docs/AI_TEAM.md](../docs/AI_TEAM.md) for how the roles fit together.

| Folder | What it is |
|---|---|
| `agents/` | Sub-agent definitions: `analyst`, `researcher`, `reviewer`, `release-manager`, `ops-guardian` |
| `skills/` | Repeatable procedures: `daily-brief`, `research-next`, `review-release`, `build-release`, `ops-check`, `state-update` |
| `hooks/guard.py` | The `PreToolUse` hook that blocked every AI worker from the key folder, money-moving commands, the dashboard's buttons and `config.json` (exit code 2 blocks the tool call) |

Some files they refer to (the project state file, the policies with the real limits, report folders, review records)
are not part of this published copy. The original `settings.json` that wired the hook in is not included either; a
minimal equivalent is:

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash|Read|Edit|Write|MultiEdit|Grep|Glob|NotebookEdit",
        "hooks": [{ "type": "command", "command": "python \"$CLAUDE_PROJECT_DIR/.claude/hooks/guard.py\"" }] }
    ]
  }
}
```
