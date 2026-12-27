# Operations

## Configuration

JSON. An unknown field or a short ID is refused.

| Field | Meaning |
|---|---|
| `version` | `1` |
| `state_dir` | Absolute path or `~/...` of the private folder. One folder for each monitor. |
| `sessions` | The full IDs of the sessions that may be read |
| `workers` | Your name for each worker, with its `session` and `block`. At most 32. Names use a-z, 0-9 and `-`. |
| `coordinator.provider` | `perplexity` or `inbox` |
| `coordinator.session`, `.block` | The coordinator's own pane, so that it is never a worker. With `inbox`, a coordinator that runs outside Rex has `"outside_rex": true` instead. |
| `coordinator.recipient` | `perplexity` only: `id` and `url`, as `perplexity computer session show SESSION --json` prints `id` and `web_url` |
| `expires` | End time with an offset, at most 7 days away |
| `reconcile_seconds` | Seconds between two full looks: 45 unless set, 15 to 300 |
| `lease_minutes` | How long one turn may hold the lease: 60 unless set, 5 to 240. Set it above the longest turn. |
| `max_sends` | Sends in one run of the monitor: 50 unless set |

`check` and `run` refuse a pane that Rex does not list in its session, a coordinator's pane that reports another program, and a recipient whose ID or link differs.

## What is told, and when

- `run` follows `rex events` for each session, and every 45 seconds asks each worker for `program_status`. It also asks after each reconnect.
- A notice is written when a worker's own status changes to `done`, `blocked` or `error`. The first look is silent. A repeated report is one notice, also after a restart. A change while the monitor was down is told when it starts again.
- A notice holds an ID, your name for the worker, the state and the time. It holds no message, title or screen text.
- A send happens only when the coordinator's pane reports `idle` or `done`, no part of it works, its provider shows no running turn, and nobody holds the lease. The helper checks the pane twice. A turn that starts in the moment after the second check is not seen. While the coordinator is busy, the helper asks again after at most 5 seconds, or after at most `reconcile_seconds` when its provider shows a running turn.
- Each notice is part of at most one send. A failed or unclear send is not repeated: the notice stays open, and the fallback finds it.

## The private folder

| Path | Content |
|---|---|
| `inbox/`, `acks/` | One file for each notice, and one for each closed notice |
| `ledger.jsonl` | Each send: its time, its notices and its outcome |
| `states.json`, `health.json` | The last status of each worker, and the monitor's last sign of life |
| `lease.json` | The coordinator turn that is at work |
| `STOP` | Ends the monitor and refuses a new one. `stop` makes it, and `stop --clear` removes it. An empty file made by hand works too. `cleanup` keeps it when it has to leave another file behind. |
| `run.lock`, `collect.lock`, `lease.lock` | Held by the one monitor, by whoever looks at the workers, and by one claim for a moment. The system frees them when a process ends. |

## When `status` exits 1

| Shown | Do this |
|---|---|
| `monitor_running: false` | Read `stopped`. After `expired`, a new end time needs the owner's yes. After `failed` or nothing, run `check`, then `run`. |
| `unavailable` for a worker | Its pane closed, moved to another session, or gives no clear answer. Run `discover`. No notice tells you this. |
| A `false` in `event_streams` | The stream starts again by itself. The 45-second look goes on. |
| `delivery.halted` | A person has to act: sign-in, credits, an update or `max_sends`. Then stop and start the monitor. |
| `delivery.last` stays `not at rest` | The coordinator works, waits for a person, or its pane reports another program. |
| `unreadable_inbox_files` | Something else wrote into the inbox. Look at the files as untrusted data. |
| `last_attempts` with `started` and no monitor | The monitor ended during that send. Nobody knows whether it arrived. |
| `last_attempts` with `left running` | The monitor stopped while the coordinator still worked. The turn goes on. |

## Computers

| System | State |
|---|---|
| macOS | The tests pass. Collection, the check for rest, a lost event stream and a closed pane were also tried on a separate real Rex 1.0.1 server, with a stand-in for Perplexity. |
| Windows | The tests run in CI without administrator rights, with stand-ins for Rex and Perplexity. Not tried with the real programs. The helper needs `rex.exe` and `perplexity.exe` on PATH and refuses a `.cmd`. The folder's privacy is that of its parent, so keep it in your user folder. End the monitor with `stop`: Windows cannot ask it to end. |
| Linux | The tests run in CI, with stand-ins. Not tried with the real programs. |

## Limits

- Only a worker's own (root) status counts. A blocked part of a worker that itself still says `working` gives no notice.
- A program that reports no status to Rex is `none` and never gives a notice.
- One local Rex server. Panes on another host are not covered.
- A worker that changes and changes back while the event stream is down, between two looks, is not noticed.
- A sleeping computer does nothing. The first look comes within 45 seconds after it wakes.
- Closing a notice shows that someone ran `ack`. It does not show that the work was done well.
