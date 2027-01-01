# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [UNRELEASED]

### Added

- TUI:

    - `ktp-controller tui` opens a terminal user interface for super
      admins. The main screen shows the same status information as the
      front page of the Web UI: the controller, Abitti2, the host system
      and the current and next exam packages. The jobs screen creates,
      lists and cancels background jobs, and the event screen shows the
      event log. The keys are `m` for the main screen, `e` for events,
      `j` for background jobs and `q` to quit. The status is updated as
      soon as it changes. When the connection to KTP Controller is lost,
      the screens are cleared until it is back. The local time of the
      host is shown at the right end of the footer, and updated every
      five seconds, at :00, :05, :10 and so on.

    - The main screen tells below the cards how many seconds ago the
      shown status was received. The times on the screen are redrawn
      along with the clock in the footer, every five seconds.

    - Underlined values on the main screen can be switched to their
      other text by clicking them, or with Enter or Space after moving
      to them with Tab: the host system version to the image name, and
      times to how long ago or how soon they are. Click again to switch
      back.

    - A light theme is used in a terminal with a light background. The
      background is checked when the TUI starts. The `TEXTUAL_THEME`
      environment variable chooses the theme instead.

    - Auto control can be enabled and disabled with a switch on the main
      screen. Disabling asks for a confirmation first. The switch shows
      what the agent has last reported, and it cannot be used when there
      has been no report for 35 seconds. The switch is orange when off
      and green when on.

    - When auto control is disabled, a button beside the state of the
      current exam package prepares, starts, stops or archives it.
      Stopping asks for a confirmation first. A refused or failed
      command is told about.

    - A background job is run when KTP Controller is idle, optionally
      not before a given time. There can be only one pending or running
      job of each type, and only a pending one can be cancelled.

    - The `install-abitti2` job updates Abitti2 to the latest or a given
      version. If the installation fails, the previous version is
      installed back. Note that installing destroys all data of the
      Abitti2 server, including exam answers. While Abitti2 is being
      installed or recovered, the agent does not try to connect to it,
      so the log does not fill up with connection errors.

- API:

    - Keep a 30-day event log of commands, their results and background
      jobs. It can be read with `/api/v1/event/list_events`. It also
      tells when the recovery of an interrupted or failed Abitti2
      installation starts, fails and succeeds.

### Changed

- Web UI and TUI:

    - A card's title is marked whenever something on the card is. Auto
      control being off is now such a warning, and the Controller info
      title is also marked right after KTP Controller has started. In
      the Web UI the navigation bar shows these warnings too, and the
      Host system title follows the host's uptime without a page load.

- Web UI:

    - The front page card "Upcoming exam package" is now titled "Next
      exam package".

    - The front page tells in words, too, whether auto control is on or
      off.

- CLI:

    - `rescue` now removes the current and next exam packages from KTP
      Controller, instead of only aborting the current one. Those which
      Exam-O-Matic still schedules come back when exams are next
      refreshed.

    - The testing command `crash_agent` is no longer listed or accepted
      in production mode. This only tidies up the CLI: the command has
      never worked in production, as the agent refuses it outside
      testbed mode.

- KTP Controller is not idle while a background job is running or an
  interrupted or failed Abitti2 installation has not been recovered yet,
  so `shutdown-wait --when-reliably-idle` refuses to shut it down then.
  While the recovery is waiting to be tried again, the status report
  lists an error saying that Abitti2 may be broken.

- While the launcher is shutting KTP Controller down, no background job
  or Abitti2 installation recovery is started.
  `shutdown-wait --when-reliably-idle` refuses to shut down, with exit
  code 2, if one is already running.

- Status report v5, which Exam-O-Matic has to accept:
  `ktp_controller.next_exam_packages` lists all exam packages which
  follow the current one, also unlocked ones, and also when there is no
  current one. Exam packages tell whether they are `locked`, and their
  `scheduled_lock_time` can be null.

- A command sent while the agent is not connected now fails at once with
  "Agent is not connected", instead of being silently lost and leaving
  the CLI waiting.

### Removed

- CLI:

    - `change_student_access_code`. Change the code in the Web UI
      instead.

    - `enable_auto_control` and `disable_auto_control`. Use the switch
      on the main screen of the TUI (`ktp-controller tui`) instead.

    - `prepare_current_exam_package`, `start_current_exam_package`,
      `stop_current_exam_package` and `archive_current_exam_package`.
      Use the button beside the state of the current exam package on the
      main screen of the TUI instead.

