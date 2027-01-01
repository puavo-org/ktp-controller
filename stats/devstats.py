"""Break an author's git history into consecutive periods of roughly equal
active-day count and report commit/line/file activity for each period.

An "active day" is a calendar day that has at least one commit. Splitting by
active days (rather than by calendar time) keeps periods comparable even
when the author's working cadence is uneven across the history.

TODO files are ignored: commits touching nothing else are not counted at all,
and TODO edits in other commits add no lines or files.

Usage example, splitting the current year into 4 periods:

    uv run python stats/devstats.py --since 2026-01-01 --periods 4
"""

import argparse
import datetime
import re
import statistics
import subprocess
from dataclasses import dataclass
from pathlib import Path

_RELEASE_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+$")

DEFAULT_EXCLUDE_DIRS = ("tests/", "alembic/", "docs/")
DEFAULT_EXCLUDE_FILES = ("uv.lock", "poetry.lock", "words.txt", "words.py")

# Git pathspec for everything but TODO files. "TODO" matches both the old
# single file and the current directory.
NON_TODO_PATHSPEC = (
    ".",
    ":(exclude)TODO.md",
    ":(exclude)TODO",
    ":(exclude)DONE",
)


@dataclass
class PeriodStats:
    start: str
    end: str
    calendar_days: int
    active_days: int
    commits: int
    test_only_commits: int
    lines_added: int
    lines_removed: int
    distinct_files: int
    file_events: int
    releases: int
    message_length_sum: int
    commits_per_active_day_stdev: float
    lines_per_active_day_stdev: float
    lines_per_commit_stdev: float
    message_length_stdev: float

    @property
    def lines_changed(self) -> int:
        return self.lines_added + self.lines_removed

    @property
    def commits_per_active_day(self) -> float:
        return self.commits / self.active_days if self.active_days else 0.0

    @property
    def lines_per_active_day(self) -> float:
        return self.lines_changed / self.active_days if self.active_days else 0.0

    @property
    def lines_per_commit(self) -> float:
        return self.lines_changed / self.commits if self.commits else 0.0

    @property
    def total_commits(self) -> int:
        return self.commits + self.test_only_commits

    @property
    def message_length_mean(self) -> float:
        return (
            self.message_length_sum / self.total_commits if self.total_commits else 0.0
        )


