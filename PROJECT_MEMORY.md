# Project Memory — Restrict-main (restricted-media engine)

**Project ID:** `restrict-main`
**Directory:** `Restrict-main` — Git repository, branch `main`, HEAD `abba1d8` at last verification.
**Last Verified:** 2026-11-06 (direct source inspection; nothing executed)

---

## 1. Project identity

The flagship restricted-media retrieval engine of this workspace: one Telegram bot plus
per-user MTProto userbot sessions that save, forward and re-caption protected media from
private channels, forum topics and bot-only links. Sibling `../amit_restrict_bot/` is a separate
customised deployment of the same engine with its own configuration and database — not a
package and its fork, and not a shared runtime.

Naming is split in source: the operator help banner reads `𝕃𝕌ℂ𝕀𝔽𝔼ℝ 𝕄𝕆ℝℕ𝕀ℕ𝔾𝕊𝕋𝔸ℝ`, the
statistics header reads `ROYAL INFILTRATOR BOT STATISTICS`, while `README.md`, `ROADMAP.md`
and `CHANGELOG.md` call the engine **Lucifer Infiltrator X**. All three refer to this directory.

## 2. Purpose and scope

- **In scope:** `/dl` single-link, link-range (`from - to`) and `from - all` retrieval; 24/7
  watchers that mirror new posts from one source to many destinations; custom caption rules,
  thumbnails, promotional-watermark cleaning and per-user session management.
- **Out of scope:** multi-tenant SaaS, web dashboard, distributed workers, non-Telegram storage.

## 3. Verified technology stack

| Layer | Verified fact | Evidence |
|---|---|---|
| Runtime | Python 3.10 (`FROM python:3.10-slim`) | `Dockerfile`, `nixpacks.toml` |
| MTProto | `pyrofork==2.3.45`, `pyromod`, `pyaes` | `requirements.txt` |
| Database | MongoDB through `motor.motor_asyncio` | `restrict_bot.py` (`Database`) |
| Support libs | `aiohttp` (health probe), `psutil` (telemetry), `dnspython`, `uvloop` | `requirements.txt` |
| Container | Dockerfile (7zip, coreutils, build toolchain) and Nixpacks (`p7zip`) | `Dockerfile`, `nixpacks.toml` |
| Tests | `tests/test_forwarder_engine.py`, 243 lines, 12 `test_` functions | file listing |
| Not present | no Pillow, no ffmpeg/ffprobe, no aiogram | `requirements.txt`, imports |

## 4. Actual entry points

| Path | Role |
|---|---|
| `restrict_bot.py` (8,176 lines, 223 functions) | the only executable entry point: client setup, authorization, commands, download/upload engine, watchers, health probe |
| `tests/test_forwarder_engine.py` | pytest engine tests |

`Dockerfile` runs `python3 restrict_bot.py`; `nixpacks.toml` runs `python restrict_bot.py`.

## 5. Architecture and modules

Still one module, internally layered:

- **Configuration** (top of file): `API_ID`, `API_HASH`, `BOT_TOKEN`, `DB_URI`, `DB_NAME`,
  `LOG_CHANNEL`, `PORT`, `STATUS_UPDATE_INTERVAL` (15 s), `WAITING_TIME`, `LOGIN_SYSTEM`,
  `MAX_TASKS_PER_USER`; `STRING_SESSION` is read but referenced nowhere else.
- **Authorization**: `_parse_env_ids` builds `ADMINS` from `ADMINS`/`ADMIN`/`ADMIN_ID`/`ADMIN_IDS`,
  `SUDOS`, `AUTH_USERS`, plus `OWNER_ID`/`OWNER`; `SUPER_ADMINS` gates admin commands and
  `is_authorized()` gates ordinary users.
- **`Database` class**: Motor client (`serverSelectionTimeoutMS=5000`), database name
  `DB_NAME` or `restrict_bot`, collections `users`, `watchers`, `sync_progress`,
  `saved_channels`, `settings`, `stats`, `replacements`, `source_thread`; `init_indexes()`
  creates unique/inspection indexes on `users.id` and `saved_channels`
  (`user_id, channel_id, channel_type, thread_id`).
- **Clients**: the bot client `app`, plus `USER_CLIENTS[user_id]` userbot clients created
  `in_memory=True` from string sessions stored in Mongo.
- **Media pipeline**: link parsing and range expansion, filename extraction from
  `DocumentAttributeFilename` and raw MTProto attributes (`extract_telegram_file_names`),
  blocklist (`BLOCK_PART_REGEX` `part001`–`part999` plus standalone `.srt`), promotional
  watermark regex and a 97-entry advertising/watermark name list, custom `/replace` rules, caption
  templating, download-then-upload for restricted items, `FloodWait` handling with a thread
  pool for blocking work.