### Fixed

- Web UI:

    - The Controller info, Abitti2 and Host system cards on the front
      page, including the auto control switch, follow changes without a
      page load, like the exam package cards.

    - A warning about the host's uptime no longer marks the free disk
      space as well.

    - The host system's start time on the front page was too late by the
      age of the latest status report, so it changed from one page load
      to another.

- Launcher:

    - `shutdown-wait --wait-timeout` accepts decimals, such as `0.5`,
      also in locales which use a decimal comma.

- KTP Controller was never idle while there was a next exam package,
  even one locking more than 8 hours later. Background jobs waiting for
  idleness were not run, and `shutdown-wait --when-reliably-idle` did
  not shut down.

## [0.11.0] - 2026-12-17

### Added

- [Status report v4](docs/status_report.md):

    - Add `ktp_controller.is_idle`, telling whether KTP Controller is
      currently idle: the agent has been running for at least 30min,
      the report itself is fresh (<30s old) and built without errors,
      auto control is enabled, there are no locked exam packages or
      unarchived answers files, and no exam package is scheduled to
      lock within the next 8 hours.

    - Add `errors`/`warnings` fields, surfacing agent-side failures
      while building the report (e.g. failing to read the supervisor
      passphrase/domain/Abitti2 version/certificate, or to determine
      locked exam packages, stats or idleness) instead of silently
      omitting the affected data.

- Web UI:

    - Show "Idle" (Yes/No) next to "Auto control" in the landing
      page's Controller info card.

- CLI:

    - Add `--format=json` option to the `status` command, printing the
      raw status report as JSON instead of the pretty-printed summary.

    - Add a `--timeout` option (default 30s) to the `status` command.

    - Add a `rescue` command — a break-glass emergency operation that
      stops KTP Controller, saves the current exam package's answers
      to Exam-O-Matic, aborts the exam package, resets Abitti2, wipes
      all cached exam and exam package files, and shuts KTP Controller
      down. It requires typing `RESCUE` to confirm and, once
      confirmed, ignores Ctrl+C.

- Launcher (`aux/launcher`): add a `--when-reliably-idle` option to
  `shutdown-wait`. Before shutting down, it waits (`--status-timeout`,
  default 30s) for a fresh status report and refuses to shut down
  (exit code 2) unless it arrived with no errors and
  `ktp_controller.is_idle` is true. If `--wait-timeout` is given, it
  waits the given amount of seconds for supervisord to stop, instead
  of forever. If timeout is reached, exits with code 3.

### Changed

- CLI:

    - `status` now always waits for a fresh status report pushed over
      the websocket, instead of possibly showing a stale cached one.

    - Print error/processing messages to stderr instead of stdout.

    - Improve the error message shown when connecting to the API is
      refused.

- When archiving answers files after a final answers file upload,
  tolerate answers files that are already archived, not only on
  re-upload.

- Web UI:

    - Allow an invigilator to end a disconnected student's exam from
      the student list (previously the "End exam" button stayed
      disabled for a disconnected student, same as for any other
      flagged problem besides being idle). Abitti2 now accepts ending
      a disconnected student's exam session individually, where it
      used to reject it.

    - Clarify the confirmation text shown when changing the student
      access code, making clear that only new exam joins require the
      new code and that students already taking an exam are
      unaffected.

- Updated dependencies.

### Fixed

- The Web UI is now reachable via the host's own Puavo fqdn over an
  nginx TLS reverse proxy regardless of the configured ERS mode.
  Previously, that reverse proxy was only ever set up as a side effect
  of naksu2monitor managing the exam network, so a host configured in
  `abitti2server_examnet_unmanaged` ERS mode had no TLS reverse proxy
  to the WUI at all.


## [0.10.5] - 2026-12-04

### Changed

- Significantly reduce networking-related log verbosity to shrink log
  file sizes.


## [0.10.4] - 2026-11-28

### Fixed

- Fixed datetime normalization issue which has caused non-UTC exam
  schedule timestamps to be interpreted as UTC timestamps.

  Related to https://github.com/opinsys/koejakaja/issues/85


## [0.10.3] - 2026-11-26

