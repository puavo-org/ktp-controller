# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO64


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

Add an `--if-idle` option to the `shutdown-wait` command in `aux/launcher`.

- Before shutting down, check the controller's current
  `ktp_controller.is_idle` status (status report v4, see TODO61's
  `Agent.is_idle()`).
- If not idle (or the status can't be determined), exit with code 2
  without initiating shutdown.
- If idle, shut down as `shutdown-wait` does (`supervisorctl maintail
  -f` + `wait -f`), and exit with code 0.
- Querying `is_idle` from the launcher likely needs a new lightweight
  way to read it, e.g. a dedicated `ktp-controller-cli` command, or
  reusing `ktp_controller.api.client.get_last_status_report()`
  (`ktp_controller/api/client.py`) and reading
  `report["ktp_controller"]["is_idle"]`.