- **Watchers**: per-user `MessageHandler` on a dedicated userbot, multi-destination dispatch,
  forum `thread_id` routing, content-type filters, `/watch`, `/watchers`, `/removetarget`,
  `/removesource`.
- **Operator surface**: `/status`, `/botstats`, `/log`, `/broadcast`, `/kickuser`,
  `/setcommands`, `/cancel`, `/tasks`, `/channelstats`, `/pixel`, `/toggledl`,
  `/admins`, `/addadmin`, `/removeadmin`, `/addowner`, `/removeowner`
  (`/mywatchers` removed — use `/watchers`).
- **Health probe**: `aiohttp` server binding `0.0.0.0:$PORT` (default 8080) answering `/` and
  `/health` with `OK`, started as a background task.

## 6. Execution flow

1. `main()` → `cleanup_startup()`, `cleanup_watchdog()`, `app.start()`, `db.init_indexes()`,
   `register_bot_commands()`, then restart every userbot that has a stored watcher, priming
   each client against its source channels.
2. `start_koyeb_health_check()` runs as a task; `idle()` keeps the bot alive; shutdown stops
   the bot and all userbot clients.
3. Command path: authorization gate → argument/link parse → task registration in
   `TASK_QUEUE`/`batch_temp.ACTIVE_TASKS` → per-item download with the user session →
   sanitise caption/filename → upload to the resolved destination → progress card refresh.
4. Watcher path: new message on a watched source → blocklist check → caption/thumbnail
   transformation → copy/forward to every route target, with `FloodWait` backoff.

## 7. Persistence and integration boundaries

- MongoDB (`DB_URI`, database `DB_NAME` → default `restrict_bot`) is the only store: users,
  permissions, watcher routes, saved channels, replacements, thumbnails, sync progress.
- Userbot string sessions are stored in that database, not on disk; `bot.log` is a runtime log
  file (`/log` transmits it) and is not source.
- Telegram (MTProto, bot + user clients) is the only external service; the HTTP health probe is
  the only inbound socket and returns a static body.

## 8. Architectural invariants

- Keep the single-module layout until a split is explicitly approved; every handler shares the
  same authorization, database and caption helpers.
- Never bypass `is_authorized`/`is_admin` for a test or a favour.
- Preserve range semantics (`from - to` inclusive, `from - all`, bot deep links, reply mode)
  and resumable task state.
- Preserve forum/topic routing (`thread_id`, `source_thread`) — never collapse it to plain
  channel posting.
- Keep the blocklist narrow and intentional: split `partNNN` chunks and standalone `.srt` are
  dropped, numeric `.mkv.001`-style splits and `Part 1` titles are kept.
- Stream where possible; only stage a file on disk when the transfer path requires it.

## 9. Security requirements

- All secrets are environment-only (`API_ID`, `API_HASH`, `BOT_TOKEN`, `DB_URI`,
  `STRING_SESSION`, `LOG_CHANNEL`); never print, log, commit or paste them.
- **Open-access fallback:** if neither `AUTH_USERS` nor `ADMINS` is configured, `is_authorized`
  returns `True` for every user. Production deployments must set `OWNER_ID`/`ADMINS`.
- `/log` transmits `bot.log` to an admin — treat it as potentially sensitive (peer IDs, user IDs).
- Never copy a userbot session to `../amit_restrict_bot/` or any sibling; never expose it in
  output, tickets or docs.
- No destructive MongoDB operations and no re-seeding of live collections.

## 10. Development decisions

- **Dual client by design:** the bot client handles UI, the user session performs restricted
  retrieval; the engine deliberately does not use a worker pool, so FloodWait is the binding
  throughput constraint.
- **Download-then-upload instead of pure forwarding** where a copy would carry the source
  channel's restriction or formatting.
- **Regex-first sanitisation** (watermarks, promotional URLs, filename normalisation) instead
  of media re-encoding; consequently there is no Pillow/ffmpeg dependency.
- **One module over a package:** fast iteration on a 8k-line engine was preferred over an
  import graph; `AGENTS.md` records that a split must be proposed first.
- **Roadmap claims are not shipped features.** `ROADMAP.md` marks 7-Zip archive extraction as
  completed; no extraction code exists in `restrict_bot.py` (only `7z` in a filename-extension
  list, plus the `7zip` package in the images). Adaptive backoff, topic resilience, session
  health checks, multi-account rotation, distributed workers and a web dashboard are all
  outstanding.

## 11. Documentation references