### Fixed

- Resolved an issue which has caused:

  1. `~/ktp-jako` to contain broken symlinks

  2. exam files, exam packages and answers files to get stored into
     `~/.puavo/puavo-ers/ktp-controller`

  The issue was a regression introduced in `v0.8.0`.

  Before `v0.8.0`, and again from this release on, exam files, exam
  packages and answers files are located at
  `~/.local/share/ktp-controller`.


## [0.10.2] - 2026-11-25

### Fixed

- Resolved an issue where downloading large answers files (several
  GiB) from Abitti2 caused vicious cycle of exhausting the task
  handling -> causing KTP Controller to restart -> retry the download.

- Avoid polluting the log with spurious **false** cleanup failures.


## [0.10.1] - 2026-11-24

### Fixed

- Web UI:

    - Session cookie name now includes the controller instance's host
      id, so a browser can hold simultaneous sessions open to
      *different* KTP Controller instances at once.

    - Student list items are now sorted case-insensitively, instead of
      uppercase letters sorting before lowercase ones.

    - Stopped crashing when an Abitti2 student's `lastAccessedMedia`
      value isn't an integer.

- Networking: stopped setting up firewalling (and crashing) when
  `ipset` is not available on the host.


## [0.10.0] - 2026-11-22

### Added

- Web UI:

    - Show the next upcoming scheduled exam package on the landing
      page (scheduled start/end time with a live countdown), in
      addition to the current one.

    - Show the current exam's scheduled end time and the next exam's
      scheduled start time in the shared page footer, updating live.

    - Invigilator view: show the configured Wi-Fi SSID and passphrase
      in a new collapsible sidebar on the student access code
      page. The passphrase renders masked by default, with a reveal
      toggle (new `wui_wifi_ssid`/`wui_wifi_passphrase` settings).

    - Highlight the current page's link in the top nav bar.

- Networking:

    - Also resolve `koe.abitti.net` using the host's own default
      nameservers, in addition to the hardcoded server list, so a
      non-standard network environment on the controller host itself
      still resolves it.

    - Allow LAN clients limited internet access during an exam,
      restricted to a configurable allowlist of WAN domains (new
      `networking_allowed_wan_domains` setting, defaulting to domains
      needed for Windows/ChromeOS network connectivity checks and
      Abitti2 update/attestation services). Resolved IPs are tracked
      in an ipset and only matching LAN->WAN traffic is
      forwarded/NATed; everything else is dropped and logged. All IPv6
      forwarding from the LAN interface is dropped.

      The default set of allowed WAN domains is:
        - dns.msftncsi.com
        - www.msftncsi.com
        - www.msftconnecttest.com
        - ipv6.msftconnecttest.com
        - endpoint.security.microsoft.com
        - smartscreen-prod.microsoft.com
        - smartscreen.microsoft.com
        - wdcp.microsoft.com
        - wdcpalt.microsoft.com
        - wd.microsoft.com
        - ctldl.windowsupdate.com
        - crl.microsoft.com
        - chromeos-staging.abitti.fi
        - chromeos.abitti.fi
        - register.appattest.apple.com
        - m.google.com
        - chromeos-ca.gstatic.com
        - clients3.google.com
        - www.googleapis.com

### Changed

- Updated dependencies.

- Networking:

    - Puavo device FQDN nginx servers now present
      `hostorgcabundle.pem`, letting organisation-agnostic
      Exam-O-Matic verify the peer certificate with just the root CA
      certificate.

    - Local domain DNS responses now use a 7200s TTL.

- Web UI:

    - Shorter date/time display format.

    - The "scheduled start" time (once the exam has started) and the
      student "last changed at" timestamp are now shown in the
      browser's local timezone instead of the static server-rendered
      value.

    - The shared footer is now pinned to the bottom of the viewport.

### Fixed

- Web UI:

    - Student "last changed at" and exam-finished timestamps (derived
      from Abitti2 raw stats) are now parsed as UTC instead of the
      server's local system timezone, like every other timestamp in
      the system.

    - Fixed several narrow-viewport layout bugs: the top nav
      overflowed the page instead of wrapping, the landing page's card
      grid overflowed its container, and card tooltips rendered as a
      barely-visible sliver instead of the full bubble.


## [0.9.0] - 2026-11-14

### Added

