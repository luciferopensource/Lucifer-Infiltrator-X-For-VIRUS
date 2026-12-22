# -*- coding: utf-8 -*-
"""Regression tests for operator flows: watch IDs, channel validation, delete/kick
confirmations, dynamic roles, login/logout confirmations and login banner delivery."""
import asyncio
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest


# Initialize event loop for Pyrofork/Pyrogram imports on Python 3.10-3.14+
try:
    loop = asyncio.get_running_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

import restrict_bot as rb


# ---------------------------------------------------------------------------
# Helpers / fakes
# ---------------------------------------------------------------------------
class FakeReply:
    def __init__(self, tracker=None, text=""):
        self.id = 777
        self.text = text
        self.tracker = tracker if tracker is not None else []
        self.deleted = False
        self.edits = []
        self.replies = []

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))
        self.tracker.append(("edit", text, kwargs))
        self.text = text

    async def edit(self, text, **kwargs):
        await self.edit_text(text, **kwargs)

    async def delete(self):
        self.deleted = True
        self.tracker.append(("delete", self.id))

    async def reply(self, text, **kwargs):
        if isinstance(self.tracker, list):
            self.tracker.append(("reply", text))
        return FakeReply(self.tracker, text)


class FakeMessage:
    def __init__(self, text="", user_id=999, tracker=None):
        self.id = 1
        self.text = text
        self.caption = None
        self.command = text.split() if text.startswith("/") else []
        self.from_user = SimpleNamespace(id=user_id, first_name="Tester", is_bot=False)
        self.chat = SimpleNamespace(id=user_id, type=rb.enums.ChatType.PRIVATE)
        self.tracker = tracker if tracker is not None else []
        self.replies = []
        self.deleted = False

    async def reply(self, text, **kwargs):
        self.replies.append((text, kwargs))
        self.tracker.append(("reply", text))
        return FakeReply(self.tracker, text)

    async def delete(self):
        self.deleted = True
        self.tracker.append(("delete", self.id))


class FakeCallbackQuery:
    def __init__(self, data, pattern, user_id=999):
        self.data = data
        self.from_user = SimpleNamespace(id=user_id, first_name="Tester", is_bot=False)
        self.message = FakeReply()
        self.matches = [re.match(pattern, data)]
        self.answers = []

    async def answer(self, text=None, **kwargs):
        self.answers.append((text, kwargs))


def _callbacks(markup):
    out = []
    for row in markup.inline_keyboard:
        for btn in row:
            out.append(btn.callback_data or "")
    return out


# ---------------------------------------------------------------------------
# Strict channel reference parsing (FIX 3 & FIX 1 watch input)
# ---------------------------------------------------------------------------
class TestChannelReferenceParser:
    @pytest.mark.parametrize("raw, expected", [
        ("-1001234567890", (-1001234567890, None, None)),
        ("-1001234567890 My Backup Channel", (-1001234567890, None, "My Backup Channel")),
        ("-1001234567890/45", (-1001234567890, 45, None)),
        ("-1001234567890 45", (-1001234567890, 45, None)),
        ("https://t.me/c/1234567890", (-1001234567890, None, None)),
        ("https://t.me/c/1234567890/45", (-1001234567890, 45, None)),
        ("https://t.me/mychannelusername", ("mychannelusername", None, None)),
        ("@mychannelusername", ("mychannelusername", None, None)),
        ("@mychannelusername My Custom Title", ("mychannelusername", None, "My Custom Title")),
        ("1234567890", (-1001234567890, None, None)),
    ])
    def test_valid_formats(self, raw, expected):
        ref = rb.parse_channel_reference(raw)
        assert ref["error"] is None
        assert (ref["chat_id"], ref["thread_id"], ref["custom_title"]) == expected
        assert rb.parse_channel_input(raw) == expected

    @pytest.mark.parametrize("raw", [
        "A", "ab", "abc", "asdf", "hello world", "my friend",
        "-12345", "https://example.com/channel", "t.me/",
        "t.me/b/somebot/123", "t.me/c/abc", "t.me/",
        "12345", "https://t.me/c/abc", "https://t.me/+x",
    ])
    def test_garbage_rejected(self, raw):
        ref = rb.parse_channel_reference(raw)
        assert ref["error"] is not None
        assert ref["chat_id"] is None
        assert rb.parse_channel_input(raw) == (None, None, None)
        assert rb.is_destination_channel_input(raw) is False

    def test_watch_post_link_is_not_a_topic(self):
        # Watch mode keeps the post-link rule: /c/chat/message is NOT a topic.
        ref = rb.parse_channel_reference("https://t.me/c/1234567890/45", short_private_topic=False)
        assert ref["chat_id"] == -1001234567890
        assert ref["thread_id"] is None
        # 3-segment chat/topic/message link does carry the topic.
        ref2 = rb.parse_channel_reference("https://t.me/c/1234567890/45/67", short_private_topic=False)
        assert ref2["thread_id"] == 45

    def test_watch_numeric_id_with_topic(self):
        ref = rb.parse_channel_reference("-1001234567890/45", short_private_topic=False)
        assert ref["chat_id"] == -1001234567890
        assert ref["thread_id"] == 45


# ---------------------------------------------------------------------------
# Restart / crash banner
# ---------------------------------------------------------------------------
class TestRestartNotice:
    def test_restart_banner_has_time_date_and_style(self):
        text = rb.build_restart_notice(now=datetime(2026, 12, 21, 14, 5, 33), kind="restart")
        assert "14:05:33" in text
        assert "21/12/2026" in text
        assert "🔄" in text and "🕒" in text and "📅" in text
        assert "ʙᴏᴛ ʀᴇsᴛᴀʀᴛᴇᴅ" in text
        assert "ONLINE &amp; ACTIVE" in text

    def test_crash_banner_escapes_detail(self):
        text = rb.build_restart_notice(now=datetime(2026, 12, 21, 2, 3, 4), kind="crash", detail="<boom> & crash")
        assert "02:03:04" in text and "21/12/2026" in text
        assert "CRASHED" in text
        assert "&lt;boom&gt; &amp; crash" in text

    def test_restart_notice_recipients_are_owners(self, monkeypatch):
        monkeypatch.setattr(rb, "ENV_OWNER_IDS", {111})
        monkeypatch.setattr(rb, "DYNAMIC_OWNERS", {222})
        monkeypatch.setattr(rb, "DYNAMIC_ADMINS", {333})
        monkeypatch.setattr(rb, "ENV_SUPER_ADMINS", {111, 444})
        assert rb._restart_notice_recipients() == {111, 222}

    def test_restart_banner_default_uses_configured_timezone(self, monkeypatch):
        import datetime as _dt
        fixed_utc = _dt.datetime(2026, 12, 20, 22, 31, 45, tzinfo=_dt.timezone.utc)
        class FakeDateTime:
            @staticmethod
            def now(tz=None):
                return fixed_utc if tz else fixed_utc.replace(tzinfo=None)
        monkeypatch.setattr(rb, "datetime", SimpleNamespace(
            datetime=FakeDateTime, timezone=_dt.timezone, timedelta=_dt.timedelta
        ))
        monkeypatch.setattr(rb, "BOT_TIMEZONE_OFFSET_MINUTES", 330)
        text = rb.build_restart_notice()
        assert "Restart Time: 04:01:45" in text
        assert "Date: 21/12/2026" in text