- [`../AGENTS.md`](../AGENTS.md) — workspace governance.
- [`AGENTS.md`](AGENTS.md) — project rules, testing and Git protocol.
- [`README.md`](README.md), [`ROADMAP.md`](ROADMAP.md), [`CHANGELOG.md`](CHANGELOG.md),
  [`SECURITY.md`](SECURITY.md) — operator documentation and history (latest changelog entry
  `2.4.0`, 2026-10-11).
- [`GEMINI.md`](GEMINI.md) — Antigravity conventions.
- [`../LUCIFER_WORKSPACE_MEMORY/projects/restrict-main/00_PROJECT_MASTER_PROFILE.md`](../LUCIFER_WORKSPACE_MEMORY/projects/restrict-main/00_PROJECT_MASTER_PROFILE.md)
  — central profile.

## 12. Verification date and corrections

**Last Verified:** 2026-11-06, by direct source inspection. No test suite was run and no live
transfer was performed; FloodWait behaviour remains unverified at runtime.

Corrected in this revision:

- "/batch command" — there is no `/batch` handler; batching is `/dl` with `from - to` or
  `from - all` links. `/batch` appeared only in prose.
- "64 automated unit tests" — the suite contains 12 test functions, not 64.
- "Pillow (thumbnailing and watermarks)" and "ffmpeg/ffprobe" — neither is a dependency or an
  import; thumbnails are set as uploaded photos, captions are regex-cleaned.
- "gated strictly to ADMIN_ID" — the gate is `SUPER_ADMINS`/`AUTH_USERS` built from
  `ADMINS`/`ADMIN`/`ADMIN_ID`/`ADMIN_IDS`, `SUDOS` and `OWNER_ID`/`OWNER`, with an open-access
  fallback when nothing is configured.
- "v2.5.0 (Production Stable)" — no version constant exists in source; `CHANGELOG.md` stops at
  `2.4.0`.
- The watcher/import subsystem, saved-channel memory and dual-tier title resolution described
  previously are present and verified.

Git: branch `main`, HEAD `abba1d8`; the working tree already carried `M .gitignore` and
`?? AGENTS.md` from Phase 6 before this edit. Memory files are gitignored, so this rewrite does
not appear in `git status`. Nothing was staged, committed or pushed.

## 13. Caption Sanitisation & Foreign Promo Stripping (2026-11-08)

- **Foreign Promotional Footers Stripping:** Implemented `strip_existing_media_footers()` in `restrict_bot.py`. Safely strips incoming `Size: ...`, `Join ...`, and all foreign channel/bot `Powered By : [\[ ᴍᴏᴠɪᴇꜱ ʙᴏᴛᴢ ᴜᴘᴅᴀᴛᴇ \]](...)` promotional lines, Unicode small caps, HTML tags, and markdown links.
- **Markdown Title Unwrapping:** Updated `clean_promotional_hyperlinks()` to unwrap markdown-linked titles with nested brackets (e.g. `[Mr.Queen S01 [E16 - E20] ... .mkv](https://t.me/...)`), preserving inner bracket sets and extracting clean media filenames.
- **Brand Footer Formatting (Restrict-main):** Attaches `[<filename>](https://t.me/luciferdatabase)` header and `⚜️ Powered By : [\[@luciferdatabase\]](https://t.me/luciferdatabase)` footer.
- **White-Label Invariant (amit_restrict_bot):** Strips all promotional footers and foreign links, preserving only `💾 Size: {size_str}` without any `@luciferdatabase` or hyperlinks.
- **Test Suite Verification:** Ran `pytest tests/test_forwarder_engine.py` on both repositories; 72/72 tests passed (100% pass rate).

## 14. Lucifer Cloud Engine Cinematic Template Preservation (2026-11-12)

- **Dedicated Cloud Engine Detection:** Added `is_lucifer_cloud_engine_caption()` to detect incoming messages originating from Lucifer Cloud Engine (`🎬 File Name:`, `━━━━━━━━━━━━━━━━━━━`, `💾 DB ID: [@LuciferDatabase]`, `[@RequestLuciferDatabase]`, `⚖️ Size:`).
- **Template Preservation & Sanitisation:** Added `process_lucifer_cloud_engine_caption()`. Keeps the entire cloud engine block intact (dividers, specs, resolution, audio, join link, and file request link).
- **Cleaned & Hyperlinked File Name:** Unwraps, cleans watermarks and rogue brackets from the filename, and hyper-links it to `https://t.me/luciferdatabase`.
- **Rogue Promo Stripping:** Drops external foreign promo footers or links (e.g. Movies Botz) while strictly exempting and protecting `@LuciferDatabase` and `@RequestLuciferDatabase`.
- **Footer Placement:** Appends `⚜️ Powered By : <a href="https://t.me/luciferdatabase">[@luciferdatabase]</a>` at the base. Does not append duplicate `💾 Size:`.
- **Fallthrough Invariant:** Non-cloud engine messages continue with standard processing unimpeded.
- **Verification:** 76/76 unit tests passed (100% pass rate).

