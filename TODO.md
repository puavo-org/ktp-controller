# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO75

## TODO74

The last version of TUI was removed in commit 89a3bac71fefd02564848d1f06ad729e6aaef70a

But now I want it back, in a bit different shape.

Now that Web UI server invigilators, TUI can concentrate solely on
super admins (admins who have full access to the host running KTP
Controller).

TUI will be developed in steps. Future extensions/enhancements are
certain.

In this first step, I want to have two screens:

1: Main screen, which displays controls/actions. In this first step,
   there shall be three actions: rescue, create background job and
   cancel background job. The list of currently active background jobs
   must be displayed, which some relevant data per job (start time,
   state, finish status). Finished jobs must disappear from the list
   after 2mins.
   
Resuce must pop up a confirmation modal which displays warnings and
defaults to not proceed.

Create background job must also pop up a modal which presents input
form for the background job.

Cancel buttons must displayed on the background job view, on every job
line.

2: Event screen, which displays the running event log. It must be
   scrollable. When scrolled to the bottom, it must follow the events,
   but when scrolled off the last event, the scroll region must jump
   to the last event if an event is received.

Both screens must have same set of keyboard shortcuts: q to quit, m to
main screen, e to event screen.