class TestSelfMessageLoopGuard:
    def test_save_ignores_bot_and_outgoing_messages(self):
        bot_msg = FakeMessage("Access denied...", user_id=123)
        bot_msg.from_user.is_bot = True
        asyncio.run(rb.save(None, bot_msg))
        assert bot_msg.replies == []

        out_msg = FakeMessage("plain text", user_id=456)
        out_msg.outgoing = True
        asyncio.run(rb.save(None, out_msg))
        assert out_msg.replies == []


# ---------------------------------------------------------------------------
# Dynamic owner/admin roles
# ---------------------------------------------------------------------------
class FakeRolesDB:
    def __init__(self):
        self.db = self  # non-None marker
        self.roles = {}

    async def add_bot_role(self, uid, role, added_by=None):
        self.roles[int(uid)] = role
        return True

    async def remove_bot_role(self, uid):
        return self.roles.pop(int(uid), None) is not None

    async def get_bot_roles(self):
        return [{"user_id": k, "role": v} for k, v in self.roles.items()]


class TestDynamicRoles:
    def _isolate_sets(self, monkeypatch):
        monkeypatch.setattr(rb, "ENV_OWNER_IDS", {100})
        monkeypatch.setattr(rb, "ENV_SUPER_ADMINS", {100, 200})
        monkeypatch.setattr(rb, "ENV_AUTH_USERS", {100, 200})
        monkeypatch.setattr(rb, "DYNAMIC_OWNERS", set())
        monkeypatch.setattr(rb, "DYNAMIC_ADMINS", set())
        monkeypatch.setattr(rb, "REVOKED_ENV_ADMINS", set())
        monkeypatch.setattr(rb, "SUPER_ADMINS", set())
        monkeypatch.setattr(rb, "AUTH_USERS", set())

        async def _noop(*a, **k):
            return True

        monkeypatch.setattr(rb, "register_bot_commands", _noop)

        async def _log(*a, **k):
            return None

        monkeypatch.setattr(rb, "send_log", _log)
        rb._sync_role_memory()

    def test_promote_demote_owner_and_admin(self, monkeypatch):
        self._isolate_sets(monkeypatch)
        fake_db = FakeRolesDB()
        monkeypatch.setattr(rb, "db", fake_db)

        async def scenario():
            # env owner and env admin are detected
            assert rb.is_owner(100) is True
            assert rb.is_owner(200) is False
            assert rb.is_admin(200) is True
            assert rb.is_admin(300) is False
            assert rb.is_authorized(300) is False

            # add admin 300
            ok, msg = await rb.promote_dynamic_role(300, "admin", added_by=100)
            assert ok and "admin" in msg
            assert rb.is_admin(300) and rb.is_authorized(300)
            assert fake_db.roles[300] == "admin"

            # upgrade 300 to owner
            ok, _ = await rb.promote_dynamic_role(300, "owner", added_by=100)
            assert ok
            assert rb.is_owner(300) and rb.is_admin(300)
            assert fake_db.roles[300] == "owner"
            assert 300 not in rb.DYNAMIC_ADMINS and 300 in rb.DYNAMIC_OWNERS

            # cannot remove owner while still owner role via admin route
            ok, _ = await rb.demote_dynamic_role(300, "admin", actor_id=100)
            assert ok is False

            # owner cannot remove self as owner
            ok, _ = await rb.demote_dynamic_role(300, "owner", actor_id=300)
            assert ok is False

            # env owner protected
            ok, _ = await rb.demote_dynamic_role(100, "owner", actor_id=300)
            assert ok is False

            # env admin can be disabled from the bot via persisted "removed" override
            ok, msg = await rb.demote_dynamic_role(200, "admin", actor_id=100)
            assert ok is True and "disabled" in msg
            assert rb.is_admin(200) is False and rb.is_authorized(200) is False
            assert fake_db.roles[200] == "removed"
            assert 200 in rb.REVOKED_ENV_ADMINS
            # cannot disable twice
            ok, _ = await rb.demote_dynamic_role(200, "admin", actor_id=100)
            assert ok is False
            # re-adding restores the env admin (clears override row)
            ok, _ = await rb.promote_dynamic_role(200, "admin", added_by=100)
            assert ok is True
            assert rb.is_admin(200) and rb.is_authorized(200)
            assert 200 not in fake_db.roles and 200 not in rb.REVOKED_ENV_ADMINS
            # already-active env admin still cannot be added as dynamic duplicate
            ok, _ = await rb.promote_dynamic_role(200, "admin", added_by=100)
            assert ok is False

            # demote dynamic owner
            ok, _ = await rb.demote_dynamic_role(300, "owner", actor_id=100)
            assert ok is True
            assert rb.is_admin(300) is False and rb.is_authorized(300) is False
            assert 300 not in fake_db.roles

        asyncio.run(scenario())

    def test_load_dynamic_roles_restores_db_roles(self, monkeypatch):
        self._isolate_sets(monkeypatch)
        fake_db = FakeRolesDB()
        fake_db.roles = {301: "owner", 302: "admin", 200: "removed"}
        monkeypatch.setattr(rb, "db", fake_db)

        owners, admins = asyncio.run(rb.load_dynamic_roles())
        assert owners == 1 and admins == 1
        assert rb.is_owner(301) and rb.is_admin(301) and rb.is_authorized(301)
        assert rb.is_admin(302) and rb.is_authorized(302)
        # Removed override disables the env admin on startup
        assert rb.is_admin(200) is False and rb.is_authorized(200) is False
        assert rb.REVOKED_ENV_ADMINS == {200}

    def test_env_owner_new_owner_cannot_break_last_owner(self, monkeypatch):
        self._isolate_sets(monkeypatch)
        monkeypatch.setattr(rb, "ENV_OWNER_IDS", set())
        monkeypatch.setattr(rb, "DYNAMIC_OWNERS", {300})
        monkeypatch.setattr(rb, "REVOKED_ENV_ADMINS", set())
        fake_db = FakeRolesDB()
        fake_db.roles = {300: "owner"}
        monkeypatch.setattr(rb, "db", fake_db)
        rb._sync_role_memory()
        ok, msg = asyncio.run(rb.demote_dynamic_role(300, "owner", actor_id=100))
        assert ok is False
        assert "remain" in msg


