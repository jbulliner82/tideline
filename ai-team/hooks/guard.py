"""Claude Code guard (PreToolUse hook): keeps every AI worker away from the Kraken key and from anything that moves
money or changes limits. Exit code 2 blocks the tool call and tells Claude why. Deterministic, no AI.
On native Windows Claude Code has no sandbox, so this lowers the risk; the real protection is that the key is
locked to your Windows account, can't withdraw, and every buy passes the trading gateway (D-024)."""
import json, re, sys

SECRET = re.compile(r"(data[\\/]+secrets|kraken_key|nonce\.txt|paste_here|\.env\b|api[_-]?secret)", re.I)
MONEY = re.compile(r"live\.py\b[^|&;]*\b(setup|test-order|start|mode|approve|reject|done|skip|pause|resume|cancel-buys|kill|"
                   r"reset-breaker|alerts|sync)\b", re.I)
LIVE_API = re.compile(r"(localhost|127\.0\.0\.1):8787/api/live/", re.I)
CONFIG_EDIT = re.compile(r"(^|[\\/])config\.json$", re.I)

try:
    ev = json.load(sys.stdin)
except Exception:
    sys.exit(0)
tool, inp = ev.get("tool_name", ""), ev.get("tool_input") or {}
text = json.dumps(inp)
why = None
if SECRET.search(text):
    why = "Tideline's key and secrets folder are off-limits to AI workers (CLAUDE.md, RISK_POLICY.md)."
elif tool == "Bash" and MONEY.search(inp.get("command", "")):
    why = "Only the owner moves money or changes trading modes; AI workers may run `live.py status` and the tests, nothing else."
elif tool == "Bash" and LIVE_API.search(inp.get("command", "")):
    why = "AI workers never press dashboard buttons."
elif tool in ("Edit", "Write", "MultiEdit") and CONFIG_EDIT.search(inp.get("file_path", "")):
    why = "config.json holds the owner's limits; propose changes in a report instead."
if why:
    print(why, file=sys.stderr)
    sys.exit(2)
sys.exit(0)