- Web UI:

    - Display student state counts also on the landing page.

    - Display the Abitti2 server name on the landing page.

    - Show the Abitti2 TLS certificate's expiry date on the landing
      page, with a "N days/hours left" caption, an exact-time tooltip,
      and a warning highlight once it is close (< 16 days) to expiring.

    - Display host system information on the landing page (Host system
      card).

    - Highlight landing page cards, and the nav bar's "Exam
      server" icon, whenever their status needs attention; the nav bar
      icon updates live, without a page reload.

    - Display "Page refreshed N seconds ago" on every page. It tells
      the last time the browser received any data from the backend.

    - Allow requests originating from Exam-O-Matic via HTTPS.

    - Maximum inactive session time increased from 30min to 4h.

    - Invigilator view: the student access code now renders masked by
      default, with a toggle button to reveal/hide it. The choice is
      preserved across the view's periodic live updates.

    - Display current exam package information on the landing page.

- CLI: add `shutdown-wait` subcommand to the command line
  interface. It shuts KTP Controller down and waits until all
  processes have terminated.

- [Status report v3](docs/status_report.md):

    - Add `os.puavo_os_image_name` and `os.puavo_os_image_release`
      fields, read from `/etc/puavo-image/name` and
      `/etc/puavo-image/release`.

    - Add an `abitti2.cert` field with the Abitti2 TLS certificate's
      domains and expiry time.

### Changed

- Agent: shorten the student access code automatic-change cooldown
  from 60s to 20s.

- Updated all dependencies.

### Removed

- CLI: remove `tui` and `wui` subcommands from the command line interface.

### Fixed

- API: abort scheduled exam packages that never got prepared and are
  already past their schedule, instead of leaving them stuck as the
  current package forever.

- Web UI:

    - Htmx-triggered logins (e.g. from the background status poll) now
      redirect back to the page the browser was actually showing,
      instead of to the polling endpoint itself.

    - Security: validate the `next` redirect parameter on the Web UI
      login page, closing an open-redirect vulnerability.

    - Security: validate the `Origin` header (against `Host`) on the
      Web UI's live-updates WebSocket, as defense-in-depth against
      cross-site WebSocket hijacking.

    - Security: validate that a reverse-proxy-supplied
      `X-Forwarded-Prefix` actually belongs to this KTP Controller
      instance (matching its own id), instead of accepting any
      `/remote/<id>` prefix.

- Agent: fix student access code change detection getting confused
  when Abitti2's security code is reset back to its default between
  exam packages (e.g. on exam package archival): a stale,
  no-longer-current code reported by a previous change request could
  be mistaken for a real change and overwrite Agent's correct, freshly
  received code.

## [0.8.1] - 2026-10-27

### Fixed

- Re-establish connection to Abitti2 after Abitti2 restarts with
  updated connection details (new domain name and/or supervisor
  passphrase).


## [0.8.0] - 2026-10-25

### Added

- New web-based invigilator view (WUI): a browser UI for monitoring
  and controlling students and exam sessions.

  - The student list refreshes itself automatically as exam status
    changes; no manual reload needed. Students can be searched and
    filtered by name or birthday.

  - Students can be grouped by exam, with collapsible per-exam
    sections and both per-exam and overall state counters.

  - Invigilators can end a student's exam, allow or disallow browser
    use during the exam, allow a student to replay exam audio again,
    and view or change a student's access code.

  - If the live connection drops, the page shows a "connection lost"
    notice and recovers automatically, including after a server
    restart or an expired login session.

  - Available in Finnish, Swedish and English, selectable from a
    dropdown.

  - Can be exposed over HTTPS on the Abitti2 domain (port 8443 by
    default, configurable via `wui_tls_port`) through an automatically
    configured nginx reverse proxy, in addition to
    http://localhost:9999.

  - When running in Puavo OS, the WUI HTTPS reverse proxy also
    serves the Puavo host's own fully qualified domain name (using the
    host's own certificate from `/etc/puavo/certs`), in addition to the
    Abitti2 domain.

### Fixed

- The `~/ktp-jako` user-friendly data directory links are now
  recreated on every fresh start and use relative symlinks, fixing
  links that could go stale or point outside the data directory.

- An empty `logs/` directory under `~/.puavo/puavo-ers/ktp-controller`
  is cleaned up, and is not created anymore in production, now that
  all logs are sent to syslog there.