# ---------------------------------------------------------------------------
# Watch command direct numeric ID (FIX 1)
# ---------------------------------------------------------------------------
class FakeWatchDB:
    def __init__(self):
        self.saved = []

    async def save_channel(self, **kwargs):
        self.saved.append(kwargs)


class TestWatchSetupDirectId:
    def test_watch_accepts_numeric_channel_id(self, monkeypatch):
        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "PENDING_TASKS", {})
        fake_db = FakeWatchDB()
        monkeypatch.setattr(rb, "db", fake_db)

        async def fake_resolve(client, user_id, channel_id, require_channel=False):
            assert require_channel is True
            assert int(channel_id) == -1001234567890
            return int(channel_id), "My Source Channel", False, None

        async def fake_restriction(user_id, link_text):
            assert "-1001234567890" not in link_text  # canonical t.me/c link is used
            assert link_text.startswith("https://t.me/c/1234567890")
            return False, "🔓 Source is PUBLIC/UNRESTRICTED"

        monkeypatch.setattr(rb, "resolve_telegram_chat_title", fake_resolve)
        monkeypatch.setattr(rb, "check_link_restriction", fake_restriction)

        async def scenario():
            msg = FakeMessage("/watch -1001234567890", user_id=999)
            await rb.watch_setup(client=None, message=msg)
            pending = rb.PENDING_TASKS[999]
            assert pending["source_chat_id"] == -1001234567890
            assert pending["source_thread_id"] is None
            assert pending["source_title"] == "My Source Channel"
            await asyncio.sleep(0.01)
            assert any(s["channel_id"] == -1001234567890 for s in fake_db.saved)
            assert not any("Invalid Watch Source" in text for text, _ in msg.replies)

        try:
            asyncio.run(scenario())
        finally:
            rb.PENDING_TASKS.clear()

    def test_watch_rejects_garbage_word(self, monkeypatch):
        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "PENDING_TASKS", {})
        msg = FakeMessage("/watch A", user_id=999)
        asyncio.run(rb.watch_setup(client=None, message=msg))
        assert any("Invalid Watch Source" in text for text, _ in msg.replies)
        assert 999 not in rb.PENDING_TASKS


# ---------------------------------------------------------------------------
# Add-channel validation gate (FIX 3)
# ---------------------------------------------------------------------------
class TestAddChannelValidation:
    def test_plain_letter_is_rejected_without_db_save(self, monkeypatch):
        saved = []

        class FakeDB:
            async def save_channel(self, **kw):
                saved.append(kw)

        monkeypatch.setattr(rb, "db", FakeDB())
        msg = FakeMessage("A", user_id=999)
        asyncio.run(rb.process_add_channel_submission(None, msg, "A", channel_type="source"))
        assert saved == []
        assert any("Invalid Channel Input" in text for text, _ in msg.replies)

    def test_unresolvable_username_is_rejected_without_saving(self, monkeypatch):
        saved = []

        class FakeDB:
            async def save_channel(self, **kw):
                saved.append(kw)

        async def fake_resolve(*a, **k):
            return "notarealchannel", None, False, "USERNAME_NOT_OCCUPIED"

        monkeypatch.setattr(rb, "db", FakeDB())
        monkeypatch.setattr(rb, "resolve_telegram_chat_title", fake_resolve)

        async def scenario():
            msg = FakeMessage("", user_id=999)
            tracker = msg.tracker
            await rb.process_add_channel_submission(None, msg, "@notarealchannel", channel_type="source")
            # status msg is FakeReply created by msg.reply; inspect its edit
            # replies track via tracker list
            return msg, tracker

        msg, tracker = asyncio.run(scenario())
        assert saved == []
        texts = [t for kind, t, *_ in tracker if kind == "edit"]
        assert any("Channel Not Found on Telegram" in t for t in texts)


# ---------------------------------------------------------------------------
# Channel delete confirmations + DB filters (FIX 2)
# ---------------------------------------------------------------------------
class FakeSavedChannelsCollection:
    def __init__(self, docs=None):
        self.docs = docs or []
        self.delete_one_queries = []
        self.delete_many_queries = []

    async def delete_one(self, query):
        self.delete_one_queries.append(query)
        return SimpleNamespace(deleted_count=1)

    async def delete_many(self, query):
        self.delete_many_queries.append(query)
        return SimpleNamespace(deleted_count=len(self.docs))