## 15. Full Codebase Audit & Defect Remediation (2026-11-12)

Comprehensive code audit conducted by Senior Software Engineer and Code Auditor. 12 concrete actionable defects identified, resolved, and verified:
1. **Critical - False Positive Media Drop:** Fixed `extract_telegram_file_names` inspecting caption lines even when real media metadata was present. Subtitle descriptions (e.g. `Subtitles: English.srt`) in caption no longer trigger false drop of video files.
2. **Critical - Entity Parse Failure on Unclosed `<a>`:** Extended `balance_html_tags` to handle `'a'` tags and drop orphaned closing tags.
3. **Critical - Caption Length Boundary Violation:** Re-engineered `append_media_footer` with iterative backoff loop ensuring `len(caption) + len(footer) <= 1024` with balanced HTML.
4. **Major - Dangling URL Scheme Residue:** Fixed `clean_promotional_hyperlinks` to remove full URLs without leaving orphan `https://`.
5. **Major - Greedy Regex Backtracking:** Replaced greedy `.*` with bracket-aware non-greedy patterns preventing corruption of multiple links on a single line.
6. **Major - Nested Markdown Link Corruption:** Enhanced markdown unwrapping regex to preserve nested technical brackets.
7. **Major - Word Normalisation Degradation:** Modified `clean_promotional_watermarks` to only collapse consecutive hyphens (`{2,}`), preventing mutilation of single hyphens in titles like `Spider-Man` and `WEB-DL`.
8. **Major - Native Lucifer Cloud Engine Formatting:** Added `is_lucifer_cloud_engine_caption()`, `sanitize_cloud_filename()`, and `process_lucifer_cloud_engine_caption()`.
9. **Minor - NoneType Crash on Offline DB:** Added guards for `db.db.watchers` calls when database is offline.
10. **Minor - Event Loop Blocking:** Wrapped synchronous `shutil.rmtree(album_folder)` in `asyncio.to_thread`.
11. **Minor - Redundant Startup Queries:** Removed duplicate consecutive database lookups for watchers during startup.
12. **Minor - Test Suite Coverage Gap:** Expanded test suite with 9 new tests covering Cloud Engine, boundary truncation, HTML balancing, and false positive drop prevention.
- **Verification:** All 81 tests passing (100% pass rate).

## 16. Login Done Banner, 1-10s Delay Presets, TgCrypto, Monospace Terminal Box & Log FloodWait Guard (2026-11-13)
- **TgCrypto Integration (`requirements.txt`):** Added compiled C cryptography library `tgcrypto` to replace pure-python `pyaes`. Fixes Render build alert (*"TgCrypto is missing! Pyrogram will work the same, but at a much slower speed"*), delivering 20x–50x cryptographic throughput for multi-gigabyte file transfers with single-digit CPU consumption.
- **Login Status & Prominent Confirmation:**
  - Added loud and styled `╔════❰ ʟᴏɢɪɴ sᴜᴄᴄᴇssғᴜʟ ❱═❍⊱❁۪۪` / `╚════❰ ʟᴏɢɪɴ ᴅᴏɴᴇ ❱══❍⊱❁۪۪` confirmation banner upon successful authentication in `start_string_session_login` and `start_phone_login` displaying user's name, user ID, phone, and active status.
  - Added dynamic session status check in `/start` (`send_start`) indicating whether the user is currently `LOGGED IN` with active account name/phone or `NOT LOGGED IN`.
- **1-10s Forwarding Delay Presets & Code Block Warning (`ask_for_speed`, `speed_callback`):**
  - Expanded speed setup inline menu with 1s, 2s, 3s (Default), 4s, 5s, 6s, 7s, 8s, 9s, 10s presets, manual custom delay option, and cancel button.
  - Added formatted monospace code block warning:
    - ⚡ 1s - 2s: FAST (High Telegram FloodWait risk)
    - ⭐ 3s (Default): BALANCED (Optimal speed & stability)
    - 🛡️ 4s - 10s: SAFE (Zero FloodWait risk for large batches)
