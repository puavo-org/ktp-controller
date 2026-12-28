# Architecture

- See @README.md for project overview.

Multi-process orchestra, managed by supervisord.

`make check` runs various static checks on the source code.

`make test` uses @supervisor/puavo_os-unit-test-run.conf to run unit
tests. Execution takes less than 1min. The working directory for
unit-test-run is `workdirs/unit-test`. It contains all artifacts from
the unit test run.

`make unit-test` is an alias for `make test`.

`make integration-test` uses
@supervisor/puavo_os-integration-test-run.conf to run integration
tests. Execution takes 20-30mins. During execution, a testbot launches
and uses a browser window on the host.

`./dev-run` uses @supervisor/puavo_os-dev-run.conf to launch the
whole orchestra. It takes about 1min to get all processes up and
running. The working directory for dev-run is `workdirs/dev`. It
contains all the artifacts from the dev run.

Running the complete orchestra in production mode is not necessary and
is out of your scope. If you encounter a need to run
`/opt/ktp-controller/ktp-controller` stop and prompt the user.


# Commits

- Commit work as layered commits: each commit is one logical step, and EVERY commit must pass `make check` on its own. Verify each commit independently before moving on. Do not run `make test` on every commit, it takes too long: run it once on the finished tree.
- Always stage with explicit pathspecs (`git add <paths>`, `git commit -- <paths>`). Never use bare `git commit` or `git commit -a`. Unrelated pre-existing changes may be in the worktree.
- The pre-commit hook can pull unstaged changes into a commit. Before committing, check `git status`. If unrelated changes exist, stash them with a named stash (`git stash push -m claude-temp -- <paths>`) and restore exactly that stash afterwards.
- Never pop, drop or apply a pre-existing stash you did not create.
- Always commit finished work, unless told otherwise.
- NEVER sign commits.
- ALWAYS ensure `make check` succeeds before committing, and that `make test` succeeds once the work is finished.
- Prefer many smaller logical commits than one massive.
- NEVER use broad staging commands like `git add .` or `git add -A`.
- ALWAYS stage specific files individually by their exact path (e.g., `git add path/to/file.ts`).
- Break down changes into small, logical, atomic commits. NEVER bundle unrelated modifications.
- Before running any commit, run `git diff --cached` to double-check exactly what is staged.

## Layered commit order for multi-file features

Structure a feature that touches several files/layers as a bottom-up
sequence of commits, each a logical step toward the final solution and
each independently passing `make check`:

1. **Capability commits.** Add new capability — library/client
   functions, schema or data-model additions, new enum values, etc. —
   without changing any existing behavior yet. One new
   feature/capability per commit. Dead code (not yet called from
   anywhere) is fine at this stage.
2. **Plumbing commits.** Wire the new capability into the surrounding
   system — dispatch tables, routes, intermediate layers. Split this
   into multiple logically separated commits too, rather than one
   big plumbing commit, where the plumbing has distinct layers of its
   own.
3. **Final connecting commit.** The last step that actually makes the
   feature work end-to-end (e.g. UI wiring, flipping a flag). Since
   everything underneath is already in place, this is normally a small
   diff.
4. **Tests.** Commit test changes separately from the implementation
   they cover, preferably as their own commit(s).


# TODO workflow
- Work items live in separate files, TODOnn in TODO/NNNN.md (zero-padded to four digits), see @TODO/README.md. When asked to 'plan TODOnn', explore the code and present a plan via plan mode. Ask clarifying questions before finalizing the plan.
- After implementation, rename TODO/NNNN.md of the completed TODOnn to DONE/NNNN.md in its own commit. The commit message must accurately describe that rename.
- Plans should honestly state how much new coverage or value they add. Do not oversell.


# Conventions

- When you are trying to run `make test`, but it fails because `make
  dev-run` is already running, you can stop the `./dev-run` without
  asking me first and then retry `make test`.

## CHANGELOG & i18n
- CHANGELOG entries describe the user-visible effect (what an operator or user can now do or see), not implementation details. Use the existing Added/Changed/Fixed headers. Avoid trailing whitespace.
- Any user-facing text change must be updated in all three locales: fi, en, sv (.po files and templates).
- Timestamps are stored and transported as timezone-aware UTC. Display them in browser-local time in the WUI.

## Shell & frontend
- In shell scripts, parse JSON with `jq`, not inline python3.
- For WUI layout or CSS changes, check the result against dev-run with screenshots before committing. Make sure new elements match existing spacing and alignment, and that the footer, nav and card layout have not regressed.


# Summary instructions

When using compact, focus on:

- Recent code changes.
- Test results.
- Architecture decisions made in this session.
