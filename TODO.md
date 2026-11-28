# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO63


## TODO62

WUI: Show `ktp_controller.is_idle` (added in status report v4) on the
landing page's controller info card.

- `ktp_controller/wui/landing/schemas.py`: add `is_idle` to
  `ControllerInfo`.
- `ktp_controller/wui/landing/routes.py`: `_get_controller_info()` must
  read it from the status report dict (`ktp_controller_report["is_idle"]`).
- `ktp_controller/wui/landing/templates/landing_index.html.j2`: display
  it next to the existing auto-control-mode indicator.
