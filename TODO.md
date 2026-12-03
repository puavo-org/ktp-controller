# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO66


## TODO65

Implement the `rescue` CLI command (blank stub already added in commit
`a5283ad`, `_command_rescue` in `ktp_controller/cli/main.py`).

Purpose: a "break glass" emergency command for when KTP Controller is
misbehaving, possibly due to invalid scheduling data. Saves current
answers, sends them to Exam-O-Matic, then resets everything.

Sequence:

0. Prompt for confirmation (plain interactive `input()`, no `--yes`
   bypass — this is a rare, hands-on-keyboard command).
1. Stop all supervised processes (`supervisorctl stop all`, NOT
   `shutdown` — must leave supervisord itself running).
2. If the current scheduled exam package's state is "running",
   "stopping" or "stopped": download its answers file from Abitti2 as
   final, the same way the agent does.
3. Set the current scheduled exam package's `state` to the literal
   string `"aborted"`, `aborted_at` to now, and `current = False` —
   mirroring how "archived" clears `current` today.
4. Send the downloaded answers file to Exam-O-Matic, the same way the
   agent does.
5. Reset Abitti2 (`ktp_controller.abitti2.client.reset()`).
6. Delete ALL cached exam files/packages unconditionally (a full wipe,
   not the existing age-based `files.cleanup_files()`).
7. `loginctl terminate-user <getpass.getuser()>` — log out
   KTP Controller's own desktop session (it runs as the logged-in
   user, not a separate service account).

Key design point: step 1 stops the API process too, so steps 2-6 must
NOT go through `ktp_controller.api.client`/the agent's websocket
protocol (both are down by then). Instead, call the same underlying
library functions the agent/API use internally, directly, from a new
`ktp_controller/cli/rescue.py` module:

- `ktp_controller.agent.answers.download_answers_file()` /
  `.upload_answers_file()` (already plain importable functions, not
  tied to a running Agent instance).
- `ktp_controller.abitti2.client.reset()`.
- Direct SQLAlchemy access for the state change: new
  `abort_current_exam_package(db, db_exam_package)` in
  `ktp_controller/api/exam/routes.py` (not a route — no existing
  `_VALID_TRANSITIONS` path reaches "aborted" from
  running/stopping/stopped, and the HTTP endpoint isn't usable here
  anyway since the API is down). Add it to that file's `__all__`.
- New `ktp_controller.files.delete_exam_files()` for the
  unconditional wipe of exam files (dead code until wired in).
- New `ktp_controller.files.delete_exam_package_files()` for the
  unconditional wipe of exam package files (dead code until wired in).
- `from ktp_controller import SETTINGS` for `db_path` / examomatic
  creds — already populated correctly since the CLI shares the same
  CWD/workdir as agent+api.

Process control needs `aux/launcher` to export
`_KTPC_SUPERVISOR_CONF="$RUNCONF"` (right after the run-mode
`case` block sets `RUNCONF`) so the CLI knows which `-c <conf>` to
pass to `supervisorctl` — today `RUNCONF` is computed but never
exposed to the generic `ktp-controller-cli "$COMMAND" "$@"` fallback
that already handles `rescue`. Follows the `_KTPC_PROD_MODE` precedent
(raw env var, not a pydantic `Settings` field).

`cli/main.py`'s `_dispatch_command` must special-case `rescue` to skip
the generic `websockets.connect(ui_websock_url)` wrapper entirely
(rescue kills the API mid-flight itself, so it must never depend on,
or risk crashing on close of, that connection).

Suggested commit order (capability → plumbing → connecting → tests):
1. `files.py`: `delete_all_cached_files()` (dead code).
2. `api/exam/routes.py`: `abort_current_exam_package()` (dead code).
3. `aux/launcher`: export `_KTPC_SUPERVISOR_CONF`.
4. New `cli/rescue.py` with `run()` (not yet called anywhere).
5. `cli/main.py`: wire `_command_rescue` to `rescue.run()` + the
   `rescue` dispatch special-case.
6. Tests, as their own commit(s).

Tests (all mocking OS/network/DB boundaries, no real
supervisord/Abitti2/Exam-O-Matic, never run `make integration-test`):
- `delete_exam_files()` removes fresh AND `.archived`-marked
  files alike.
- `delete_exam_package_files()` removes fresh AND `.archived`-marked
  files alike.
- `abort_current_exam_package()` sets state/aborted_at/current
  correctly, using the existing `testdb`/`db_engine` fixtures.
- `rescue.run()`: declining the prompt does nothing; confirming runs
  stop-all → (conditionally) download → abort → upload → reset → wipe
  → `loginctl terminate-user` in order; download/upload are skipped
  when state is `None`/"ready"/"archived". (`loginctl terminate-user`
  must be called only in prod mode: `ktp_controller.is_prod_mode()`,
  otherwise the test run would be killed too).
- `_dispatch_command` with `COMMAND="rescue"` never calls
  `websockets.connect`.

Open risks, flagged not solved:
- `loginctl terminate-user` on one's own session is assumed to need no
  new sudo/polkit privilege on the target Puavo OS image — unverified.
- No live Abitti2 answer-count pre-check before downloading (the agent
  normally requires one to avoid an unbounded hang) — deliberately
  skipped since the download call already has a 200s timeout + one
  retry, bounding the worst case to ~7 minutes, acceptable for a rare
  manual command.
- Requires `_KTPC_SUPERVISOR_CONF` to be set (i.e. invoked
  via `aux/launcher`) — should raise a clear error if run bare via
  `ktp-controller-cli rescue` without it.
