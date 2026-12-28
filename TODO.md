# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO79

## TODO77

A background job must not start while KTP Controller is being shut
down. `shutdown-wait --when-reliably-idle` (`aux/launcher`) checks
idleness once and only then shuts down, so the agent can start a job,
for example an Abitti2 installation, in between.

## TODO78

Agent must not be idle while an Abitti2 installation is waiting to be
recovered. It is now non-idle only while an installation or a recovery
attempt is running (`abitti2_install.is_in_progress()`), so it can be
idle between failed attempts, although the state file still exists and
Abitti2 may be broken. Note that a recovery which never succeeds would
then keep the agent non-idle until someone fixes it.