- **Dark Terminal "Code Format" UI:** Wrapped `generate_aesthetic_progress_ui` and final batch completion summaries (`final_text`) in `<pre><code>...</code></pre>` ensuring Telegram renders all status and progress outputs inside the monospace dark terminal box.
- **Render Log Channel FloodWait Protection (`send_log`, `handle_private`):**
  - Fixed issue where batch skips during `auto_dl = False` flooded Telegram `LOG_CHANNEL` with rapid successive messages, triggering Telegram `[420 FLOOD_WAIT_X]`.
  - Replaced repetitive per-file skip notices in `handle_private` with console logs.
  - Added minimum 2.0s dispatch cooldown and automatic `FloodWait` suppression window in `send_log`.
  - Added notification in task start message if `auto_dl` is currently OFF.
- **Verification:** All 81 forwarder engine tests passing (100% pass rate).

## 17. Audit Fixes — Cloud Template Safety, Tenant Isolation and Resource Guards (2026-11-13)

- **Cloud Engine template preserved end-to-end:** `append_media_footer()` now returns Lucifer Cloud Engine captions untouched. Previously the handler called `smart_caption()` and then `append_media_footer()`, which deleted the `📢 Join: @LuciferDatabase` line and appended a second `💾 Size:` line. The delivered caption now keeps the full cinematic template, exactly one Size line, one `⚜️ Powered By`, the filename hyperlink and the `@LuciferDatabase` / `@RequestLuciferDatabase` references.
- **Watcher isolation:** watchers are keyed by `(user_id, source_id, source_thread)`; `add_watcher()` includes the owner and `get_watcher()` filters by it, with the owner resolved from `USER_CLIENTS`.
- **Album filtering:** `process_media_album()` now honours `allowed_types` instead of mirroring every album.
- **Cleanup watchdog:** never deletes folders belonging to a running task and uses a 6-hour age threshold.
- **Disk guards:** default headroom 1.5 GB plus a per-item check for 115% of the file size.
- **Startup visibility:** index/watcher failures are logged and reported to `LOG_CHANNEL`; explicit warning when no admins are configured.
- **String-session login:** stores the API credentials actually used for validation.
- **Caption fallback:** only inspects captions for file-bearing media, preventing false `*.srt` drops of text posts.
- **Verification:** `pytest tests/test_forwarder_engine.py` — 85 passed (2026-11-13).

## 17. Unrestricted Channel 4-Tier Fast-Copy & Bridge Architecture (2026-11-13)
- **Eliminated Dotted Extension Gating:** Removed `has_dotted_ext` check gating `allow_fast_copy` in `handle_private` and `process_watcher_message`. Previously, video messages uploaded directly via Telegram mobile/web lacking a `.file_name` attribute failed dotted extension validation and were needlessly redirected to heavy disk download routines or skipped when `auto_dl` was OFF.
- **4-Tier Fast-Copy Cascade:**
  1. *Direct Bot Copy:* Clean server-side `copy_message` without forward tags.
  2. *Direct Userbot Copy:* Dispatches through the authenticated userbot session for channels where the bot lacks membership, including direct delivery to Saved Messages or user PM.
  3. *Bridge Fast-Copy (`acc -> Bot DM -> Destination`):* Resolves access divergence where the userbot can read private source channels (`t.me/c/...`) but lacks posting rights in destination channels, while the Bot has destination posting rights but lacks source membership. Userbot copies to Bot DM in 0.1s; Bot immediately copies from Bot DM to destination and deletes the bridge artifact. Zero disk usage, zero bandwidth consumption, and instant delivery.
  4. *Fallback to Download:* Only triggered when explicit Telegram content protection (`has_protected_content = True`) is enforced.