class TestSavedChannelDelete:
    def test_delete_queries_use_canonical_filters(self):
        db_obj = rb.Database.__new__(rb.Database)
        collection = FakeSavedChannelsCollection(docs=[{"channel_id": -1001234567890}])
        db_obj.db = SimpleNamespace(saved_channels=collection)

        assert asyncio.run(db_obj.delete_saved_channel(42, -1001234567890, thread_id=None, channel_type="dest")) is True
        q = collection.delete_one_queries[-1]
        assert q["user_id"] == 42
        assert q["channel_id"] == -1001234567890
        assert q["thread_id"] is None
        assert q["channel_type"] == {"$in": ["dest", None]}

        asyncio.run(db_obj.delete_saved_channel(42, -1001234567890, thread_id=45, channel_type="source"))
        q2 = collection.delete_one_queries[-1]
        assert q2["thread_id"] == 45 and q2["channel_type"] == "source"

        removed = asyncio.run(db_obj.delete_all_saved_channels(42, "dest"))
        assert removed == 1
        q3 = collection.delete_many_queries[-1]
        assert q3["user_id"] == 42 and q3["channel_type"] == {"$in": ["dest", None]}

        asyncio.run(db_obj.delete_all_saved_channels(42, "source"))
        q4 = collection.delete_many_queries[-1]
        assert q4["channel_type"] == "source"

    def test_bulk_delete_mode_has_delete_all_and_single_buttons(self):
        channels = [
            {"channel_id": -1001234567890, "channel_title": "My Channel", "thread_id": None, "channel_type": "dest"},
        ]
        text, markup = rb.build_channel_memory_ui(channels, page=1, mode="dest_delete", channel_type="dest")
        cbs = _callbacks(markup)
        assert "ch_del:-1001234567890:0:1:dest" in cbs
        assert "ch_promptdelall:dest" in cbs
        assert "Delete ALL" in text or "Delete ALL" in " ".join(btn.text for row in markup.inline_keyboard for btn in row)

    def test_bulk_delete_single_button_opens_confirmation_not_immediate_delete(self, monkeypatch):
        deleted_now = []

        class FakeDB:
            async def get_saved_channel(self, *a, **k):
                return {"channel_title": "My Channel", "channel_id": -1001234567890}

            async def delete_saved_channel(self, *a, **k):
                deleted_now.append(True)
                return True

            async def get_saved_channels(self, *a, **k):
                return []

            async def delete_all_saved_channels(self, *a, **k):
                deleted_now.append(True)
                return 0

        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "db", FakeDB())

        query = FakeCallbackQuery(
            "ch_del:-1001234567890:0:1:dest",
            r"^ch_del:(-?\d+):?(\d+)?:?(\d+)?:?(\w+)?",
        )
        asyncio.run(rb.channel_memory_delete_callback(None, query))
        assert deleted_now == []  # first tap only opens confirmation
        text, kwargs = query.message.edits[-1]
        cbs = _callbacks(kwargs["reply_markup"])
        assert any(cb.startswith("ch_dodel:-1001234567890:0:1:dest") for cb in cbs)
        assert any(cb.startswith("ch_page:1:dest_delete:dest") for cb in cbs)

    def test_single_confirm_yes_deletes_and_shows_view(self, monkeypatch):
        calls = []

        class FakeDB:
            async def get_saved_channel(self, *a, **k):
                return {"channel_title": "My Channel"}

            async def delete_saved_channel(self, user_id, channel_id, thread_id=None, channel_type="dest"):
                calls.append((user_id, channel_id, thread_id, channel_type))
                return True

            async def get_saved_channels(self, *a, **k):
                return [{"channel_id": -1002, "channel_title": "Other"}]

        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "db", FakeDB())

        q = FakeCallbackQuery(
            "ch_dodel:-1001234567890:0:1:dest",
            r"^ch_dodel:(-?\d+):?(\d+)?:?(\d+)?:?(\w+)?",
        )
        asyncio.run(rb.channel_memory_do_delete_callback(None, q))
        assert calls == [(999, -1001234567890, None, "dest")]
        assert any("SAVED DESTINATION CHANNELS" in text for text, _ in q.message.edits)

    def test_delete_all_opens_yes_no_confirmation_and_runs(self, monkeypatch):
        db_calls = []

        class FakeDB:
            async def get_saved_channels(self, *a, **k):
                return [{"channel_id": -1001, "channel_title": "A"}, {"channel_id": -1002, "channel_title": "B"}]

            async def delete_all_saved_channels(self, user_id, channel_type="dest"):
                db_calls.append((user_id, channel_type))
                return 2

        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "db", FakeDB())

        prompt_query = FakeCallbackQuery("ch_promptdelall:source", r"^ch_promptdelall:(source|dest)$")
        asyncio.run(rb.channel_memory_prompt_delete_all_callback(None, prompt_query))
        assert db_calls == []
        _, kwargs = prompt_query.message.edits[-1]
        cbs = _callbacks(kwargs["reply_markup"])
        assert "ch_dodelall:source" in cbs
        assert any(cb.startswith("ch_page:1:source_delete:source") for cb in cbs)

        confirm_query = FakeCallbackQuery("ch_dodelall:source", r"^ch_dodelall:(source|dest)$")
        asyncio.run(rb.channel_memory_do_delete_all_callback(None, confirm_query))
        assert db_calls == [(999, "source")]
        assert any("Removed" in text or "PURGED" in text for text, _ in confirm_query.message.edits)


# ---------------------------------------------------------------------------
# /botstats kick + delete confirmation (FIX 5)
# ---------------------------------------------------------------------------
class FakeUsersCursor:
    def __init__(self, users):
        self._users = users
        self._i = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._i >= len(self._users):
            raise StopAsyncIteration
        u = self._users[self._i]
        self._i += 1
        return u


class FakeStatsDB:
    def __init__(self):
        self.col = SimpleNamespace()
        self.users = [
            {"id": 101, "name": "Logged User", "session": "enc:abc"},
            {"id": 102, "name": "No Session User"},
        ]

    async def get_all_users(self):
        return FakeUsersCursor(self.users)

    async def get_user(self, uid):
        return next((u for u in self.users if u["id"] == uid), None)

    async def delete_user(self, uid):
        self.users = [u for u in self.users if u["id"] != uid]