- Fixed rare data-corruption and crash-safety bugs in internal atomic
  file writing/copying (used for exam files, answers files, logs and
  more): two processes writing the same file at the same time could
  corrupt each other's output or crash, and a crash right after a
  write could leave the file empty, stale or missing even though the
  write had already "succeeded".

- Does not let the file size of the local database
  `~/.puavo/puavo-ers/ktp-controller/ktp_controller.sqlite` grow
  uncontrollably anymore (by running `VACUUM`).

### Changed

- Updated all dependencies.


## [0.7.4] - 2026-10-06

### Changed

- Ignore Abitti2 exam-ending failures for disconnected students when
  stopping an exam package. This allows stopping exam packages which
  have only disconnected students left.


## [0.7.3] - 2026-10-01

### Added

- Naksu2/Abitti2 log cleanups:

  1. If downloading answers from Abitti2 times out (200s currently),
     delete all rotated Naksu2/Abitti2 log files and retry downloading
     once. Abitti2 seems to include **all** existing log files into
     the answers file, which bloats the answers file unnecessarily and
     in some cases (high log volume setups) makes Abitti2 unable to
     respond to download requests in a timely manner.

  2. Delete all rotated Naksu2/Abitti2 logs also when preparing a new
     exam package. Naksu2/Abitti2 logs of old, already archived, exam
     packages are not interesting and are just dead weight.


## [0.7.2] - 2026-10-01 [YANKED]

Yanked because of a buggy logging statement noticed right after the release.


## [0.7.1] - 2026-09-14

### Fixed

- Do not try to stop already finished student sessions. This fixes an
  issue where Abitti2 responds, in some unspecified situations,
  constantly with 409 error for such already finished sessions. Any
  error in student session stopping still prevents stopping the exam
  package; this fix just avoids getting an error for already finished
  sessions.


## [0.7.0] - 2026-09-07

### Added

- In Puavo OS, `/opt/ktp-controller/ktp-controller bash` subcommand is back!

- Add support for Puavo OS Trixie.

- Add rate limit to student access code changes: now it can be changed
  at most once per minute.

### Changed

- Modify DNS and DHCP server configuration to increase compatibility
  with all different Abitti2 clients.

- Minimize AAAA DNS request delays by responding immediately with
  invalid answer to all AAAA requests on koe.abitti.net.

- Student session ending is now more robust: when it's time to kick
  out students, we try to kick them all out first, ignoring errors,
  and handle all errors in conjunction afterwards. Which means that
  one misbehaving or non-existent student session won't prevent
  kicking out rest of the students.


## [0.6.0] - 2026-08-09

### Added

- A new no-op endpoint (GET /api/v1/system/echo) which is safe to be
  called anytime. Can be used for testing purposes.

- Periodic cleanup of:

  - cached raw scheduling info requests: raw scheduling info requests
    received from Exam-O-Matic are now retained only for 14
    days. Previously, they were stored for an eternity. An eternity is
    a a long time and bloats the database unnecessarily. 14 days is a
    good compromise and is inline with local data retention in
    general.

  - log files older than 14 days (last modified more than 14 days
    ago).

  - cached exam files older than 30 days (last modified more than 30
    days ago). Last modified timestamps of cached exam files are also
    updated when KTP Controller would download them (cache-hit).

  - all empty directories below `~/.local/share/ktp-controller`.

  - all archived dirs, not just archived exam package dirs.

### Changed

- In Puavo OS, all logs are sent to syslog.

- Archived exam packages and archived answers are NOT included in
  status reports (in `cached_files`) anymore.

- Removed redundant internal HTTP requests and started to cache
  Abitti2 server version.

- All dependencies have been updated.

- Upload answers files to Exam-O-Matic in newest-answers-first order.

- Non-uploaded intermediate (non-final) answers files are just
  archived and not uploaded after the final answers file is uploaded
  to Exam-O-Matic successfully. However, all intermediate answers
  files are still retained locally for two weeks.


### Fixed

- Abitti2: use `POST /api/end-student-exam` instead of deprecated
  `POST /api/end-student-session`.

- Periodic cleanup of archived exam package files.

- Loggers are now named after their module (`__name__`) instead of the
  source file path (`__file__`), producing readable logger names.