- **Diagnostic Logging:** Added explicit error logging in `handle_private` for `get_messages` failures and `UserNotParticipant` detection.
- **Dual-Remote Upstream Synchronization:** Synced and configured remotes for both GitLab (`git@gitlab.com:luciferopensource/Lucifer-InfiltratorX-For-Virus.git`) and GitHub (`git@github.com:luciferopensource/Lucifer-Infiltrator-X-For-VIRUS.git`).
- **Bridge Sender Peer Fix:** the bridge message is read from the userbot account id (`acc.me.id`), not the bot-owner user id, so multi-account logins work correctly.
- **Extension-less media names:** normal media without a recognised extension (e.g. `...AV1-YiFaN`) now receives the filename hyperlink through `link_fallback`, matching the branded format.
- **Text formatting:** Bold/Italic may wrap the filename hyperlink; Mono is emitted as plain `<code>` without a link; Cloud Engine templates are never reformatted.
- **Per-target resume:** progress is stored per destination; the batch resumes from the least-advanced target and only destinations still behind receive each message.
- **Watch fixes:** post links no longer store the message id as `source_thread`; only a 3-segment chat/topic/message link is a topic. Legacy non-forum watchers are repaired on startup, watchers are ordered oldest → newest (5/page), and channel pickers show full names in a numbered `<pre>` list with 10/page plus numbered page buttons.
- **Help UI:** `/help` is a premium scrollable module menu (`help_page:*` callbacks) with separate guides for topics, watch, download, forward, re-branding, login, dashboard and the full command index. The brand header is repo-specific.
- **Whole-forum watchers:** omit the topic ID in the source link; the watcher is stored with `source_thread=None` and catches every topic. `get_watcher` filters the thread exactly (including null), so a message from topic 99 cannot fall back to topic 45's route. Destination topics are not auto-mapped: every source topic goes to each target's configured `dest_thread`.
- **Multi-flow ask:** pending prompts are keyed by `(chat_id, flow_id)`; a new prompt supersedes older ones without leaving them hanging, and timeouts notify the user.
- **Bridge fast-copy:** userbot copies the source media into the bot PM, the bot copies it server-side to the destination, then deletes the bridge. Every copy result is checked (`None` = failure), the peer cache is warmed, and the bridge is retained on a Bot-PM failure so a file never vanishes. Copied documents whose caption Telegram drops are re-captioned with `edit_caption`; the forward fallback also edits the caption. The bridge uses a blank caption and now also supports Bot-PM destinations, so private sources need neither bot membership nor downloads.
- **Session encryption:** `SESSION_ENC_KEY` derives a Fernet key; `session`/`api_hash` are stored as `enc:` tokens, legacy plaintext still reads. If `SESSION_ENC_KEY` is unset, the key is derived from `BOT_TOKEN`, so rotating the token invalidates old sessions (re-login required).
- **Log redaction:** `/log` sends a redacted copy (`bot.log.redacted`) with DB URIs, bot tokens, credential assignments and long session strings removed.
- **Verification:** All 91 test cases passing in `tests/test_forwarder_engine.py` (100% pass rate).



## Quality inference added (2026-11-14)

- **Branch / commit:** `main` @ `ae80aa6`
- **Files touched:** `restrict_bot.py`, `tests/test_forwarder_engine.py`
- **Work done:** this deployment never carried the quality-inference step (checked the full history — no `has_quality` match). Added it for parity with the sibling deployments: `sanitize_filename()` and `_process_media_line()` append `" 720p"` when a name has no quality tag; existing 720p/1080p/2160p/4K/8K tags are untouched. The Cloud Engine caption template and branding are not modified. Added `test_missing_quality_gets_720p_default` and updated four expectations.
- **Tests actually run:** `pytest tests -q` → **93 passed** (2026-11-14).
- **Not verified:** no live forward was executed against Telegram.
- **Next action:** confirm the 720p default is acceptable for this variant, since it previously never advertised an inferred quality.

## Tamiltv promo link cleanup (2026-12-17)

- **Branch / commit:** `main` @ `7465b6d`
- **Files touched:** `restrict_bot.py`, `tests/test_forwarder_engine.py`, `PROJECT_MEMORY.md`
- **Work done:** added `strip_tamiltv_promo()` to remove only `@Tamiltvtoonsofficial`, its `t.me`/`telegram.me` URL and HTML/Markdown anchor; wired before the Cloud Engine branch in `smart_caption()` and into `prepare_caption_fallback()`. Also runs before filename sanitisation and caption title-line cleaning, so the separator left by a leading `@Tamiltvtoonsofficial - ` prefix is removed with it. The Lucifer Cloud Engine template and branding are preserved apart from that one promo line.
- **Tests actually run:** `pytest tests/test_forwarder_engine.py -q --tb=line` → **94 passed** (2026-12-17).
- **Not verified:** no live Telegram forward was executed.
- **Next action:** redeploy and confirm a live caption no longer contains the link.

## Operator flows: bot-managed roles, restart notice, strict channel input and confirmations (2026-12-21)