class TestBotStatsConfirmations:
    def test_stats_keyboard_has_confirm_actions_for_kick_and_delete(self, monkeypatch):
        fake_db = FakeStatsDB()
        monkeypatch.setattr(rb, "db", fake_db)
        monkeypatch.setattr(rb, "ACTIVE_PROCESSES", {})
        monkeypatch.setattr(rb, "USER_CLIENTS", {})
        text, markup = asyncio.run(rb.build_bot_stats_ui(page=1))
        cbs = _callbacks(markup)
        # logged-in user gets kick (confirm ask) + delete ask
        assert "kick_ask:101:1" in cbs and "udel_ask:101:1" in cbs
        # no-session user still gets directory delete ask
        assert "udel_ask:102:1" in cbs
        assert not any(cb.startswith("kick_u:") for cb in cbs)
        # no button executes the destructive action directly
        assert not any(cb.startswith("kick_do:") or cb.startswith("udel_do:") for cb in cbs)
        assert len(cbs) <= 100

    def test_kick_ask_opens_confirmation_and_do_kicks(self, monkeypatch):
        fake_db = FakeStatsDB()
        monkeypatch.setattr(rb, "db", fake_db)
        monkeypatch.setattr(rb, "is_admin", lambda uid: True)
        kicked = []

        async def fake_force_logout(uid):
            kicked.append(uid)

        async def fake_stats(page=1):
            return "STATS", "MARKUP"

        async def fake_send_log(*a, **k):
            return None

        monkeypatch.setattr(rb, "force_logout_user", fake_force_logout)
        monkeypatch.setattr(rb, "build_bot_stats_ui", fake_stats)
        monkeypatch.setattr(rb, "send_log", fake_send_log)

        ask_q = FakeCallbackQuery("kick_ask:101:1", r"^kick_ask:(\d+):(\d+)$")
        asyncio.run(rb.kick_user_ask_callback(None, ask_q))
        assert kicked == []  # opening confirm never kicks
        _, kwargs = ask_q.message.edits[-1]
        cbs = _callbacks(kwargs["reply_markup"])
        assert "kick_do:101:1" in cbs and "botstats_p:1" in cbs

        do_q = FakeCallbackQuery("kick_do:101:1", r"^kick_do:(\d+):(-?\d+)$")
        asyncio.run(rb.kick_user_callback(None, do_q))
        assert kicked == [101]

    def test_user_delete_requires_confirmation_and_deletes(self, monkeypatch):
        fake_db = FakeStatsDB()
        monkeypatch.setattr(rb, "db", fake_db)
        monkeypatch.setattr(rb, "is_admin", lambda uid: True)
        monkeypatch.setattr(rb, "ENV_OWNER_IDS", set())
        monkeypatch.setattr(rb, "ENV_SUPER_ADMINS", set())
        revoked = []

        async def fake_force_logout(uid):
            return None

        async def fake_revoke(uid):
            revoked.append(uid)
            return True

        async def fake_stats(page=1):
            return "STATS", "MARKUP"

        async def fake_send_log(*a, **k):
            return None

        monkeypatch.setattr(rb, "force_logout_user", fake_force_logout)
        monkeypatch.setattr(rb, "revoke_any_dynamic_role", fake_revoke)
        monkeypatch.setattr(rb, "build_bot_stats_ui", fake_stats)
        monkeypatch.setattr(rb, "send_log", fake_send_log)

        ask_q = FakeCallbackQuery("udel_ask:102:1", r"^udel_ask:(\d+):(\d+)$")
        asyncio.run(rb.user_delete_ask_callback(None, ask_q))
        assert any(u["id"] == 102 for u in fake_db.users)  # not deleted before confirm
        _, kwargs = ask_q.message.edits[-1]
        cbs = _callbacks(kwargs["reply_markup"])
        assert "udel_do:102:1" in cbs and "botstats_p:1" in cbs

        do_q = FakeCallbackQuery("udel_do:102:1", r"^udel_do:(\d+):(\d+)$")
        asyncio.run(rb.user_delete_do_callback(None, do_q))
        assert all(u["id"] != 102 for u in fake_db.users)
        assert revoked == [102]

    def test_self_delete_and_env_owner_delete_blocked(self, monkeypatch):
        monkeypatch.setattr(rb, "is_admin", lambda uid: True)
        monkeypatch.setattr(rb, "ENV_OWNER_IDS", {999})
        q1 = FakeCallbackQuery("udel_do:999:1", r"^udel_do:(\d+):(\d+)$")
        asyncio.run(rb.user_delete_do_callback(None, q1))
        assert "cannot delete your own" in (q1.answers[-1][0] or "").lower()
        q2 = FakeCallbackQuery("udel_do:999:1", r"^udel_do:(\d+):(\d+)$", user_id=555)
        asyncio.run(rb.user_delete_do_callback(None, q2))
        assert "environment owner" in (q2.answers[-1][0] or "").lower()


# ---------------------------------------------------------------------------
# Login / logout confirmations (FIX 6)
# ---------------------------------------------------------------------------
class FakeAccountDB:
    def __init__(self, accounts):
        self.accounts = accounts
        self.delete_calls = []

    async def get_user_accounts(self, uid):
        return list(self.accounts)

    async def delete_user_account(self, uid, acc_id):
        self.delete_calls.append((uid, acc_id))
        return [], None

    async def is_user_exist(self, uid):
        return True

    async def set_session(self, *a, **k):
        return None

    async def set_api_id(self, *a, **k):
        return None

    async def set_api_hash(self, *a, **k):
        return None


class TestLoginLogoutConfirmations:
    def test_logout_single_account_shows_confirm_before_clearing(self, monkeypatch):
        fake_db = FakeAccountDB([
            {"account_id": "a1", "first_name": "Elon", "phone": "+911234567890", "is_active": True}
        ])
        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "db", fake_db)

        async def scenario():
            msg = FakeMessage("/logout", user_id=999)
            await rb.logout(None, msg)
            return msg

        msg = asyncio.run(scenario())
        assert any("CONFIRM LOGOUT" in text for text, _ in msg.replies)
        _, kwargs = msg.replies[-1]
        cbs = _callbacks(kwargs["reply_markup"])
        assert "logout_act_yes" in cbs and "logout_cancel" in cbs
        assert fake_db.delete_calls == []

        confirm_q = FakeCallbackQuery("logout_act_yes", r"^logout_act_yes$")
        monkeypatch.setattr(rb, "USER_CLIENTS", {})
        asyncio.run(rb.logout_act_yes_callback(None, confirm_q))
        assert fake_db.delete_calls == [(999, "a1")]
        assert confirm_q.answers

    def test_login_with_existing_account_asks_confirmation(self, monkeypatch):
        fake_db = FakeAccountDB([
            {"account_id": "a1", "first_name": "Elon", "phone": "+911234567890", "is_active": True}
        ])
        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "db", fake_db)
        launched = []

        async def fake_launch(client, uid, method):
            launched.append((uid, method))

        monkeypatch.setattr(rb, "_launch_login_method", fake_launch)

        q = FakeCallbackQuery("login_choice_phone", r"^login_choice_phone$")
        asyncio.run(rb.login_choice_phone_cb(None, q))
        assert launched == []  # must not start login until Yes
        _, kwargs = q.message.edits[-1]
        cbs = _callbacks(kwargs["reply_markup"])
        assert "login_go:phone" in cbs and "login_cancel" in cbs

        go = FakeCallbackQuery("login_go:phone", r"^login_go:(string|phone)$")
        asyncio.run(rb.login_go_callback(None, go))
        assert launched == [(999, "phone")]

    def test_login_without_accounts_starts_directly(self, monkeypatch):
        fake_db = FakeAccountDB([])
        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "db", fake_db)
        launched = []

        async def fake_launch(client, uid, method):
            launched.append((uid, method))

        monkeypatch.setattr(rb, "_launch_login_method", fake_launch)
        q = FakeCallbackQuery("login_choice_phone", r"^login_choice_phone$")
        asyncio.run(rb.login_choice_phone_cb(None, q))
        assert launched == [(999, "phone")]

    def test_account_delete_requires_confirmation(self, monkeypatch):
        fake_db = FakeAccountDB([
            {"account_id": "a1", "first_name": "Elon", "phone": "+911234567890", "is_active": True},
            {"account_id": "a2", "first_name": "Sam", "phone": "+919999999990", "is_active": False},
        ])
        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)
        monkeypatch.setattr(rb, "db", fake_db)
        monkeypatch.setattr(rb, "USER_CLIENTS", {})

        q = FakeCallbackQuery("acc_del:a2", r"^acc_del:(.+)$")
        asyncio.run(rb.acc_del_callback(None, q))
        assert fake_db.delete_calls == []
        _, kwargs = q.message.edits[-1]
        cbs = _callbacks(kwargs["reply_markup"])
        assert "acc_del_yes:a2" in cbs and "acc_manage" in cbs


