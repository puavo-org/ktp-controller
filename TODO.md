# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO68

## TODO67

Web UI: add `ktpc_user_role` info to all sessions. It defaults to
`"invigilator"` unless it's passed in `X-Koejakaja-Token`.

Remove `user` and `user_role` from the database
(ktp_controller/api/models.py) and from the orm models.
