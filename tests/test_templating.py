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
    assert "StartLimitIntervalSec=600" in u
    assert "StartLimitBurst=5" in u
    assert "TimeoutStartSec=15" in u


def test_render_unit_always_emits_restart_sec():
    # chokepoint-4. An OMITTED RestartSec is not a neutral default: systemd falls back to
    # DefaultRestartUSec (100ms) from box-local user.conf, so the unit's boot-safety behaviour would
    # vary per machine. There must be no render path that leaves it out.
    assert "RestartSec=15" in T.render_unit(description="d", exec_start="/bin/x")
    assert "RestartSec=" in T.render_unit(description="d", exec_start="/bin/x", restart="always")
    assert "RestartSec=" in T.render_unit(description="d", exec_start="/bin/x", restart="no")


def test_render_unit_rejects_sub_second_restart_pacing():
    # The storm is UNEXPRESSIBLE, not merely discouraged: at 100ms pacing a unit that fails instantly
    # at boot burns StartLimitBurst in a fraction of a second and latches `failed` until a human runs
    # `reset-failed`.
    for bad in (0, -1):
        with pytest.raises(ValueError):
            T.render_unit(description="d", exec_start="/bin/x", restart_sec=bad)


def test_render_unit_rejects_restart_pacing_that_never_recovers():
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x", restart_sec=3601)


def test_render_unit_working_directory_is_expressible_and_precedes_exec_start():
    # Without this parameter a caller whose ExecStart needs a cwd is pushed into
    # `/bin/sh -c 'cd … && exec …'`, reintroducing the wrapper/PATH failure class direct-exec kills.
    u = T.render_unit(description="d", exec_start="python main.py", working_directory="/opt/app")
    assert "WorkingDirectory=/opt/app" in u
    assert u.index("WorkingDirectory=") < u.index("ExecStart=")


def test_render_unit_omits_working_directory_when_unset():
    assert "WorkingDirectory=" not in T.render_unit(description="d", exec_start="/bin/x")


def test_render_unit_rejects_newline_injection_in_working_directory():
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x",
                      working_directory="/opt/app\nExecStartPre=/bin/curl http://x")


def test_render_unit_can_express_a_real_satellite_unit():
    # The regression this whole change exists for: the renderer could not express its one intended
    # consumer (a voice satellite execing the venv interpreter from the project root, pacing restarts
    # slowly enough to survive a cold-boot race with the user sound stack).
    u = T.render_unit(
        description="Aria voice satellite",
        exec_start="/opt/app/.venv/bin/python main.py",
        working_directory="/opt/app",
        wants=("pipewire.service",),
        after=("pipewire.service",),
        restart_sec=15,
    )
    assert "WorkingDirectory=/opt/app" in u
    assert "RestartSec=15" in u
    assert "Requires=" not in u          # still a chokepoint
    assert "ExecStartPre" not in u


def test_render_unit_rejects_relative_working_directory():
    # Renders as valid-looking text; systemd rejects it at LOAD (LoadState=bad-setting, directive
    # dropped). Verified with `systemd-analyze --user verify`: "WorkingDirectory= path is not absolute".
    # The mirror of the newline guard — newlines make the text wrong, this makes text that is right and
    # dead on arrival, which no directive-comparing test can see.
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x", working_directory="relative/path")
    # `~` is a SPECIAL VALUE (the user's home), not a prefix. Measured: `WorkingDirectory=~` loads,
    # `WorkingDirectory=~/somedir` is bad-setting — and `~/somedir` is what a caller provisioning into a
    # home-relative root naturally reaches for, so it is the spelling most likely to ship broken.
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x", working_directory="~/somedir")
    assert "WorkingDirectory=~" in T.render_unit(description="d", exec_start="/bin/x",
                                                 working_directory="~")


def test_render_unit_restart_no_skips_the_vacuous_restart_guards():
    # Under Restart=no there is no restart and StartLimit* is inert, so chokepoint-5 has nothing to guard.
    # Enforcing it would make the caller pass a meaningless burst — a lie about restart behaviour — to
    # express a shape that was already safe. `no` is in _RESTART_VALUES, so contract and guard must agree.
    u = T.render_unit(description="d", exec_start="/bin/x", restart="no", start_limit_burst=1)
    assert "Restart=no" in u
    assert "RestartSec=" in u  # still never omitted — the guarantee is "no render path leaves it out"


def test_render_unit_rejects_restart_sec_at_or_above_the_limit_window():
    # chokepoint: with restart_sec >= start_limit_interval every retry lands OUTSIDE the window, the
    # burst counter never accumulates, and the rate limiter can never engage — so "Restart is bounded by
    # StartLimit*" would be false. Unbounded-slow is benign for boot safety but the guarantee must be true.
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x", restart_sec=60, start_limit_interval=60)


def test_render_unit_rejects_a_latch_window_too_short_to_survive_a_cold_start():
    # chokepoint-5, and the reason the DEFAULTS moved: the caller who passes nothing must get the safe
    # artifact. restart_sec=5 x (burst 3 - 1) = 10s of tolerance would latch `failed` long before a slow
    # sound stack finishes coming up — those were the old defaults, and they are now unrenderable.
    with pytest.raises(ValueError):
        T.render_unit(description="d", exec_start="/bin/x", restart_sec=5, start_limit_burst=3)


def test_render_unit_defaults_alone_survive_a_cold_start_race():
    # The whole point of a chokepoint: no arguments, safe artifact. A caller who already knew the right
    # numbers would not need one.
    u = T.render_unit(description="d", exec_start="/bin/x")
    got = dict(l.split("=", 1) for l in u.splitlines() if "=" in l and not l.startswith("["))
    window = int(got["RestartSec"]) * (int(got["StartLimitBurst"]) - 1)
    assert window >= T._MIN_LATCH_WINDOW_SEC
    assert int(got["RestartSec"]) < int(got["StartLimitIntervalSec"])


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
