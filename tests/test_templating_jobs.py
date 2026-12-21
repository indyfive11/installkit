"""Slice 3 — timer-driven jobs (Type=oneshot + .timer) and the preview-then-apply plan diff.

Hermetic: every test renders to a string or writes under pytest's tmp_path. Each boot-safety rule the renderer
enforces gets a refusal test AND an acceptance test (a guard that refuses everything proves nothing)."""
from __future__ import annotations

import os
import stat

import pytest

from installkit import templating as T


def _lines(text: str) -> list[str]:
    return text.splitlines()


# ---------------------------------------------------------------- render_oneshot: the shape

def test_oneshot_renders_the_real_shape_type_oneshot_no_install_section():
    out = T.render_oneshot(description="sweep the board", exec_start="%h/.local/bin/tool sweep")
    ls = _lines(out)
    assert "Type=oneshot" in ls
    assert "ExecStart=%h/.local/bin/tool sweep" in ls
    assert "Restart=no" in ls
    assert "TimeoutStartSec=600" in ls
    assert "[Install]" not in ls            # a timer-triggered job has no [Install], like all 24 real ones
    assert ls.index("[Service]") < ls.index("Type=oneshot") < ls.index("ExecStart=%h/.local/bin/tool sweep")


def test_oneshot_renders_every_directive_the_real_units_use():
    out = T.render_oneshot(
        description="job", exec_start="/usr/local/bin/job --plan",
        working_directory="/var/tmp", environment_file="%h/.config/job/env",
        environment=("PATH=%h/.local/bin:/usr/bin", "JOB_MODE=plan"),
        wants=("network-online.target",), after=("default.target",),
        condition_path_exists=("%h/.local/bin/job",),
        documentation=("file:%h/.local/bin/job",), nice=10, ioscheduling_class="idle",
        success_exit_status=("75",), unset_environment=("ZELLIJ", "ZELLIJ_PANE_ID"),
        timeout_start_sec=43200,
    )
    ls = _lines(out)
    for want in ("Documentation=file:%h/.local/bin/job", "Wants=network-online.target", "After=default.target",
                 "ConditionPathExists=%h/.local/bin/job", "WorkingDirectory=/var/tmp", "Nice=10",
                 "IOSchedulingClass=idle", "EnvironmentFile=-%h/.config/job/env",
                 "Environment=PATH=%h/.local/bin:/usr/bin", "Environment=JOB_MODE=plan",
                 "SuccessExitStatus=75", "UnsetEnvironment=ZELLIJ ZELLIJ_PANE_ID", "TimeoutStartSec=43200"):
        assert want in ls, want


def test_oneshot_remain_after_exit_only_when_asked():
    assert "RemainAfterExit" not in T.render_oneshot(description="j", exec_start="/bin/true")
    assert "RemainAfterExit=yes" in _lines(T.render_oneshot(description="j", exec_start="/bin/true", remain_after_exit=True))


def test_oneshot_wanted_by_renders_an_install_section():
    out = T.render_oneshot(description="j", exec_start="/bin/true", wanted_by="multi-user.target")
    assert _lines(out)[-2:] == ["[Install]", "WantedBy=multi-user.target"]


# ---------------------------------------------------------------- rules A, B, E, H: refusal

@pytest.mark.parametrize("field", ["working_directory", "environment_file"])
@pytest.mark.parametrize("root", ["/mnt/x", "/media/y", "/run/media/z", "/net/w", "/misc/v", "/automount/u"])
def test_oneshot_refuses_paths_under_a_mount_root(field, root):       # rule B
    with pytest.raises(ValueError, match="mount root"):
        T.render_oneshot(description="j", exec_start="/bin/true", **{field: root})


def test_oneshot_refuses_a_mount_point_condition():                   # rule B
    with pytest.raises(ValueError, match="mount root"):
        T.render_oneshot(description="j", exec_start="/bin/true", condition_path_exists=("/mnt/backup",))