- Manual exam package commands (prepare/start/stop/archive) now report
  `ok` instead of always reporting `ok_no_change`, even when they did
  change the state of the current exam package.

### Removed

- Orphan answers files (answers of manually started exams) are not
  saved anymore.


## [0.5.7] - 2026-06-03

### Fixed

- KTP Controller Agent is restarted and fully re-initialized if any of
  it's websocket maintenance task aborts unexpectedly.

- Ensure answers files are always uploaded in ascending timestamp
  order, i.e. oldest first.

- Final answers are downloaded from Abitti2 just once.

### Changed

- Answers file uploading is now completely independent task. Any
  failure in the final answers file upload does not prevent the next
  scheduled exam package to start anymore.

- Status reports are sent to Exam-O-Matic at most once per 30 secs.


## [0.5.6] - 2026-05-12

### Fixed

- Fixed Github build environment again.


## [0.5.5] - 2026-05-12

### Fixed

- Fixed Github build environment.


## [0.5.4] - 2026-05-12

### Fixed

- Now, build bundle files include all necessary libraries for running
  with Python 3.11.2. Previously, bundle file was built targeting
  3.11.14, which caused some of the required libs (at least
  async_timeout) to be missing from the bundle.


## [0.5.3] - 2026-05-11

### Fixed

- Version number in an internal version file.


## [0.5.2] - 2026-05-11

### Fixed

- Fixed the handling of task cancellations. Now various asynchronous
  tasks conducted by the Agent component of KTP Controller do not just
  silently stop. Should a task get cancelled unexpectedly, for what
  ever reason (network, explosion, aliens, etc.), a message is logged
  and necessary actions are taken to return to normal operation.


## [0.5.1] - 2026-05-06

### Fixed

- Periodic exam refresh task is now kept alive (and errors logged), no
  matter what happens during exam refresh.


## [0.5.0] - 2026-05-04

### Added

- All Abitti2-related code and functionality imported from Puavo OS.

### Changed

- All dependencies have been updated.


## [0.4.7] - 2026-06-03

## Fixed

- KTP Controller Agent is restarted and fully re-initialized if any of
  it's websocket maintenance task aborts unexpectedly.


## [0.4.6] - 2026-05-25

## Fixed

- Ensure answers files are always uploaded in ascending timestamp
  order, i.e. oldest first.


## [0.4.5] - 2026-05-24

### Changed

- Answers file uploading is now completely independent task. Any
  failure in the final answers file upload does not prevent the next
  scheduled exam package to start anymore.

- Status reports are sent to Exam-O-Matic at most once per 30 secs.

## Fixed

- Final answers are downloaded from Abitti2 just once.


## [0.4.4] - 2026-05-11

### Fixed

- Fixed the handling of task cancellations. Now various asynchronous
  tasks conducted by the Agent component of KTP Controller do not just
  silently stop. Should a task get cancelled unexpectedly, for what
  ever reason (network, explosion, aliens, etc.), a message is logged
  and necessary actions are taken to return to normal operation.


## [0.4.3] - 2026-05-06

### Fixed

- Periodic exam refresh task is now kept alive (and errors logged), no
  matter what happens during exam refresh.


## [0.4.2] - 2026-04-29

### Fixed

- Abitti2 students waiting for authorization are considered inactive
  and no longer block exam package state transitions.

### Changed

- Duplicate exam files (based on SHA256) are no longer included in
  exam package files, as Abitti2 fails to process them. Should
  Exam-O-Matic ever produce scheduled exam package definitions with
  duplicate exam files, rest assured that KTP Controller will filter
  them out of the final package (and log a warning message).


## [0.4.1] - 2026-04-16

### Fixed

- Resolved an issue where invalid Abitti2 exam decryption codes
  triggered unnecessary error logging, ensuring the process continues
  smoothly as long as all necessary exams are successfully decrypted.


## [0.4.0] - 2026-04-12

### Fixed

- Fixed the root cause of benign supervisor event buffer overflow
  errors to prevent confusion.

### Changed

- Cleanup old answers files (more than 2 weeks old) and old archived
  exam packages (exam packages marked as archived and more than 1 day
  old).

- All HTTP(S) requests are now made asynchronously using httpx.

- All dependencies have been updated.

### Added