# ---------------------------------------------------------------------------
# Login Done is a new message, not an edit (FIX 7)
# ---------------------------------------------------------------------------
class FakeBot:
    def __init__(self, ask_messages=None):
        self.ask_messages = list(ask_messages or [])
        self.sent = []
        self.ask_calls = 0
        self.tracker = []

    async def ask(self, *a, **k):
        self.ask_calls += 1
        if not self.ask_messages:
            raise AssertionError("Unexpected bot.ask call")
        return self.ask_messages.pop(0)

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((text, kwargs))
        self.tracker.append(("send", text, kwargs))
        return FakeReply(self.tracker, text)


class TestLoginDoneNewMessage:
    def test_string_session_login_success_sends_new_message(self, monkeypatch):
        monkeypatch.setattr(rb, "SESSION_STRING_SIZE", 10)
        added = []

        class FakeLoginDB:
            async def add_user_account(self, uid, data, set_as_active=True):
                added.append((uid, data))

        async def fake_get_user_client(uid):
            return None

        class FakeTempClient:
            def __init__(self, *a, **k):
                pass

            async def start(self):
                pass

            async def stop(self):
                pass

            async def get_me(self):
                return SimpleNamespace(id=555, phone_number="919876543210", first_name="Elon", username="elonmusk")

        monkeypatch.setattr(rb, "db", FakeLoginDB())
        monkeypatch.setattr(rb, "get_user_client", fake_get_user_client)
        monkeypatch.setattr(rb, "Client", FakeTempClient)
        monkeypatch.setattr(rb, "USER_CLIENTS", {})

        async def scenario():
            prompt = FakeMessage("a" * 400, user_id=999)
            prompt.text = "a" * 400
            bot = FakeBot(ask_messages=[prompt])
            await rb.start_string_session_login(bot, 999)
            return bot, prompt

        bot, prompt = asyncio.run(scenario())
        assert added and added[0][0] == 999
        assert any("ʟᴏɢɪɴ ᴅᴏɴᴇ" in text for text, _ in bot.sent)
        # The user's session message is removed from chat history
        assert prompt.deleted is True
        # Success must be delivered as a new send_message, not by editing a progress message
        progress = [t for kind, t, *_ in bot.tracker if kind == "send" and "Connecting" in t]
        assert progress, "progress message should be the only earlier message"
        edits_with_done = [t for kind, t, *_ in bot.tracker if kind == "edit" and "ʟᴏɢɪɴ ᴅᴏɴᴇ" in t]
        assert edits_with_done == []

    def test_phone_2fa_login_success_sends_new_message(self, monkeypatch):
        monkeypatch.setattr(rb, "API_ID", 12345)
        monkeypatch.setattr(rb, "API_HASH", "a" * 32)
        added = []

        class FakeLoginDB:
            async def add_user_account(self, uid, data, set_as_active=True):
                added.append((uid, data))

        async def fake_get_user_client(uid):
            return None

        class FakePhoneClient:
            def __init__(self, *a, **k):
                self.disconnected = False

            async def connect(self):
                pass

            async def send_code(self, phone):
                return SimpleNamespace(phone_code_hash="hash123", type="SentCodeType.app")

            async def sign_in(self, phone, code_hash, code):
                raise rb.SessionPasswordNeeded()

            async def check_password(self, password):
                assert password == "mypassword"
                return True

            async def export_session_string(self):
                return "s" * 400

            async def get_me(self):
                return SimpleNamespace(id=555, phone_number="919876543210", first_name="Elon", username="elonmusk")

            async def disconnect(self):
                self.disconnected = True

        monkeypatch.setattr(rb, "db", FakeLoginDB())
        monkeypatch.setattr(rb, "get_user_client", fake_get_user_client)
        monkeypatch.setattr(rb, "Client", FakePhoneClient)
        monkeypatch.setattr(rb, "USER_CLIENTS", {})

        async def scenario():
            tracker = []
            phone_msg = FakeMessage("", user_id=999)
            phone_msg.text = "+919876543210"
            otp_msg = FakeMessage("", user_id=999)
            otp_msg.text = "12345"
            twofa_msg = FakeMessage("", user_id=999)
            twofa_msg.text = "mypassword"
            for m in (phone_msg, otp_msg, twofa_msg):
                m.tracker = tracker
            bot = FakeBot(ask_messages=[phone_msg, otp_msg, twofa_msg])
            bot.tracker = tracker
            await rb.start_phone_login(bot, 999)
            return bot, tracker, twofa_msg

        bot, tracker, twofa = asyncio.run(scenario())
        assert added and added[0][0] == 999
        assert twofa.deleted is True
        assert any("ʟᴏɢɪɴ ᴅᴏɴᴇ" in t for t, _ in bot.sent)
        assert any("Login Done!" in t for t, _ in bot.sent)
        # Login Done must be a new message, never an edit of the verification message
        assert not any(kind == "edit" and "ʟᴏɢɪɴ ᴅᴏɴᴇ" in t for kind, t, *_ in tracker)
        assert any(kind == "delete" for kind, *_ in tracker)


# ---------------------------------------------------------------------------
# Callback routing & command-surface regressions (FIX 4 + button wiring)
# ---------------------------------------------------------------------------
def _callback_regex_handlers():
    source = (Path(__file__).resolve().parents[1] / "restrict_bot.py").read_text(encoding="utf-8")
    lines = source.splitlines()
    handlers = []
    cur = None
    for idx, line in enumerate(lines, 1):
        if "@app.on_callback_query(" in line:
            grp = re.search(r"group=(-?\d+)", line)
            cur = {
                "line": idx,
                "patterns": re.findall(r'filters\.regex\(r?"([^"]+)"', line),
                "group": int(grp.group(1)) if grp else 0,
            }
        elif line.startswith("async def ") and cur is not None:
            cur["func"] = line.split("async def ")[1].split("(")[0]
            handlers.append(cur)
            cur = None
    return handlers