def test_oneshot_accepts_local_and_specifier_paths():                 # the guard is not "refuse every path"
    T.render_oneshot(description="j", exec_start="/bin/true", working_directory="/var/tmp",
                     environment_file="%h/.config/j/env", condition_path_exists=("~/.local/bin/j", "/usr/bin/j"))


@pytest.mark.parametrize("field", ["description", "exec_start", "working_directory", "environment_file",
                                   "documentation", "wanted_by"])
def test_oneshot_refuses_newline_injection(field):                   # rule H / A
    kw = {"description": "j", "exec_start": "/bin/true", field: "x\nRequires=remote.mount"}
    with pytest.raises(ValueError, match="newline"):
        T.render_oneshot(**kw)


def test_oneshot_refuses_newline_injection_through_lists():          # rule H
    for kw in ({"environment": ("A=1\nRequires=x",)}, {"wants": ("a\nRequires=x",)}, {"after": ("a\nExecStartPre=/bin/x",)},
               {"condition_path_exists": ("%h/x\nRequiresMountsFor=/mnt",)}, {"success_exit_status": ("75\nRestart=always",)},
               {"unset_environment": ("Z\nRestart=always",)}, {"documentation": ("file:x\nRequires=y",)}):
        with pytest.raises(ValueError, match="newline"):
            T.render_oneshot(description="j", exec_start="/bin/true", **kw)


def test_oneshot_has_no_parameter_for_a_hard_dependency_or_a_pre_post_action():   # rules A, E, structural
    params = set(T.render_oneshot.__annotations__)
    for forbidden in ("requires", "requisite", "binds_to", "requires_mounts_for", "exec_start_pre", "exec_start_post",
                      "exec_condition", "restart", "condition_path_is_mount_point"):
        assert forbidden not in params
    with pytest.raises(TypeError):
        T.render_oneshot(description="j", exec_start="/bin/true", requires="remote.mount")
    with pytest.raises(TypeError):
        T.render_oneshot(description="j", exec_start="/bin/true", exec_start_pre="/bin/probe-remote")


def test_oneshot_refuses_a_leading_dash_on_paths_and_bad_values():
    with pytest.raises(ValueError, match="'-'"):
        T.render_oneshot(description="j", exec_start="/bin/true", environment_file="-/etc/env")
    with pytest.raises(ValueError, match="KEY=value"):
        T.render_oneshot(description="j", exec_start="/bin/true", environment=("JUSTAWORD",))
    with pytest.raises(ValueError, match="nice"):
        T.render_oneshot(description="j", exec_start="/bin/true", nice=25)
    with pytest.raises(ValueError, match="ioscheduling_class"):
        T.render_oneshot(description="j", exec_start="/bin/true", ioscheduling_class="fast")
    with pytest.raises(ValueError, match="signal names"):
        T.render_oneshot(description="j", exec_start="/bin/true", success_exit_status=("75; rm -rf /",))
    with pytest.raises(ValueError, match="variable names"):
        T.render_oneshot(description="j", exec_start="/bin/true", unset_environment=("A B",))
    with pytest.raises(ValueError, match="wanted_by"):
        T.render_oneshot(description="j", exec_start="/bin/true", wanted_by="multi-user.target.extra")
    with pytest.raises(ValueError, match="description and exec_start"):
        T.render_oneshot(description="", exec_start="/bin/true")


# ---------------------------------------------------------------- rule D: one try, ten seconds

@pytest.mark.parametrize("kw", [{"wanted_by": "multi-user.target"}, {"wanted_by": "default.target"}, {"pulled_in_at_boot": True}])
def test_remote_job_pulled_in_at_boot_is_bounded_to_ten_seconds(kw):
    with pytest.raises(ValueError, match="rule D"):
        T.render_oneshot(description="j", exec_start="/bin/true", touches_remote=True, timeout_start_sec=11, **kw)
    out = T.render_oneshot(description="j", exec_start="/bin/true", touches_remote=True, timeout_start_sec=10, **kw)
    assert "TimeoutStartSec=10" in _lines(out)