- Add configuration option to control automatic student access code
  change:

  `KTP_CONTROLLER_ABITTI2_CHANGE_STUDENT_ACCESS_CODE_AUTOMATICALLY=true|false`

  The default remains unchanged and is `true`.

- In PuavoOS, `~/ktp-jako` (created if not exist) contains now symbolic links to:
  - logs
  - exam-files
  - exam-packages
  - answers-files
  - orphan-answers-files



## [0.3.13] - 2026-04-16

### Fixed

- Resolved an issue where invalid Abitti2 exam decryption codes
  triggered unnecessary error logging, ensuring the process continues
  smoothly as long as all necessary exams are successfully decrypted.


## [0.3.12] - 2026-04-10

### Fixed

- Allow abitti2server to exit with status code 0.


## [0.3.11] - 2026-04-09

### Fixed

- Refresh exams independently of Exam-O-Matic websocket pongs:
  websocket connections to Exam-O-Matic seem unreliable for an unknown
  reason. Having independent asynchronous periodic (once per 3min)
  refresh task ensures exam info gets refreshed even if websocket
  connection is down.


## [0.3.10] - 2026-04-07

### Fixed

- Send intermediate answers to Exam-O-Matic as is_final=FALSE (was is_final=UNKNOWN).


## [0.3.9] - 2026-03-31

### Fixed

- Obtain version information from Abitti2 v1.26.0+ correctly.


## [0.3.8] - 2026-03-25

### Fixed

- Offload possibly long running answer transfers to background
  threads. This avoids blocking the main loop for extended periods of
  time. Which in turn means that websockets can keep playing their
  keepalive ping-pong game behind the scenes.

### Changed

- Periodic answer transfer task is now running only when exam package
  is `running`. Previously, it was running also when exam packages
  were `stopping`, but that does not make much sense; the final answer
  transfer is about to get started anyways, when the exam package is
  completely `stopped`.


## [0.3.7] - 2026-03-24

### Fixed

- Agent now logs errors that occurred during periodic answer transfers.

- Periodic answer transfer task is not re-started anymore when the
  scheduled exam package is stopped. This caused issues when periodic
  answer transfer itself was failing (for any reason). Final archival
  process will take care of transferring final answers from Abitti2 to
  Exam-O-Matic when the exam package has been stopped.


## [0.3.6] - 2026-03-23

### Changed

- Answers file download timeout (from Abitti2) increased from 5sec to 200secs (connect timeout 6.1sec)
- Answers file upload timeout (to Exam-O-Matic) increased from 60secs to 600secs (connect timeout 6.1sec)
- Exam package upload timeout (to Abitti2) increased from 20secs to 60secs (connect timeout 6.1sec)


## [0.3.5] - 2026-03-22

### Fixed

- Fix regression: change to the uploading and decrypting logic in
  v0.3.3 caused agent to upload just the very first exam package,
  which effectively limited exam package scheduling to only run once per
  session.

- Ensure to not flood Abitti2 with reset requests.

- Orphan answers are not saved from waiting lobby exam.


## [0.3.4] - 2026-03-18

### Fixed

- agent: logging statement in preparation phase


## [0.3.3] - 2026-03-18

### Fixed

- agent: upload current exam package, decrypt it and change access
  codes as the first steps. The current exam package is ready when
  these steps are finished.


## [0.3.2] - 2026-03-17

### Changed

- `cli status` does not show cached files anymore, by default. Use `--show-cached-files` to include them in the output.
- The logging level of `cli` is now WARNING by default to not pollute the output unnecessarily.
- All `*_at` timestamps in `cli status` output have also human-friendly ago postpositions / suffixes, e.g. (1h 34m 2s ago).

### Fixed

- api: error handling in websocket pubsub broadcasting
  - error in a single websocket does not bring the whole broadcaster down anymore


## [0.3.1] - 2026-03-09

### Added

- `ktp-controller bash` accepts extra arguments
  - i.e. it can be run like so: `ktp-controller bash -c 'ls'`

### Fixed

- agent: avoid respawning too fast
- supervisor: restart critical services (practically unlimited number of times)


## [0.3.0] - 2026-03-08

### Added