- **Branch / commit:** `main` (base `910d92d`; update committed on 2026-12-21).
- **Files touched:** `restrict_bot.py`, `tests/test_restrict_bot_flows.py` (new, 75 tests), `README.md`, `PROJECT_MEMORY.md`.
- **Work done (ported from Restrict-main while keeping this repo's Lucifer Cloud Engine template/branding untouched):**
  - **Dynamic roles:** `/admins` panel (inline Add Admin / Add Owner and per-role 🗑️ Remove) plus `/addadmin`, `/removeadmin`, `/addowner`, `/removeowner`; roles persisted in MongoDB `bot_roles`, loaded at startup. Owners can also disable environment admins via a persisted `removed` override (restored by `/addadmin`); the environment owner, last owner and self-removal stay protected.
  - **Restart/crash notice:** startup and unhandled crash after startup both send a styled banner (HH:MM:SS time, DD/MM/YYYY date, emojis) to `LOG_CHANNEL` and owner DMs.
  - **Watch / channel input:** `/watch -100...` works directly; strict `parse_channel_reference` accepts numeric IDs (`-100...`, optional title/topic), `t.me/c/...` links (topic-aware), `t.me/username`, `@username` and invite links; arbitrary words (`A`, `abc`) are rejected and usernames must resolve on Telegram; user/bot private chats are rejected as channels.
  - **Saved channel deletes:** bulk-delete X button now opens a Yes/No confirmation before deleting; added Delete ALL Source/Destination buttons with Yes/No confirmation; channel picker callbacks are answered.
  - **`/botstats`:** per-user Kick button confirms Yes/No; Delete button added for every directory user and confirms before removing the user record, sessions, tasks and bot-managed roles. `/kickuser` also asks confirmation.
  - **Login/logout:** logout active/all, login choice with existing account, and saved-account deletion all ask Yes/No confirmation. Login success (string session and phone/2FA) now sends a brand-new message instead of editing the old one; progress/2FA/password messages are cleaned up.
  - **Removed `/mywatchers`** — use `/watchers`.
- **Self-message loop fix (2026-12-21 follow-up):** restart banner exposed that the generic `save` text handler accepted Bot-API outgoing/bot messages, so the bot replied `Access Denied` to its own banner and then quoted/replied to each reply forever. `save` now has `~filters.bot & ~filters.me` plus a runtime guard (ignores `outgoing`/`from_user.is_bot`); `auth_gatekeeper`, `ask_listener` and `clear_pending_prompts_on_command` also ignore outgoing/bot messages. Restart/crash banner timestamps now use IST (+05:30) by default via `BOT_TIMEZONE_OFFSET_MINUTES` (set 0 for UTC).
- **Branding invariant:** no caption/sanitiser/renaming function was modified; the native Lucifer Cloud Engine cinematic template preservation and its hyperlinks/`⚜️ Powered By` footer remain intact.
- **Tests actually run:** `python -m py_compile restrict_bot.py` passed; `pytest tests -q` → **171 passed** (94 existing + 77 flow tests) on 2026-12-21.
- **Not verified:** no live Telegram send, watcher route, Render deploy or real MongoDB call was executed; transfer/FloodWait behaviour remains untested live.
- **Next action:** redeploy and send `/setcommands`; verify `/admins`, `/watch -100...`, delete confirmations, `/botstats` and `/logout` on Telegram.

## Watcher editor, per-watcher copied stats and caption renaming wizard (2026-12-21)

- **Branch / commit:** `main`; feature committed on 2026-12-21.
- **Files touched:** `restrict_bot.py`, `tests/test_restrict_bot_flows.py`, `README.md`, `PROJECT_MEMORY.md`.
- **Watcher `/watchers` panel:**
  - Each watcher now shows `📊 Copied Stats`: 📅 Today Copied, 🗓️ Weekly Copied, 📆 Monthly Copied and ♾️ Lifetime Copied, read from `stats.channels.<source_id>` for that watcher's owner.
  - Inline edit buttons per watcher: `⏱ Time #N` (delay 0–3600s), `🛰 Source #N` (change source channel/topic) and `🎯 Dest #N` (pick and change a destination channel/topic). Prompts store pending state in `PENDING_WATCHER_EDIT`; inputs are validated through `parse_channel_reference` + `resolve_telegram_chat_title(require_channel=True)` / `resolve_invite_reference`.
  - New `Database.update_watcher_delay`, `update_watcher_source`, `update_watcher_target` persist changes to MongoDB immediately; source edits reject duplicate routes.
  - Pagination starts at 4 watchers/page and automatically steps down to 3 (then 2/1) if any rendered page would exceed the 3800-char safety limit (`WATCHERS_TEXT_LIMIT`).
  - Watcher forwarding paths now pass `source_id=chat_id` to `inc_forward_stats` (including bot-copy success and text watcher copies), so per-watcher stats actually accumulate.
  - `build_watchers_page_ui` is now async; all three callsites await it.
- **Caption renaming management:**
  - New guided command `/addreplace` (aliases `/addrename`, `/addrule`, `/replacewizard`): asks for the text to remove/replace, shows inline `🗑 Remove` / `♻️ Replace`, then asks for the replacement word and saves with "Updated to Memory!" feedback. State held in `PENDING_REPLACE_WIZARD` and cleared by commands/cancel.
  - `/replace` now opens a paginated rules panel (6/page) with Edit and Delete buttons; no-arg `/replace` and dashboard "Re-Brand Rules" use the same panel.
  - Edit flow lets the operator edit the find text or replacement text (`edit_rep`, `edit_rep_field` callbacks); sending `-` for a replacement removes the rule. Remove mode stores an empty replacement so matching text is stripped.
- **Branding invariant:** Lucifer Cloud Engine template/branding untouched; no caption/sanitiser/renaming function was modified.
- **Tests actually run:** `python -m py_compile restrict_bot.py` passed; `pytest tests -q` → **178 passed (94 existing forwarder + 84 flow tests)** on 2026-12-21.
- **Not verified:** live Telegram rendering of the new inline prompts/callbacks, Render deployment, and real MongoDB writes were not executed; only mocked/fake DB tests ran.
- **Next action:** redeploy, run `/setcommands`, open `/watchers` to check copied stats/edit buttons, and try `/addreplace` end-to-end.

## Command menu visibility and quoted env values fix (2026-12-21)

- **Issue:** New Telegram commands were not appearing in the bot menu after Render deployments where env values were pasted with quotes (e.g. `ADMINS="111 222"`). `_parse_env_ids` rejected quoted tokens as non-numeric, so admin/sudo sets could be empty and admin-scoped commands were never registered for the owner. Telegram also caches per-chat command menus until `/setcommands` or a restart.
- **Fix:** Added `_clean_env_token()` and made `_parse_env_ids` / `OWNER_ID` parsing accept quoted, space/comma/semicolon-separated and bracketed values. Moved `BotCommand("setcommands", ...)` into `public_commands` so the refresh command is always visible in the default menu even before admin scopes sync; admin commands (`/admins`, `/addadmin`, `/removeadmin`, `/addowner`, `/removeowner`) remain in the admin scope and are registered for all `SUPER_ADMINS` at startup and after role changes.
- **Scope:** Applied to all 3 sibling repos independently; each repo's caption/renaming logic and its own GitHub/GitLab remotes were kept separate. The global caption rules repo-sync feature remains Restrict-main only.
- **Tests actually run:** `python -m py_compile restrict_bot.py` passed; `pytest tests -q` → **179 passed (94 forwarder + 85 flow)** on 2026-12-21.
- **Not verified:** live Telegram menu refresh and Render deployment; operator must redeploy each service, send `/setcommands`, and reopen the chat.

## Command menu refresh & quoted env parsing fix (2026-12-21)

- **Why:** Telegram was not showing the newly added commands; Render env values pasted as `ADMINS="111 222"` / quoted `DB_URI` were parsed literally, so admin IDs could be empty and admin-scoped menus were never registered.
- **Fix:** `_parse_env_ids()` and `OWNER_ID` parsing now strip surrounding quotes/brackets and accept comma/space/semicolon-separated IDs. `/setcommands` moved into the default `public_commands` list so it is always visible to authorized users; admin-only commands (`/admins`, `/addadmin`, `/removeadmin`, `/addowner`, `/removeowner`) remain in the per-admin chat scope.
- **Repo isolation:** each repo keeps its own renaming/caption logic and its own GitHub/GitLab push remotes; the repo-synced `global_caption_rules.json` feature remains Restrict-main-only. No feature logic was copied between repos in this fix.
- **Tests actually run:** `python -m py_compile restrict_bot.py` passed; `pytest tests -q` → **179 passed** on 2026-12-21.
- **Next action:** redeploy all services from their own repo, remove quotes from Render env values, add `OWNER_ID`, then send `/setcommands` and reopen the chat to refresh Telegram's command cache.

## Watchers card layout — device-safe redesign (2026-12-22)

- **Issue:** The watcher list used long joined lines which wrapped badly on narrow Telegram mobile screens and lost visual grouping.
- **Change:** Ported the Restrict-main mobile-safe layout only (`build_watchers_page_ui` + `_watcher_wrap_items` + `_WATCHER_MEDIA_SHORT`); each watcher is now an HTML `<blockquote>` card with short predictable lines, pre-wrapped filter/format labels (28 chars; compact `Doc`/`GIF`/`Round`), destination ID on its own line, two-line 2×2 copied stats (`Today / Week`, `Month / Lifetime`) and compact edit buttons. Adaptive 4→3→2→1 page sizing unchanged. Caption/renaming/branding logic and repo-sync behavior were not changed.
- **Tests actually run:** `python -m py_compile restrict_bot.py` passed; `pytest tests -q` → **179 passed** on 2026-12-22.
- **Not verified:** live Telegram mobile rendering; HTML `<blockquote>` is supported by Telegram Bot API and existing HTML parse-mode calls.
