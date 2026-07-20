"""A.5 secret/token engine — mint (authority) vs require (consumer/satellite, hole H4), idempotency."""
from __future__ import annotations

import pytest

from installkit import secrets as S


def test_generate_token_is_urlsafe_and_nonempty():
    tok = S.generate_token()
    assert tok and all(c.isalnum() or c in "-_" for c in tok)  # URL-safe base64: [A-Za-z0-9_-]


def test_generate_token_rejects_weak_width():
    with pytest.raises(ValueError):
        S.generate_token(8)  # < 128 bits is not a real secret


def test_generate_token_unique():
    assert S.generate_token() != S.generate_token()


# --- ensure_tokens: AUTHORITY side (mint-when-absent, idempotent) ---------------------------------- #

def test_ensure_tokens_mints_absent():
    out = S.ensure_tokens({}, ["GAB_AUTH_TOKEN"])
    assert out["GAB_AUTH_TOKEN"]


def test_ensure_tokens_reuses_present():
    out = S.ensure_tokens({"GAB_AUTH_TOKEN": "keepme"}, ["GAB_AUTH_TOKEN"])
    assert out["GAB_AUTH_TOKEN"] == "keepme"  # idempotent — never rotates a working secret


def test_ensure_tokens_treats_blank_as_absent():
    out = S.ensure_tokens({"T": "   "}, ["T"])
    assert out["T"].strip() != ""  # whitespace-only ⇒ minted, not kept


def test_ensure_tokens_mixed_set():
    out = S.ensure_tokens({"A": "have"}, ["A", "B"])
    assert out["A"] == "have"
    assert out["B"] and out["B"] != "have"


# --- require_tokens: CONSUMER / satellite side (fail-loud, NEVER mint — hole H4) ------------------- #

def test_require_tokens_returns_present():
    out = S.require_tokens({"STT_REMOTE_TOKEN": "x", "TTS_REMOTE_TOKEN": "y"},
                           ["STT_REMOTE_TOKEN", "TTS_REMOTE_TOKEN"])
    assert out == {"STT_REMOTE_TOKEN": "x", "TTS_REMOTE_TOKEN": "y"}


def test_require_tokens_raises_on_absent():
    with pytest.raises(S.MissingTokens) as ei:
        S.require_tokens({"STT_REMOTE_TOKEN": "x"}, ["STT_REMOTE_TOKEN", "GAB_AUTH_TOKEN"])
    assert ei.value.names == ["GAB_AUTH_TOKEN"]  # names the missing ones; never mints


def test_require_tokens_raises_on_blank():
    with pytest.raises(S.MissingTokens):
        S.require_tokens({"T": ""}, ["T"])


def test_require_tokens_never_mints():
    # the satellite auth-failure guard: an absent shared secret must FAIL, not become a fresh token
    with pytest.raises(S.MissingTokens):
        S.require_tokens({}, ["GAB_AUTH_TOKEN"])
