# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO71

## TODO70

Agent: Generic disk usage monitor and emergency cleanups.

Disk space in DATADIR and WORKDIR is critical resource which can and
must be managed by KTP Controller.

`get_disk_usage_stats()` in `ktp_controller/os.py` can be used to
gather information about the current disk usage.

Add a background task, disk space manager, which monitors the disk
usage and triggers emergency cleanup if the usage goes above the
threshold (say available disk space less than 1G).

Emergency cleanup would be:

 - `cleanup_rotated_logs()`
 - `cleanup_old_exam_files(mtime_older_than=14)`
 - delete every other archived non-final answer file
 