- [New status report format](ktp_controller/examomatic/schemas.py#L50)
  - [Example1](docs/status_report_v1_example1.json)
  - [Example2](docs/status_report_v1_example2.json)
  - [Example3](docs/status_report_v1_example3.json)
  - [Example4](docs/status_report_v1_example4.json)
  - [Example5](docs/status_report_v1_example5.json)
  - [Example6](docs/status_report_v1_example6.json)
  - [Example7](docs/status_report_v1_example7.json)
- All status reports are validated before sending.
- Asynchronous tasks are cleaned up properly.
- Signal handling and robust asynchronous task cleanup
- All command line programs have now `--version` option.
- Added new environment variable `KTP_CONTROLLER_ABITTI2_ALLOW_STUDENTS_TO_USE_BROWSERS` to allow overriding the default behavior.
- Puavo OS: `puavo-ers-naksu2` and `puavo-ers-abitti2server` are now part of the supervised run.
- Improved system resilience by automatically attempting to reconnect to Redis during connection failures.
- Single Redis client connection for all websocket connections (agent and UI).
- Added local backup for orphan answer files; in auto-control mode, answers from unknown exams (not launched by KTP Controller) are now saved locally before proceeding.
- Mark all uploaded answers with `.archived` sentinel file.
- More robust error handling.
- The definition of "active" student is revised:
  - If student.isConnected is False, then the student is inactive
  - If student.updateTime is older than 30mins, then the student is inactive
  - If student.examFinished, then the student is inactive
  - If student.sessionStatus is 'session_ended', then the student is inactive
  - If student.sessionStatus starts with 'exam_finished_by_', then student is inactive
  - Otherwise student is active

### Removed

- Support for legacy status report format is removed.

### Changed

- Logging verbosity is reduced.
- Log files are preserved from every run.
- React faster to Abitti2 state changes.
- By default, do not allow students to use browsers.

### Fixed

- Agent and API sub-components are guaranteed to get restarted should they crash for any reason.
- API does not run out of open files anymore (previously leaked Redis client sockets in some error conditions).
- Abitti2 is asked to encrypt exams when exam package is started, not when exam package is locked.
  - This ensures students cannot access exams with old codes.


## [0.2.3] - 2026-02-24

### Fixed

- API does not run out of open files anymore (previously leaked Redis client sockets in some error conditions).

### Changed

- Improved system resilience by automatically attempting to reconnect to Redis during connection failures, preserving subscribed websockets.
- Use single Redis client connection for all websocket connections (agent and UI).
- Added local backup for orphan answer files; in auto-control mode, answers from unknown exams (not launched by KTP Controller) are now saved locally before proceeding.
- Mark all uploaded answers with `.archived` sentinel file.
- More robust error handling.


## [0.2.2] - 2026-02-24

### Fixed

- Guarantee that continuous non-final answer transfer task is always
  running when exam package is `stopping` or `stopped`. Fix in the
  version 0.2.1 was not enough, because it only ensured the task was
  running when exam package was `running`.

- Reduce noise from logs.

- Deal with situations where the very first status report is not yet
  produced.


## [0.2.1] - 2026-02-11

### Fixed

- Guarantee that continuous non-final answer transfer task is always running when exam package is running.


## [0.2.0] - 2026-02-03

### Added

- Exams are not stopped until all students have finished or the next exam is about to start.
- Abitti2 server domain is now included in status reports sent to Exam-O-Matic.
- Non-final answers files are periodically transferred from Abitti2 to Exam-O-Matic.
- Direct personal identifiers are removed from all Abitti2 stats messages on receipt.
- Services are now automatically restarted on failure.
- `LICENSE` file is now included in release files.
- `CHANGELOG.md` file is now included in release files.
- Added new environment variable `KTP_CONTROLLER_EXAMOMATIC_PING_INTERVAL_SEC` to allow overriding default (30s) ping interval.
- Added new environment variable `KTP_CONTROLLER_ANSWER_TRANSFER_INTERVAL_SEC` to allow overriding default (300s) answer transfer interval.

### Changed

- Timeouts of HTTP requests to Exam-O-Matic are increased to make connections more resilient.


## [0.1.2] - 2026-01-18

This is the first real release.

### Fixed

- version number in `pyproject.toml`


## [0.1.1] - 2026-01-18 [YANKED]

Yanked because of invalid version number.

### Fixed

- shebangs in bundle


## [0.1.0] - 2026-01-18 [YANKED]

Yanked because all scripts had broken shebangs.

### Added

- initial release
