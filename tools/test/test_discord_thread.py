"""airuleset#1467: the Discord CLI may touch only the 'AI blinderkitten' thread and never pings anyone."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "discord_thread", Path(__file__).resolve().parents[1] / "discord_thread.py"
)
dt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dt)


def test_only_the_lighting_thread_is_accepted():
    assert dt.check_channel("1580283258661503037") == "1580283258661503037"
    for other in ("1062019161523507311", "1573095803457769532", "", "1580283258661503038"):
        with pytest.raises(dt.DiscordError):
            dt.check_channel(other)


def test_main_refuses_another_channel_before_reading_the_token(monkeypatch, capsys):
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
    assert dt.main(["--channel", "1062019161523507311", "read"]) == 1
    assert "not the lighting thread" in capsys.readouterr().err


def test_main_without_a_token_fails_loudly(monkeypatch, capsys):
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
    assert dt.main(["read"]) == 1
    assert "DISCORD_BOT_TOKEN is not set" in capsys.readouterr().err


def test_post_body_never_pings_and_checks_the_reply_id():
    body = dt.post_body("ahoj", "123")
    assert body["allowed_mentions"] == {"parse": []}
    assert body["message_reference"]["message_id"] == "123"
    with pytest.raises(dt.DiscordError):
        dt.post_body("ahoj", "123/../../guilds")
    with pytest.raises(dt.DiscordError):
        dt.post_body("   ", None)
    with pytest.raises(dt.DiscordError):
        dt.post_body("x" * 2001, None)


def test_mentions_only_counts_a_tag_and_never_the_bot_itself():
    bot = dt.BOT_ID
    assert dt.mentions_bot({"author": {"id": "1"}, "mentions": [{"id": bot}]})
    assert dt.mentions_bot({"author": {"id": "1"}, "content": f"<@{bot}> pomoz"})
    assert not dt.mentions_bot({"author": {"id": "1"}, "content": "bary zase blikaju"})
    assert not dt.mentions_bot({"author": {"id": bot}, "mentions": [{"id": bot}]})


def test_context_is_what_came_after_the_bots_last_message():
    bot = dt.BOT_ID
    msgs = [
        {"id": "3", "author": {"id": "1"}},
        {"id": "1", "author": {"id": "1"}},
        {"id": "2", "author": {"id": bot}},
    ]
    assert [m["id"] for m in dt.since_last_bot(msgs)] == ["3"]
    assert [m["id"] for m in dt.since_last_bot([{"id": "5", "author": {"id": "1"}}])] == ["5"]


def test_react_never_lets_the_emoji_leave_the_thread(monkeypatch):
    seen = []
    monkeypatch.setattr(dt, "request", lambda method, path, token, body=None: seen.append(path))
    dt.cmd_react("t", dt.THREAD_ID, "123", "x/../../../guilds/1")
    assert seen[0].startswith(f"/channels/{dt.THREAD_ID}/messages/123/reactions/")
    assert "/../" not in seen[0] and seen[0].endswith("/@me")


def test_a_tag_edited_into_an_already_read_message_is_still_reported(tmp_path, monkeypatch):
    """#33: Erik posted without the tag, the watcher read it, then he edited the tag in."""
    bot = dt.BOT_ID
    monkeypatch.setattr(dt, "STATE", tmp_path / "discord-last-id")
    monkeypatch.setattr(dt, "REPORTED", tmp_path / "discord-reported-mentions", raising=False)
    old_tag = {"id": "5", "author": {"id": "1"}, "content": f"<@{bot}> stara"}
    plain = {"id": "9", "author": {"id": "1"}, "content": "pozri adresy"}
    pages = [[old_tag, plain]]
    monkeypatch.setattr(dt, "request", lambda method, path, token, body=None: pages[-1])
    dt.write_last_id("9")
    dt.cmd_read("t", dt.THREAD_ID, False, mentions_only=True)  # first run: nothing new, old tag not re-fired
    edited = dict(plain, content=f"<@{bot}> pozri adresy", edited_timestamp="2026-12-12T13:20:16")
    pages.append([old_tag, edited])
    shown = []
    monkeypatch.setattr(dt, "format_message", lambda m: shown.append(m["id"]) or m["id"])
    dt.cmd_read("t", dt.THREAD_ID, False, mentions_only=True)
    assert shown == ["9"]
    shown.clear()
    dt.cmd_read("t", dt.THREAD_ID, False, mentions_only=True)
    assert shown == []  # reported exactly once


def test_post_body_ping_tags_and_pings_only_that_one_user():
    body = dt.post_body("ahoj", None, "1079342446019891260")
    assert body["content"] == "<@1079342446019891260> ahoj"
    assert body["allowed_mentions"] == {"parse": [], "users": ["1079342446019891260"]}
    with pytest.raises(dt.DiscordError):
        dt.post_body("ahoj", None, "everyone")
