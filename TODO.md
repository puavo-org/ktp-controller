# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO62


## TODO61

Implement `Agent.is_idle()`. It's value must be included in the status
report (`ktp_controller/schema.py`) like so: `ktp_controller.is_idle:
bool`.

Status report version must be bumped up to v4.

### When Agent is idle?

When all the following are true:

- The last status report is not `None`.
- Auto control mode is enabled.
- There are no locked scheduled exam packages.
- All answers files from the previous exam package are uploaded (i.e. the answers dir is archived).
- More than 8h until the next exam package's `scheduled_lock_time`.