def test_rule_d_is_not_a_blanket_cap():
    # A local job pulled in at boot keeps its long timeout; a remote job nobody pulls in at boot too.
    assert "TimeoutStartSec=43200" in _lines(T.render_oneshot(description="j", exec_start="/bin/true", timeout_start_sec=43200, wanted_by="multi-user.target"))
    assert "TimeoutStartSec=900" in _lines(T.render_oneshot(description="j", exec_start="/bin/true", touches_remote=True, timeout_start_sec=900))
    with pytest.raises(ValueError, match="1..86400"):
        T.render_oneshot(description="j", exec_start="/bin/true", timeout_start_sec=0)


# ---------------------------------------------------------------- render_timer

def test_timer_renders_the_two_real_shapes():
    mono = T.render_timer(description="every 2 min", on_boot_sec="2min", on_unit_active_sec="2min")
    assert _lines(mono) == ["[Unit]", "Description=every 2 min", "", "[Timer]", "OnBootSec=2min", "OnUnitActiveSec=2min",
                            "Persistent=false", "", "[Install]", "WantedBy=timers.target"]
    cal = T.render_timer(description="nightly", on_calendar="*-*-* 02:30:00", accuracy_sec="1m", randomized_delay_sec="15m",
                         persistent=True, unit="backup.service")
    assert _lines(cal) == ["[Unit]", "Description=nightly", "", "[Timer]", "OnCalendar=*-*-* 02:30:00", "AccuracySec=1m",
                           "RandomizedDelaySec=15m", "Persistent=true", "Unit=backup.service", "", "[Install]", "WantedBy=timers.target"]
    inact = T.render_timer(description="every 5 min after the last pass", on_unit_inactive_sec="5min", unit="prep.service")
    assert "OnUnitInactiveSec=5min" in _lines(inact) and "OnBootSec" not in _lines(inact)


def test_timer_refuses_no_trigger_and_mixed_triggers():               # rule G
    with pytest.raises(ValueError, match="needs a trigger"):
        T.render_timer(description="t")
    with pytest.raises(ValueError, match="ONE trigger shape"):
        T.render_timer(description="t", on_calendar="daily", on_boot_sec="5min")


def test_timer_persistent_needs_a_calendar():                        # rule F
    with pytest.raises(ValueError, match="persistent needs on_calendar"):
        T.render_timer(description="t", on_unit_active_sec="1min", persistent=True)
    assert "Persistent=false" in _lines(T.render_timer(description="t", on_unit_active_sec="1min"))


@pytest.mark.parametrize("kw", [{"on_boot_sec": "soon"}, {"on_unit_active_sec": "5 minutes"}, {"accuracy_sec": "-1min"},
                                  {"randomized_delay_sec": "1m\nRestart=always"}, {"on_calendar": "-"}, {"on_calendar": "   "},
                                  {"unit": "backup.timer"}, {"description": "t\nRequires=x"}])
def test_timer_refuses_bad_values_and_injection(kw):                  # rule H
    kw = dict(kw, description=kw.get("description", "t"))
    if not any(kw.get(k) is not None for k in ("on_calendar", "on_boot_sec", "on_unit_active_sec", "on_unit_inactive_sec")):
        kw["on_unit_active_sec"] = "1min"
    with pytest.raises(ValueError):
        T.render_timer(**kw)


def test_timer_accepts_systemd_duration_spellings():
    for d in ("90", "2min", "1h 30min", "500ms", "2d", "1w"):
        assert f"OnBootSec={d}" in _lines(T.render_timer(description="t", on_boot_sec=d))


# ---------------------------------------------------------------- writers

def test_write_oneshot_and_write_timer_name_the_files_and_pair_by_default(tmp_path):
    assert T.write_oneshot(str(tmp_path), "sweep", description="s", exec_start="/bin/true") is True
    assert T.write_timer(str(tmp_path), "sweep", description="t", on_unit_active_sec="2min") is True
    assert sorted(os.listdir(tmp_path)) == ["sweep.service", "sweep.timer"]
    assert "Unit=sweep.service" in (tmp_path / "sweep.timer").read_text()        # paired by default
    assert stat.S_IMODE((tmp_path / "sweep.service").stat().st_mode) == 0o644
    # a second write is a no-op (the idempotence spine)
    assert T.write_oneshot(str(tmp_path), "sweep", description="s", exec_start="/bin/true") is False
    assert T.write_timer(str(tmp_path), "sweep", description="t", on_unit_active_sec="2min") is False


