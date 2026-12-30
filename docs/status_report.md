# StatusReport

Auto-generated API documentation for the `StatusReport` schema.


## StatusReport

All fields are always present.

| Field            | Type                            | Description | Example                          | Notes      |
| ---------------- | ------------------------------- | ----------- | -------------------------------- | ---------- |
| `v`              | `integer`                       |             |                                  | const: `5` |
| `created_at`     | `datetime`                      |             | `"2026-05-03T16:29:20.495+0000"` |            |
| `errors`         | `array` of `string`             |             |                                  |            |
| `warnings`       | `array` of `string`             |             |                                  |            |
| `abitti2`        | [Abitti2](#abitti2)             |             |                                  |            |
| `ktp_controller` | [KTPController](#ktpcontroller) |             |                                  |            |
| `os`             | [OS](#os)                       |             |                                  |            |

### Abitti2

All fields are always present.

| Field                      | Type                                              | Description | Example                                                                                      | Notes        |
| -------------------------- | ------------------------------------------------- | ----------- | -------------------------------------------------------------------------------------------- | ------------ |
| `stats`                    | [Abitti2Stats](#abitti2stats)                     |             |                                                                                              |              |
| `answer_count`             | `integer` or `null`                               |             | `1`                                                                                          | minimum: `0` |
| `domain`                   | `string` or `null`                                |             | `"ostelu-solmu.koe.abitti.net"`                                                              |              |
| `student_access_code`      | [StudentAccessCode](#studentaccesscode) or `null` |             |                                                                                              |              |
| `supervisor_username`      | `string`                                          |             | `"valvoja"`                                                                                  |              |
| `supervisor_passphrase`    | `string` or `null`                                |             | `"jogurtti lihota vaivutus vigilia"`                                                         |              |
| `version`                  | `string` or `null`                                |             | `"1.27.0"`                                                                                   |              |
| `last_message_received_at` | `datetime` or `null`                              |             | `"2026-05-03T16:29:20.007+0000"`                                                             |              |
| `cert`                     | [Cert](#cert) or `null`                           |             | `{"domains": ["ostelu-solmu.koe.abitti.net"], "expires_at": "2026-12-09T23:59:59.999+0000"}` |              |
| `exams`                    | (`array` of [Exam](#exam)) or `null`              |             |                                                                                              |              |
| `students`                 | (`array` of [Student](#student)) or `null`        |             |                                                                                              |              |

#### Abitti2Stats

All fields are always present.

| Field   | Type                                                         | Description | Example | Notes |
| ------- | ------------------------------------------------------------ | ----------- | ------- | ----- |
| `exams` | (`array` of [Abitti2ExamStats](#abitti2examstats)) or `null` |             |         |       |

##### Abitti2ExamStats

All fields are always present.

| Field                     | Type      | Description                                                                                                                | Example           | Notes        |
| ------------------------- | --------- | -------------------------------------------------------------------------------------------------------------------------- | ----------------- | ------------ |
| `title`                   | `string`  |                                                                                                                            | `"Odotusaulakoe"` |              |
| `active_students_count`   | `integer` | How many students are active in the exam.                                                                                  | `1`               | minimum: `0` |
| `finished_students_count` | `integer` | How many students have finished the exam                                                                                   | `0`               | minimum: `0` |
| `flagged_students_count`  | `integer` | How many students have been flagged as having some kind of issue, e.g. disconnected, idle, waiting for authorization, etc. | `1`               | minimum: `0` |

#### StudentAccessCode

All fields are always present.

| Field               | Type     | Description | Example  | Notes |
| ------------------- | -------- | ----------- | -------- | ----- |
| `key_code`          | `string` |             | `"1234"` |       |
| `verification_code` | `string` |             | `"xx"`   |       |

#### Cert

All fields are always present.

| Field        | Type                | Description | Example                           | Notes |
| ------------ | ------------------- | ----------- | --------------------------------- | ----- |
| `domains`    | `array` of `string` |             | `["ostelu-solmu.koe.abitti.net"]` |       |
| `expires_at` | `datetime`          |             | `"2026-12-09T23:59:59.999+0000"`  |       |

#### Exam

All fields are always present.

| Field        | Type                 | Description | Example                                  | Notes |
| ------------ | -------------------- | ----------- | ---------------------------------------- | ----- |
| `uuid`       | `string`             |             | `"390e7988-ff0e-42b4-a2e6-d13a969e7103"` |       |
| `title`      | `string`             |             | `"Odotusaulakoe"`                        |       |
| `started_at` | `datetime` or `null` |             | `"2026-05-03T16:29:14.304+0000"`         |       |

#### Student

All fields are always present.

| Field          | Type                                   | Description                                                                    | Example                                          | Notes |
| -------------- | -------------------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------ | ----- |
| `uuid`         | `string`                               |                                                                                | `"396d3178-28df-435f-9124-7debdc55111c"`         |       |
| `session_uuid` | `string`                               |                                                                                | `"4fb44768-3193-4e4b-9f3c-e60008362918"`         |       |
| `is_active`    | `boolean`                              | Is the student actively doing the exam. Active students do not have any flags. | `true`, `false`                                  |       |
| `status`       | `string`                               |                                                                                | `"waiting-for-auth-browser"`                     |       |
| `exam_title`   | `string` or `null`                     |                                                                                | `"Odotusaulakoe"`                                |       |
| `has_finished` | `boolean`                              | Has the student finished the exam. Finished students do not have any flags.    | `true`, `false`                                  |       |
| `flags`        | `array` of [StudentFlag](#studentflag) | Contains only unique values.                                                   | `["idle"]`, `["disconnected", "undefined-exam"]` |       |

##### StudentFlag

Enum — one of: `disconnected`, `idle`, `waiting-for-auth`, `undefined-exam`, `unknown-issue`

### KTPController

All fields are always present.

| Field                     | Type                                                | Description                                                                                   | Example                          | Notes              |
| ------------------------- | --------------------------------------------------- | --------------------------------------------------------------------------------------------- | -------------------------------- | ------------------ |
| `version`                 | `string`                                            |                                                                                               |                                  | const: `0.12.0rc1` |
| `started_at`              | `datetime`                                          | When the program has started.                                                                 | `"2026-05-03T16:28:51.975+0000"` |                    |
| `is_auto_control_enabled` | `boolean`                                           |                                                                                               | `true`                           |                    |
| `is_idle`                 | `boolean`                                           |                                                                                               | `true`, `false`                  |                    |
| `cached_files`            | [CachedFiles](#cachedfiles)                         |                                                                                               |                                  |                    |
| `current_exam_package`    | [ExamPackage](#exampackage) or `null`               |                                                                                               |                                  |                    |
| `next_exam_packages`      | (`array` of [ExamPackage](#exampackage)) or `null`  |                                                                                               |                                  |                    |
| `settings`                | [Settings](#settings)                               | Effective runtime configuation of KTP Controller                                              |                                  |                    |
| `stats`                   | [KTPControllerStats](#ktpcontrollerstats) or `null` | All stats are reset when the program starts. If null, there was an error gathering the stats. |                                  |                    |

#### CachedFiles

All fields are always present.

| Field           | Type                                 | Description | Example | Notes |
| --------------- | ------------------------------------ | ----------- | ------- | ----- |
| `exams`         | `array` of [CachedFile](#cachedfile) |             |         |       |
| `exam_packages` | `array` of [CachedFile](#cachedfile) |             |         |       |
| `answers`       | `array` of [CachedFile](#cachedfile) |             |         |       |

##### CachedFile

All fields are always present.

| Field         | Type       | Description | Example                                                                                                       | Notes        |
| ------------- | ---------- | ----------- | ------------------------------------------------------------------------------------------------------------- | ------------ |
| `path`        | `string`   |             | `"/home/puavo-ers/.local/share/ktp-controller/exam-files/90d99c0a-87b2-49b3-b791-3090550f6345/exam-file.mex"` |              |
| `size`        | `integer`  |             | `15948894`                                                                                                    | minimum: `0` |
| `modified_at` | `datetime` |             | `"2026-03-26T20:02:06.343+0000"`                                                                              |              |

#### ExamPackage

All fields are always present.

| Field                  | Type                                                              | Description | Example                                  | Notes |
| ---------------------- | ----------------------------------------------------------------- | ----------- | ---------------------------------------- | ----- |
| `uuid`                 | `string`                                                          |             | `"b1ce7363-cdd8-4da0-a4f1-ddfe566ffb79"` |       |
| `state`                | [ScheduledExamPackageState](#scheduledexampackagestate) or `null` |             | `"running"`                              |       |
| `state_changed_at`     | `datetime` or `null`                                              |             | `"2026-05-03T16:31:24.836+0000"`         |       |
| `started_at`           | `datetime` or `null`                                              |             | `"2026-05-03T16:31:24.836+0000"`         |       |
| `archived_at`          | `datetime` or `null`                                              |             | `"2026-05-03T16:32:53.036+0000"`         |       |
| `scheduled_start_time` | `datetime`                                                        |             | `"2026-05-03T16:31:23.036+0000"`         |       |
| `scheduled_end_time`   | `datetime`                                                        |             | `"2026-05-03T16:32:53.036+0000"`         |       |
| `scheduled_lock_time`  | `datetime` or `null`                                              |             | `"2026-05-03T16:30:53.036+0000"`         |       |
| `locked`               | `boolean`                                                         |             | `true`, `false`                          |       |

##### ScheduledExamPackageState

Enum — one of: `ready`, `running`, `stopping`, `stopped`, `archived`

#### Settings

All fields are always present.

| Field                                              | Type                | Description | Example | Notes        |
| -------------------------------------------------- | ------------------- | ----------- | ------- | ------------ |
| `examomatic_host`                                  | `string`            |             |         |              |
| `examomatic_username`                              | `string`            |             |         |              |
| `examomatic_password_file`                         | `string`            |             |         |              |
| `examomatic_use_tls`                               | `boolean`           |             |         |              |
| `examomatic_ping_interval_sec`                     | `integer`           |             |         |              |
| `examomatic_min_status_report_interval_sec`        | `integer`           |             |         | minimum: `0` |
| `answer_transfer_interval_sec`                     | `integer`           |             |         |              |
| `refresh_exams_interval_sec`                       | `integer`           |             |         |              |
| `disk_space_monitor_interval_sec`                  | `integer`           |             |         |              |
| `background_jobs_poll_interval_sec`                | `integer`           |             |         |              |
| `disk_space_emergency_free_bytes_threshold`        | `integer`           |             |         |              |
| `domain`                                           | `string`            |             |         |              |
| `hostname`                                         | `string`            |             |         |              |
| `id`                                               | `integer`           |             |         |              |
| `api_host`                                         | `string`            |             |         |              |
| `api_port`                                         | `integer`           |             |         |              |
| `wui_host`                                         | `string`            |             |         |              |
| `wui_port`                                         | `integer`           |             |         |              |
| `logging_level`                                    | `string`            |             |         |              |
| `db_path`                                          | `string`            |             |         |              |
| `abitti2_allow_students_to_use_browsers`           | `boolean`           |             |         |              |
| `abitti2_change_student_access_code_automatically` | `boolean`           |             |         |              |
| `redis_url`                                        | `string`            |             |         |              |
| `session_ttl_sec`                                  | `integer`           |             |         |              |
| `session_cookie_secure`                            | `boolean`           |             |         |              |
| `default_locale`                                   | `string`            |             |         |              |
| `supported_locales`                                | `array` of `string` |             |         |              |
| `wui_tls_port`                                     | `integer`           |             |         |              |
| `allow_cross_site_requests_from_localhost_to_wui`  | `boolean`           |             |         |              |
| `networking_allowed_wan_domains`                   | `array` of `string` |             |         |              |
| `networking_local_dns_ttl`                         | `integer`           |             |         | minimum: `0` |
| `wui_wifi_ssid`                                    | `string` or `null`  |             |         |              |
| `wui_wifi_passphrase`                              | `string` or `null`  |             |         |              |

#### KTPControllerStats

All fields are always present.

| Field                        | Type                              | Description                                  | Example | Notes |
| ---------------------------- | --------------------------------- | -------------------------------------------- | ------- | ----- |
| `abitti2_websocket_stats`    | [WebsocketStats](#websocketstats) | Abitti2 websocket connection statistics      |         |       |
| `api_websocket_stats`        | [WebsocketStats](#websocketstats) | Internal API websocket connection statistics |         |       |
| `examomatic_websocket_stats` | [WebsocketStats](#websocketstats) | Exam-O-Matic websocket connection statistics |         |       |

##### WebsocketStats

All fields are always present.

| Field                         | Type               | Description                                                                                                                      | Example | Notes        |
| ----------------------------- | ------------------ | -------------------------------------------------------------------------------------------------------------------------------- | ------- | ------------ |
| `connection_duration_current` | `number` or `null` | Current connection duration in seconds. Null means there's no connection at the moment.                                          |         | minimum: `0` |
| `connection_duration_mean`    | `number` or `null` | Mean connection duration in seconds since the program start. Null means there has been no connections yet.                       |         | minimum: `0` |
| `connection_duration_stdev`   | `number` or `null` | Standard deviation of all connection durations in seconds since the program start. Null means there has been no connections yet. |         | minimum: `0` |
| `connection_count`            | `integer`          | Number of connections since the program start.                                                                                   |         | minimum: `0` |

### OS

All fields are always present.

| Field                    | Type                | Description                                                      | Example                                                                   | Notes |
| ------------------------ | ------------------- | ---------------------------------------------------------------- | ------------------------------------------------------------------------- | ----- |
| `stats`                  | [OSStats](#osstats) |                                                                  |                                                                           |       |
| `release`                | `string`            | OS-specific release / version string                             | `"O2611 Broom (opinsys-os-opinsys-bookworm-2026-03-09-100004-amd64.img)"` |       |
| `puavo_os_image_name`    | `string` or `null`  | First line of /etc/puavo-image/name, or null if not available    | `"opinsys-os-opinsys-bookworm-2026-03-09-100004-amd64.img"`               |       |
| `puavo_os_image_release` | `string` or `null`  | First line of /etc/puavo-image/release, or null if not available | `"O2611 Broom"`                                                           |       |

#### OSStats

All fields are always present.

| Field          | Type                            | Description | Example                                                                                                         | Notes |
| -------------- | ------------------------------- | ----------- | --------------------------------------------------------------------------------------------------------------- | ----- |
| `disk_usage`   | (`array` of `object`) or `null` |             | `[{"dirpath": "/home", "free": 6673039360, "is_mountpoint": false, "total": 20695207936, "used": 13058498560}]` |       |
| `load_average` | `object` or `null`              |             | `{"15min": 4.7, "1min": 4.9, "5min": 5.0}`                                                                      |       |
| `memory`       | `object` or `null`              |             | `{"available": 3842932736, "free": 968290304, "total": 8307036160, "used": 4464103424}`                         |       |
| `uptime`       | `number` or `null`              |             | `2425.53`                                                                                                       |       |
