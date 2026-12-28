# TODOs

Each item is a file of its own: `TODO/NNNN.md` for TODOnn, starting
with the heading `# TODOnn`. `NNNN` is the id padded with leading zeros
to four digits, e.g. TODO77 is in `TODO/0077.md`.

Ids are unique and incrementing. A new item gets the highest id found
in `TODO/` and `DONE/` plus one.

`make todo` creates a new item: it opens the next one in `$EDITOR` and
commits it. Nothing is created if only the title is left.

When an item is done, rename its file to `DONE/NNNN.md`.
