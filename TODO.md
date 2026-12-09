# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO70

## TODO69

Let `ktpc_user_id` flow from `X-Koejakaja-Token` to session data (as
`user_id`). If the header does not exist, `user_id` saved in the
session data must be `None`. Web UI does not do anything with it yet.
