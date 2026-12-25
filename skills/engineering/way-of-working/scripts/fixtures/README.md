Screens for `test_rex_review.py`'s fake rex.

- `kimi-wrapped-prompt.txt`: Kimi's pane on 2026-10-25 with the review prompt typed but not sent, wrapped over 20 lines inside its input box, copied from a live `rex-review.sh` run that misread it.
- `kimi-idle-session.txt`: Kimi's question when a prompt goes into a session left idle. Rebuilt from the dialog's words as seen on 2026-10-25 ("This session has been idle for 57m and is ~198k tokens.", then "Compact and continue", "Start a new session", "Continue as-is", "Don't ask me again"); the live screen was gone before it could be copied.
- `kimi-scrolled-prompt.txt`: Kimi's pane on 2026-10-25 with the review prompt typed but not sent and longer than the input box, which scrolled it: the top border reads "↑ 13 more" and the first visible line is the middle of the prompt. Copied from a live `rex-review.sh` run that read it as an unknown screen.
- `kimi-usage-limit.txt`: Kimi's pane on 2026-10-26 after it reached its 5-hour usage limit mid-review (one line shortened), copied from a live run that ended "finished without writing the report".
- `kimi-running-agents.txt`: Kimi's pane on 2026-10-26 while a review ran its agents (lines trimmed), copied from a live run that read it as "never settled" and gave up.
- `codex-pasted-prompt.txt`: Codex 0.180.0's pane on 2026-12-25 with the review prompt pasted but not sent, copied from a live `rex-review.sh` run that read it as an empty input line (paths shortened).