def _git(repo_root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def default_author(repo_root: Path) -> str:
    return _git(repo_root, "config", "user.email").strip()


def commits_by_author(repo_root: Path, author: str) -> list[tuple[str, str]]:
    """Return (sha, date) pairs for the author's non-merge commits, oldest first."""
    out = _git(
        repo_root,
        "log",
        f"--author={author}",
        "--no-merges",
        "--date=short",
        "--pretty=format:%H|%ad",
        "--reverse",
        # Without this, history simplification could drop side branch commits.
        "--full-history",
        "--",
        *NON_TODO_PATHSPEC,
    )
    pairs = (line.split("|") for line in out.splitlines())
    return [(sha, date) for sha, date in pairs]


def commit_message_lengths(repo_root: Path, author: str) -> dict[str, int]:
    """Return sha -> character length of the trimmed full commit message
    (subject and body) for the author's non-merge commits."""
    field_sep = "\x1f"
    record_sep = "\x1e"
    out = _git(
        repo_root,
        "log",
        f"--author={author}",
        "--no-merges",
        f"--pretty=format:%H{field_sep}%B{record_sep}",
    )
    lengths = {}
    for record in out.split(record_sep):
        record = record.strip("\n")
        if not record:
            continue
        sha, message = record.split(field_sep, 1)
        lengths[sha] = len(message.strip())
    return lengths


def real_release_tags(repo_root: Path) -> list[tuple[str, str]]:
    """Return (tag, date) pairs for real releases: tags of the form "vX.Y.Z",
    excluding pre-releases like "vX.Y.Zrc1" or "vX.Y.Za1"."""
    out = _git(
        repo_root,
        "for-each-ref",
        "--format=%(refname:short)|%(creatordate:short)",
        "refs/tags/v*",
    )
    tags = (line.split("|") for line in out.splitlines() if line)
    return [(name, date) for name, date in tags if _RELEASE_TAG_RE.match(name)]


def is_rename(path: str) -> bool:
    """Detect a numstat rename entry, e.g. "old.py => new.py" or the
    common-prefix form "dir/{old => new}/file.py"."""
    return " => " in path


def is_excluded(
    path: str,
    exclude_dirs: tuple[str, ...],
    exclude_files: tuple[str, ...],
) -> bool:
    if path.startswith(exclude_dirs):
        return True
    return path.rsplit("/", 1)[-1] in exclude_files


def period_stats(
    repo_root: Path,
    commits: list[tuple[str, str]],
    start: str,
    end: str,
    exclude_dirs: tuple[str, ...] = DEFAULT_EXCLUDE_DIRS,
    exclude_files: tuple[str, ...] = DEFAULT_EXCLUDE_FILES,
    batch_size: int = 200,
    releases: list[tuple[str, str]] | None = None,
    message_lengths: dict[str, int] | None = None,
) -> PeriodStats:
    release_count = sum(1 for _, date in releases or () if start <= date <= end)

    in_range = [(sha, date) for sha, date in commits if start <= date <= end]
    sha_to_date = dict(in_range)
    shas = [sha for sha, _ in in_range]
    active_day_set = {date for _, date in in_range}
    active_days = len(active_day_set)

    message_length_samples = [(message_lengths or {})[sha] for sha in shas]
    message_length_sum = sum(message_length_samples)

    relevant_commits = 0
    file_events = 0
    distinct_files: set[str] = set()
    insertions = 0
    deletions = 0
    commits_per_day = dict.fromkeys(active_day_set, 0)
    lines_per_day = dict.fromkeys(active_day_set, 0)
    lines_per_commit_samples: list[int] = []

    for i in range(0, len(shas), batch_size):
        batch = shas[i : i + batch_size]
        out = _git(
            repo_root,
            "show",
            "--numstat",
            "--pretty=format:COMMIT %H",
            *batch,
            "--",
            *NON_TODO_PATHSPEC,
        )
        cur_sha = None
        commit_touches_relevant = False
        commit_lines = 0
        for line in out.splitlines():
            if line.startswith("COMMIT "):
                if commit_touches_relevant:
                    relevant_commits += 1
                    commits_per_day[sha_to_date[cur_sha]] += 1
                    lines_per_day[sha_to_date[cur_sha]] += commit_lines
                    lines_per_commit_samples.append(commit_lines)
                cur_sha = line.removeprefix("COMMIT ")
                commit_touches_relevant = False
                commit_lines = 0
                continue
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            added, removed, path = parts
            if is_rename(path) or is_excluded(path, exclude_dirs, exclude_files):
                continue
            commit_touches_relevant = True
            file_events += 1
            distinct_files.add(path)
            if added != "-":
                insertions += int(added)
                commit_lines += int(added)
            if removed != "-":
                deletions += int(removed)
                commit_lines += int(removed)
        if commit_touches_relevant:
            relevant_commits += 1
            commits_per_day[sha_to_date[cur_sha]] += 1
            lines_per_day[sha_to_date[cur_sha]] += commit_lines
            lines_per_commit_samples.append(commit_lines)

    start_date = datetime.date.fromisoformat(start)
    end_date = datetime.date.fromisoformat(end)

    return PeriodStats(
        start=start,
        end=end,
        calendar_days=(end_date - start_date).days + 1,
        active_days=active_days,
        commits=relevant_commits,
        test_only_commits=len(shas) - relevant_commits,
        lines_added=insertions,
        lines_removed=deletions,
        distinct_files=len(distinct_files),
        file_events=file_events,
        releases=release_count,
        message_length_sum=message_length_sum,
        commits_per_active_day_stdev=(
            statistics.pstdev(commits_per_day.values()) if active_days else 0.0
        ),
        lines_per_active_day_stdev=(
            statistics.pstdev(lines_per_day.values()) if active_days else 0.0
        ),
        lines_per_commit_stdev=(
            statistics.pstdev(lines_per_commit_samples)
            if lines_per_commit_samples
            else 0.0
        ),
        message_length_stdev=(
            statistics.pstdev(message_length_samples) if message_length_samples else 0.0
        ),
    )


def split_into_periods(
    commits: list[tuple[str, str]], num_periods: int
) -> list[tuple[str, str]]:
    """Partition the commits' active days into `num_periods` consecutive,
    non-overlapping (start, end) date ranges of as-equal-as-possible size.
    Any remainder is spread across the earliest periods."""
    dates = sorted({date for _, date in commits})
    if num_periods < 1 or not dates:
        return []

    base, remainder = divmod(len(dates), num_periods)
    ranges = []
    idx = 0
    for i in range(num_periods):
        size = base + (1 if i < remainder else 0)
        if size == 0:
            continue
        chunk = dates[idx : idx + size]
        ranges.append((chunk[0], chunk[-1]))
        idx += size
    return ranges


def print_table(periods: list[PeriodStats]) -> None:
    header = (
        f"{'Period':6} {'Range':24} {'CalDays':8} {'Active':7} {'Commits':8} "
        f"{'Commits/day':16} {'Lines':8} {'Lines/day':16} {'Lines/commit':16} "
        f"{'DistinctFiles':14} {'FileEvents':11} {'TestOnly':8} {'Releases':8} "
        f"{'MsgLen':16}"
    )
    print(header)
    for i, p in enumerate(periods, start=1):
        commits_per_day = (
            f"{p.commits_per_active_day:.2f}±{p.commits_per_active_day_stdev:.2f}"
        )
        lines_per_day = (
            f"{p.lines_per_active_day:.1f}±{p.lines_per_active_day_stdev:.1f}"
        )
        lines_per_commit = f"{p.lines_per_commit:.1f}±{p.lines_per_commit_stdev:.1f}"
        message_length = f"{p.message_length_mean:.1f}±{p.message_length_stdev:.1f}"
        print(
            f"P{i:<5} {p.start}..{p.end:10} {p.calendar_days:>8} {p.active_days:>7} "
            f"{p.commits:>8} {commits_per_day:>16} "
            f"{p.lines_changed:>8} {lines_per_day:>16} "
            f"{lines_per_commit:>16} "
            f"{p.distinct_files:>14} {p.file_events:>11} {p.test_only_commits:>8} "
            f"{p.releases:>8} {message_length:>16}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Repository root (default: discovered from the current directory)",
    )
    parser.add_argument(
        "--author",
        default=None,
        help="Author email to filter commits by "
        "(default: this repo's git config user.email)",
    )
    parser.add_argument(
        "--periods",
        type=int,
        default=1,
        help="Number of consecutive, non-overlapping periods of "
        "roughly equal active-day count to split the history into "
        "(default: 1, i.e. the whole history as one period)",
    )
    parser.add_argument(
        "--since",
        default=None,
        help="Only consider commits on or after this date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--until",
        default=None,
        help="Only consider commits on or before this date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--exclude-dir",
        action="append",
        default=None,
        metavar="DIR/",
        help="Path prefix to exclude from line/file stats, trailing slash "
        f"included (repeatable; default: {', '.join(DEFAULT_EXCLUDE_DIRS)})",
    )
    parser.add_argument(
        "--exclude-file",
        action="append",
        default=None,
        metavar="NAME",
        help="Basename to exclude from line/file stats "
        f"(repeatable; default: {', '.join(DEFAULT_EXCLUDE_FILES)})",
    )
    args = parser.parse_args()

    repo_root = args.repo_root or Path(
        _git(Path(), "rev-parse", "--show-toplevel").strip()
    )
    author = args.author or default_author(repo_root)
    exclude_dirs = tuple(args.exclude_dir) if args.exclude_dir else DEFAULT_EXCLUDE_DIRS
    exclude_files = (
        tuple(args.exclude_file) if args.exclude_file else DEFAULT_EXCLUDE_FILES
    )

    commits = commits_by_author(repo_root, author)
    if args.since:
        commits = [(sha, d) for sha, d in commits if d >= args.since]
    if args.until:
        commits = [(sha, d) for sha, d in commits if d <= args.until]

    releases = real_release_tags(repo_root)
    message_lengths = commit_message_lengths(repo_root, author)

    ranges = split_into_periods(commits, args.periods)
    periods = [
        period_stats(
            repo_root,
            commits,
            start,
            end,
            exclude_dirs,
            exclude_files,
            releases=releases,
            message_lengths=message_lengths,
        )
        for start, end in ranges
    ]
    print_table(periods)


if __name__ == "__main__":
    main()
