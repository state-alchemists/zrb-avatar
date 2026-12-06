"""Authentication policy unit tests and live token-guarded HTTP route tests."""

from __future__ import annotations

import contextlib
import io

import pytest

from zrb_avatar import auth
from zrb_avatar.face import state

TOKEN = "correct-horse-battery-staple"


def test_loopback_detection() -> None:
    assert auth.is_loopback("127.0.0.1")
    assert auth.is_loopback("::1")
    assert auth.is_loopback("localhost")
    for exposed in ("0.0.0.0", "192.168.1.4", "100.101.102.103", "her-machine", ""):
        assert not auth.is_loopback(exposed)


def test_token_presentation_variants() -> None:
    assert auth.presented({}, "", "")
    assert auth.presented({"Cookie": "a=b"}, "model=mine", "")
    assert not auth.presented({}, "", TOKEN)
    assert auth.presented({"Authorization": f"Bearer {TOKEN}"}, "", TOKEN)
    assert not auth.presented({"Authorization": f"Bearer {TOKEN[:-1]}x"}, "", TOKEN)
    assert not auth.presented({"Authorization": TOKEN}, "", TOKEN)
    assert auth.presented({}, f"model=mine&token={TOKEN}", TOKEN)
    assert not auth.presented({}, "model=mine", TOKEN)
    assert auth.presented({"Cookie": f"other=1; {auth.COOKIE}={TOKEN}"}, "", TOKEN)
    assert not auth.presented({"Cookie": f"{auth.COOKIE}=wrong"}, "", TOKEN)


def test_cookie_trade_and_url_stripping() -> None:
    assert auth.cookie_header(TOKEN).startswith(f"{auth.COOKIE}={TOKEN}; Path=/; HttpOnly")
    assert auth.wants_a_cookie(f"/?token={TOKEN}", TOKEN)
    assert auth.wants_a_cookie(f"/?app&model=mine&token={TOKEN}", TOKEN)
    assert not auth.wants_a_cookie("/?model=mine", TOKEN)
    assert not auth.wants_a_cookie(f"/?token={TOKEN}", "")
    assert not auth.wants_a_cookie(f"/models?token={TOKEN}", TOKEN)
    assert auth.url_without_token(f"/?app&model=mine&token={TOKEN}") == "/?app&model=mine"
    assert auth.url_without_token(f"/?token={TOKEN}") == "/"
    assert auth.url_without_token(f"/mine.vrm?token={TOKEN}") == "/mine.vrm"
    assert auth.url_without_token("/?app") == "/?app"


def test_refuse_insecure_bind() -> None:
    auth.refuse_insecure_bind("127.0.0.1", "", "ZRB_AVATAR_TOKEN")
    auth.refuse_insecure_bind("0.0.0.0", TOKEN, "ZRB_AVATAR_TOKEN")
    for bad_token in ("", "too-short"):
        with contextlib.redirect_stderr(io.StringIO()):
            with pytest.raises(SystemExit) as exc:
                auth.refuse_insecure_bind("0.0.0.0", bad_token, "ZRB_AVATAR_TOKEN")
            assert exc.value.code == 1


def test_live_server_token_guard_and_cookie_redirect(live_server) -> None:
    state.TOKEN = TOKEN
    status, _, _ = live_server.get("/models")
    assert status == 401

    status, _, _ = live_server.get("/models", headers={"Authorization": f"Bearer {TOKEN}"})
    assert status == 200

    status, _, headers = live_server.get(f"/?app&token={TOKEN}")
    assert status == 302
    assert headers.get("Location") == "/?app"
    cookie = headers.get("Set-Cookie", "")
    assert f"{auth.COOKIE}={TOKEN}" in cookie

    status, _, _ = live_server.get("/models", headers={"Cookie": f"{auth.COOKIE}={TOKEN}"})
    assert status == 200

    status, _, _ = live_server.post("/event", '{"type":"state","value":"idle"}')
    assert status == 401
    status, _, _ = live_server.post(
        "/event",
        '{"type":"state","value":"idle"}',
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert status == 204