@pytest.mark.parametrize("data, expected_handler", [
    ("ch_del:-1001234567890:0:1:dest", "channel_memory_delete_callback"),
    ("ch_dodel:-1001234567890:0:1:dest", "channel_memory_do_delete_callback"),
    ("ch_promptdelall:source", "channel_memory_prompt_delete_all_callback"),
    ("ch_dodelall:dest", "channel_memory_do_delete_all_callback"),
    ("kick_ask:123:1", "kick_user_ask_callback"),
    ("kick_u:123:1", "kick_user_legacy_callback"),
    ("kick_do:123:1", "kick_user_callback"),
    ("udel_ask:123:1", "user_delete_ask_callback"),
    ("udel_do:123:1", "user_delete_do_callback"),
    ("admins_refresh", "admins_refresh_callback"),
    ("role_prompt:add_admin", "role_prompt_callback"),
    ("role_del_ask:123:owner", "role_delete_ask_callback"),
    ("role_del_yes:123:owner", "role_delete_yes_callback"),
    ("login_go:phone", "login_go_callback"),
    ("login_cancel", "login_cancel_callback"),
    ("acc_del_yes:a1", "acc_del_yes_callback"),
    ("logout_act_confirm", "logout_act_confirm_callback"),
    ("logout_all_confirm", "logout_all_confirm_callback"),
    ("logout_act_yes", "logout_act_yes_callback"),
    ("logout_all_yes", "logout_all_yes_callback"),
    ("logout_cancel", "logout_cancel_callback"),
])
def test_new_callback_buttons_route_to_expected_handlers(data, expected_handler):
    handlers = _callback_regex_handlers()
    found = None
    for h in handlers:
        if h["group"] != 0:
            continue
        for pat in h["patterns"]:
            if re.search(pat, data):
                found = h["func"]
                break
        if found:
            break
    assert found == expected_handler


def test_mywatchers_command_is_removed_and_watchers_remains():
    source_path = Path(__file__).resolve().parents[1] / "restrict_bot.py"
    source = source_path.read_text(encoding="utf-8")
    assert not hasattr(rb, "my_watchers_command")
    assert '@app.on_message(filters.command(["mywatchers"])' not in source
    assert 'BotCommand("mywatchers"' not in source
    assert "async def list_watchers" in source
    assert 'filters.command(["watchers", "list"])' in source
    assert rb.list_watchers is not None


def test_open_access_flag_is_defined():
    assert isinstance(rb.ALLOW_OPEN_ACCESS, bool)


class TestWatcherStatsAndPageSizing:
    def test_watcher_ui_shows_copied_stats_and_edit_buttons(self, monkeypatch):
        now = rb.datetime.datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        year, week_num, _ = now.isocalendar()
        week_str = f"{year}-W{week_num:02d}"
        month_str = now.strftime("%Y-%m")

        class FakeStatsDB:
            async def get_forward_stats(self, uid):
                return {"channels": {"-1001234567890": {
                    "daily": {today_str: 4},
                    "weekly": {week_str: 11},
                    "monthly": {month_str: 25},
                    "total": 77,
                }}}

        monkeypatch.setattr(rb, "db", FakeStatsDB())
        watchers = [{
            "user_id": 101, "source_id": -1001234567890, "source_title": "Stats Source",
            "source_thread": None, "delay": 5, "allowed_types": ["Video"], "text_format": [],
            "targets": [{"dest_id": -100999888, "dest_thread": None, "dest_title": "Dest One"}],
        }]
        text, markup = asyncio.run(rb.build_watchers_page_ui(watchers, page=0))
        assert text.count("<blockquote>") == 1
        assert "🎛 Filters: Video" in text
        assert "• Dest One" in text
        assert "<code>-100999888</code>" in text
        assert "<code>4</code>/page" in text
        assert "Today: <code>4</code>" in text
        assert "Week: <code>11</code>" in text
        assert "Month: <code>25</code>" in text
        assert "Lifetime: <code>77</code>" in text
        callbacks = _callbacks(markup)
        assert "watchers_edit:timing:0:0:0" in callbacks
        assert "watchers_edit:source:0:0:0" in callbacks
        assert "watchers_edit:dest:0:0:0" in callbacks

    def test_watcher_page_size_falls_back_from_4_to_3_near_text_limit(self, monkeypatch):
        class FakeStatsDB:
            async def get_forward_stats(self, uid):
                return {}

        monkeypatch.setattr(rb, "db", FakeStatsDB())
        watchers = []
        for i in range(4):
            watchers.append({
                "user_id": 101,
                "source_id": -1001000000000 - i,
                "source_title": ("S" * 330) + f" {i}",
                "source_thread": None,
                "delay": 3,
                "allowed_types": ["Video", "Document"],
                "text_format": [],
                "targets": [
                    {"dest_id": -1002000000000 - i, "dest_thread": None, "dest_title": "D" * 160},
                    {"dest_id": -1003000000000 - i, "dest_thread": None, "dest_title": "E" * 160},
                ],
            })
        text, markup = asyncio.run(rb.build_watchers_page_ui(watchers, page=0))
        assert "<code>3</code>/page" in text
        assert "<code>1/2</code>" in text
        assert len(text) <= rb.WATCHERS_TEXT_LIMIT


class FakeReplacementsDB:
    def __init__(self):
        self.rules = {}

    async def get_replacements(self, uid):
        return [dict(r) for r in self.rules.get(int(uid), [])]

    async def add_replacement(self, uid, find_text, replace_text):
        rules = self.rules.setdefault(int(uid), [])
        for r in rules:
            if r["find"].lower() == find_text.lower():
                r["replace"] = replace_text
                return True
        rules.append({"find": find_text, "replace": replace_text})
        return True

    async def delete_replacement(self, uid, find_text):
        self.rules[int(uid)] = [r for r in self.rules.get(int(uid), []) if r["find"].lower() != find_text.lower()]
        return True

    async def clear_replacements(self, uid):
        self.rules[int(uid)] = []
        return True


