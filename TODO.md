# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO74


## TODO73

Add new scheduled task: "install-abitti2"

It accepts on argument, version, which is either "latest" or Abitti2
version number.

It uses `ktp` command to update Abitti2. If `ktp`
command is not available, then task must end up in error and include a
description of the error condition in the error message.

If version is "latest", then it must install the latest available
version (use `ktp versions --json` to return the version list).

Otherwise it must available versions.

Install procedure is:

```
ktp stop -y
ktp install -y VERSION
ktp start -y
```

If installation fails, it must install the old version, i.e. the
version which was installed before install was tried.

If Abitti2 is running before it's stopped, then it must left running
at all costs afterwards.

Closes #89
