"""A.4 templating engine — render, atomic/mode-safe writes, .env quoting, boot-safety unit chokepoint."""
from __future__ import annotations

import os
import stat

import pytest

from installkit import templating as T


# --- render (H1 $$-escape) ------------------------------------------------------------------------- #

def test_render_substitutes_placeholders():
    assert T.render("host=${H} port=${P}", {"H": "10.0.0.2", "P": "8765"}) == "host=10.0.0.2 port=8765"


def test_render_strict_raises_on_missing_key():
    with pytest.raises(KeyError):
        T.render("token=${TOK}", {})


def test_render_nonstrict_leaves_unknown_verbatim():
    assert T.render("token=${TOK}", {}, strict=False) == "token=${TOK}"


def test_render_literal_dollar_needs_double_escape():
    # H1: an unescaped '$' is a placeholder sigil and raises under strict...
    with pytest.raises((KeyError, ValueError)):
        T.render("ExecStart=/bin/foo $XDG_RUNTIME_DIR", {})
    # ...escaped as '$$' it renders to a single literal '$'.
    assert T.render("ExecStart=/bin/foo $$XDG_RUNTIME_DIR", {}) == "ExecStart=/bin/foo $XDG_RUNTIME_DIR"


# --- write_atomic (H2 mode + same-fs + idempotent) ------------------------------------------------- #

def test_write_atomic_creates_and_reports_change(tmp_path):
    p = tmp_path / "a.txt"
    assert T.write_atomic(str(p), "hello") is True
    assert p.read_text() == "hello"


def test_write_atomic_idempotent_noop_on_identical(tmp_path):
    p = tmp_path / "a.txt"
    T.write_atomic(str(p), "hello")
    assert T.write_atomic(str(p), "hello") is False  # unchanged → no write


def test_write_atomic_secret_mode_never_world_readable(tmp_path):
    p = tmp_path / "secret.env"
    T.write_atomic(str(p), "TOKEN=abc", mode=0o600)
    m = stat.S_IMODE(os.stat(p).st_mode)
    assert m == 0o600
    assert not (m & 0o077)  # no group/other bits at any point → 0o600 exactly


def test_write_atomic_leaves_no_temp_files(tmp_path):
    p = tmp_path / "a.txt"
    T.write_atomic(str(p), "hello")
    assert [f.name for f in tmp_path.iterdir()] == ["a.txt"]  # temp renamed away, none left behind


# --- render_env (H3 quoting + unset-omission) ------------------------------------------------------ #

def test_render_env_omits_none_and_empty():
    out = T.render_env({"A": "1", "B": None, "C": ""})
    assert out == "A=1\n"  # B/C omitted — unset != KEY= (empty-string override)


def test_render_env_sorted_deterministic():
    assert T.render_env({"Z": "1", "A": "2"}) == "A=2\nZ=1\n"


def test_render_env_quotes_spaces_single_quoted():
    # device name with a space → single-quoted literal (no interpolation / escaping surprises)
    assert T.render_env({"DEV": "EMEET USB Mic"}) == "DEV='EMEET USB Mic'\n"


def test_render_env_bare_for_safe_values():
    out = T.render_env({"IP": "192.168.1.5", "URL": "http://h:8079", "TOK": "aB_c-dE9"})
    assert out == "IP=192.168.1.5\nTOK=aB_c-dE9\nURL=http://h:8079\n"


def test_render_env_rejects_newline():
    with pytest.raises(ValueError):
        T.render_env({"K": "line1\nline2"})


def test_render_env_hash_gets_quoted():
    assert T.render_env({"K": "a#b"}) == "K='a#b'\n"


# --- render_unit (boot-safety chokepoint) ---------------------------------------------------------- #

def test_render_unit_type_is_hardcoded_simple():
    u = T.render_unit(description="d", exec_start="/bin/x")
    assert "Type=simple" in u
    # render_unit exposes no `type` kwarg → the unsafe shapes are unreachable
    with pytest.raises(TypeError):
        T.render_unit(description="d", exec_start="/bin/x", type="oneshot")


def test_render_unit_never_emits_requires():
    u = T.render_unit(description="d", exec_start="/bin/x", wants=("brain.service",), after=("net.target",))
    assert "Requires=" not in u
    assert "Wants=brain.service" in u
    assert "After=net.target" in u


def test_render_unit_bounds_restart_and_timeout():
    u = T.render_unit(description="d", exec_start="/bin/x")
    assert "StartLimitIntervalSec=60" in u
    assert "StartLimitBurst=3" in u
    assert "TimeoutStartSec=15" in u


def test_render_unit_rejects_unbounded_timeout():
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x", timeout_start_sec=600)


def test_render_unit_rejects_bad_restart():
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x", restart="sometimes")


def test_render_unit_env_file_is_optional_prefixed():
    u = T.render_unit(description="d", exec_start="/bin/x", environment_file="/e/f.env")
    assert "EnvironmentFile=-/e/f.env" in u  # '-' → missing file is non-fatal


def test_render_unit_literal_dollar_passes_through_verbatim():
    # render_unit does NOT go through Template, so a real ExecStart env-ref needs no $$ escaping
    u = T.render_unit(description="d", exec_start="/bin/x $XDG_RUNTIME_DIR")
    assert "ExecStart=/bin/x $XDG_RUNTIME_DIR" in u


def test_render_unit_condition_path_for_optional_dep():
    u = T.render_unit(description="d", exec_start="/bin/x", condition_path_exists=("/etc/wireguard/wg0.conf",))
    assert "ConditionPathExists=/etc/wireguard/wg0.conf" in u


def test_render_unit_rejects_newline_injection_in_wants():
    # the chokepoint is only real if a '\n' can't smuggle a raw Requires= back in
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x",
                      wants=("network-online.target\nRequires=brain.service",))


def test_render_unit_rejects_newline_injection_in_exec_start():
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x\nExecStartPre=/bin/ping brain")


def test_render_unit_rejects_newline_in_description_and_after():
    with pytest.raises(ValueError):
        T.render_unit(description="d\nType=oneshot", exec_start="/bin/x")
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x", after=("a\nRequires=b",))


def test_write_unit_adds_service_suffix(tmp_path):
    T.write_unit(str(tmp_path), "aria", description="d", exec_start="/bin/x")
    assert (tmp_path / "aria.service").exists()


# --- render_desktop -------------------------------------------------------------------------------- #

def test_render_desktop_basic():
    d = T.render_desktop(name="Aria", exec_cmd="/bin/aria", categories=("Utility", "AudioVideo"))
    assert "[Desktop Entry]" in d
    assert "Name=Aria" in d
    assert "Exec=/bin/aria" in d
    assert "Categories=Utility;AudioVideo;" in d
    assert "Terminal=false" in d