class TestCaptionRenamingWizard:
    def test_guided_add_replace_and_remove_flow(self, monkeypatch):
        fake_db = FakeReplacementsDB()
        monkeypatch.setattr(rb, "db", fake_db)
        monkeypatch.setattr(rb, "USER_REPLACEMENTS", {})
        monkeypatch.setattr(rb, "PENDING_REPLACE_WIZARD", {})
        monkeypatch.setattr(rb, "is_authorized", lambda uid: True)

        start_msg = FakeMessage("/addreplace", user_id=999)
        asyncio.run(rb.add_replace_command(None, start_msg))
        assert rb.PENDING_REPLACE_WIZARD[999]["action"] == "add_find"
        assert any("Send the word/text" in text for text, _ in start_msg.replies)

        find_msg = FakeMessage("OLAMOVESXYZ@STR", user_id=999)
        asyncio.run(rb.handle_replace_wizard_input(None, find_msg))
        state = rb.PENDING_REPLACE_WIZARD[999]
        assert state == {"action": "add_mode", "find": "OLAMOVESXYZ@STR"}
        mode_kb = find_msg.replies[-1][1]["reply_markup"]
        assert "repwiz:mode:remove" in _callbacks(mode_kb)
        assert "repwiz:mode:replace" in _callbacks(mode_kb)

        query_replace = FakeCallbackQuery("repwiz:mode:replace", r"^repwiz:mode:(remove|replace)$", user_id=999)
        asyncio.run(rb.repwiz_mode_callback(None, query_replace))
        assert rb.PENDING_REPLACE_WIZARD[999]["action"] == "add_replace"

        repl_msg = FakeMessage("Lucifer Database", user_id=999)
        asyncio.run(rb.handle_replace_wizard_input(None, repl_msg))
        assert fake_db.rules[999] == [{"find": "OLAMOVESXYZ@STR", "replace": "Lucifer Database"}]
        assert 999 not in rb.PENDING_REPLACE_WIZARD
        assert any("Updated to Memory" in text for text, _ in repl_msg.replies)

        # Remove mode saves an empty replacement (strip from captions)
        rb.PENDING_REPLACE_WIZARD[999] = {"action": "add_mode", "find": "BadPromo"}
        query_remove = FakeCallbackQuery("repwiz:mode:remove", r"^repwiz:mode:(remove|replace)$", user_id=999)
        asyncio.run(rb.repwiz_mode_callback(None, query_remove))
        assert {"find": "BadPromo", "replace": ""} in fake_db.rules[999]
        assert query_remove.answers and "Updated to memory" in query_remove.answers[-1][0]

    def test_rules_panel_lists_edit_and_delete_buttons(self):
        fake_db = FakeReplacementsDB()
        asyncio.run(fake_db.add_replacement(999, "OLAMOVESXYZ@STR", "Lucifer Database"))
        old_db = rb.db
        try:
            rb.db = fake_db
            text, markup = asyncio.run(rb.build_replacements_panel(999, page=0))
        finally:
            rb.db = old_db
        assert "OLAMOVESXYZ@STR" in text and "Lucifer Database" in text
        callbacks = _callbacks(markup)
        assert "edit_rep:0" in callbacks and "del_rep:0" in callbacks


class TestWatcherEditInputs:
    def test_timing_input_updates_delay(self, monkeypatch):
        calls = {}

        class FakeDB:
            async def update_watcher_delay(self, owner_id, source_id, source_thread, delay):
                calls["delay"] = (owner_id, source_id, source_thread, delay)
                return True

        monkeypatch.setattr(rb, "db", FakeDB())
        msg = FakeMessage("7", user_id=999)
        pending = {
            "action": "timing", "owner_id": 555, "source_id": -1001234567890,
            "source_thread": None, "page": 0, "admin": 0,
        }
        asyncio.run(rb.handle_watcher_edit_input(None, msg, pending))
        assert calls["delay"] == (555, -1001234567890, None, 7)
        assert any("Forward Timing Updated To Memory" in text for text, _ in msg.replies)

    def test_destination_input_updates_target(self, monkeypatch):
        calls = {}

        class FakeDB:
            async def update_watcher_target(self, owner_id, source_id, source_thread, target_idx, new_dest_id, new_dest_thread, new_dest_title):
                calls["target"] = (owner_id, source_id, source_thread, target_idx, new_dest_id, new_dest_thread, new_dest_title)
                return True

        async def fake_resolve(client, user_id, channel_id, require_channel=False):
            return -100555666777, "New Dest", False, None

        monkeypatch.setattr(rb, "db", FakeDB())
        monkeypatch.setattr(rb, "resolve_telegram_chat_title", fake_resolve)
        msg = FakeMessage("-100555666777", user_id=999)
        pending = {
            "action": "dest", "owner_id": 555, "source_id": -1001234567890,
            "source_thread": None, "target_idx": 1, "page": 0, "admin": 0,
        }
        asyncio.run(rb.handle_watcher_edit_input(None, msg, pending))
        assert calls["target"] == (555, -1001234567890, None, 1, -100555666777, None, "New Dest")
        assert any("Watcher Destination Updated To Memory" in text for text, _ in msg.replies)


def test_new_watcher_and_renaming_callbacks_route_to_handlers():
    handlers = _callback_regex_handlers()
    expected = {
        "watchers_edit:timing:0:1:0": "watcher_edit_action_callback",
        "watchers_destedit:0:1:0:0": "watcher_dest_edit_callback",
        "watchers_edit_cancel": "watcher_edit_cancel_callback",
        "repwiz_start": "repwiz_start_callback",
        "repwiz:mode:remove": "repwiz_mode_callback",
        "repwiz_cancel": "repwiz_cancel_callback",
        "rep_page:0": "rep_page_callback",
        "edit_rep:0": "edit_rep_callback",
        "edit_rep_field:find:0": "edit_rep_field_callback",
    }
    for data, handler_name in expected.items():
        found = None
        for h in handlers:
            if h["group"] != 0:
                continue
            for pat in h["patterns"]:
                if re.search(pat, data):
                    found = h["func"]
                    break
            if found:
                break
        assert found == handler_name, data

def test_parse_env_ids_accepts_quoted_and_space_separated_values(monkeypatch):
    monkeypatch.setenv("TEST_ENV_IDS", '"111 222"')
    assert rb._parse_env_ids("TEST_ENV_IDS") == [111, 222]
    monkeypatch.setenv("TEST_ENV_IDS", "[333, 444]")
    assert rb._parse_env_ids("TEST_ENV_IDS") == [333, 444]
