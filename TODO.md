# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO65


## TODO62

WUI: Show `ktp_controller.is_idle` (added in status report v4) on the
landing page's controller info card.

- `ktp_controller/wui/landing/schemas.py`: add `is_idle` to
  `ControllerInfo`.
- `ktp_controller/wui/landing/routes.py`: `_get_controller_info()` must
  read it from the status report dict (`ktp_controller_report["is_idle"]`).
- `ktp_controller/wui/landing/templates/landing_index.html.j2`: display
  it next to the existing auto-control-mode indicator.


## TODO63

Add an `--if-reliably-idle` option to the `shutdown-wait` command in `aux/launcher`.

- Before shutting down, wait for a status report from a websocket.

- If the status report contains no errors and the KTP Controller is
  idle (`errors == [] and ktp_controller.is_idle`), exit with code 0.

- Otherwise exit with code 2.

- Wait for the status report at most 30secs (configurable with `--timeout` option).


## TODO64

Add `--format=json` option to CLI command `status`. The current format
is `pretty` and shall be kept as the default. With `--format=json`, the
status report shall dumped to stdout as indented JSON without any
modifications (no agofying timestamps).