# ---------------------------------------------------------------- plan diff: reads, classifies, refuses

def test_plan_classifies_create_replace_unchanged(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    a.write_text("new\n"); b.write_text("old\n")
    plan = T.plan_writes({str(a): ("new\n", 0o644), str(b): ("new\n", 0o644), str(c): ("new\n", 0o600)})
    by = {w.path: w for w in plan}
    assert by[str(a)].action == "unchanged" and by[str(a)].old_sha256 == by[str(a)].new_sha256
    assert by[str(b)].action == "replace" and by[str(b)].old_sha256 != by[str(b)].new_sha256
    assert by[str(c)].action == "create" and by[str(c)].old_sha256 is None and by[str(c)].mode == 0o600
    assert [w.path for w in plan] == sorted(by)             # deterministic order
    assert not c.exists(), "plan_writes wrote something"


def test_plan_refuses_a_symlinked_target_before_any_write(tmp_path):
    real, link, other = tmp_path / "real", tmp_path / "link", tmp_path / "other"
    real.write_text("precious\n"); link.symlink_to(real)
    plan = T.plan_writes({str(link): ("x\n", 0o644), str(other): ("y\n", 0o644)})
    by = {w.path: w for w in plan}
    assert by[str(link)].action == "refuse" and "symlink" in by[str(link)].reason
    with pytest.raises(T.PlanRefused, match="nothing written"):
        T.apply_plan(plan, {str(link): ("x\n", 0o644), str(other): ("y\n", 0o644)})
    assert real.read_text() == "precious\n" and not other.exists(), "the pre-flight must leave the box untouched"


def test_plan_refuses_a_target_under_a_symlinked_directory(tmp_path):
    realdir, linkdir = tmp_path / "realdir", tmp_path / "linkdir"
    realdir.mkdir(); linkdir.symlink_to(realdir, target_is_directory=True)
    target = linkdir / "file"
    plan = T.plan_writes({str(target): ("x\n", 0o644)})
    assert plan[0].action == "refuse" and linkdir.name in plan[0].reason
    assert not (realdir / "file").exists()


def test_apply_plan_writes_only_what_changed_and_then_nothing(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("old\n")
    files = {str(a): ("new\n", 0o644), str(b): ("body\n", 0o600)}
    plan = T.plan_writes(files)
    assert T.apply_plan(plan, files) == {str(a): True, str(b): True}
    again = T.plan_writes(files)
    assert [w.action for w in again] == ["unchanged", "unchanged"]
    assert T.apply_plan(again, files) == {str(a): False, str(b): False}
    mtimes = {p: (tmp_path / p).stat().st_mtime_ns for p in ("a", "b")}
    T.apply_plan(T.plan_writes(files), files)
    assert {p: (tmp_path / p).stat().st_mtime_ns for p in ("a", "b")} == mtimes, "an unchanged file is not touched"


def test_apply_plan_dry_run_writes_nothing(tmp_path):
    a = tmp_path / "a"
    files = {str(a): ("new\n", 0o644)}
    assert T.apply_plan(T.plan_writes(files), files, dry_run=True) == {str(a): True}
    assert not a.exists()


def test_plan_text_shows_the_lines_and_a_diff(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("keep\nold\n"); b.symlink_to(a)
    files = {str(a): ("keep\nnew\n", 0o644), str(b): ("x\n", 0o644)}
    plan = T.plan_writes(files)
    head = T.plan_text(plan)
    assert "REPLACE   " + str(a) in head and "REFUSE    " + str(b) in head
    full = T.plan_text(plan, files)
    assert "-old" in full and "+new" in full and "+keep" not in full
    assert T.plan_text([]) == ""
