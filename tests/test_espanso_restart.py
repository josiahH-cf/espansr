"""Espanso restart verification: return codes are checked and the daemon must
report running afterwards (``espansr.integrations.espanso.restart_espanso``
and ``_restart_espanso_wsl2``)."""

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from espansr.integrations import espanso

# The conftest autouse fixture replaces ``restart_espanso`` with a MagicMock for
# every test; capturing the real function at import time (before any fixture
# runs) lets these tests exercise the actual implementation.
_real_restart_espanso = espanso.restart_espanso
_real_restart_espanso_wsl2 = espanso._restart_espanso_wsl2


def _cp(argv, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr=stderr)


def _runner(restart_rc=0, status_outputs=("espanso is running\n",), status_rc=None):
    """Build a subprocess.run stand-in: restart returns ``restart_rc``, each
    status call pops the next entry of ``status_outputs``."""
    remaining = list(status_outputs)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        command = " ".join(str(part) for part in argv)
        if argv == espanso._WSL_RESTART_ARGV or ("restart" in command and "status" not in command):
            return _cp(argv, restart_rc, stderr="boom" if restart_rc else "")
        output = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        rc = status_rc
        if rc is None:
            rc = 0 if espanso._output_reports_running(output) else 1
        return _cp(argv, rc, stdout=output)

    return fake_run, calls


def test_output_reports_running_rejects_negative_form():
    assert espanso._output_reports_running("espanso is running\n") is True
    assert espanso._output_reports_running("espanso is not running\n") is False
    assert espanso._output_reports_running("Warning: x\nespanso is running\n") is True
    assert espanso._output_reports_running("") is False


def test_restart_native_verifies_status(tmp_path):
    fake_run, calls = _runner()
    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso, "_find_espanso_executable", return_value="/usr/bin/espanso"),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is True

    assert calls[0] == ["/usr/bin/espanso", "restart"]
    assert calls[1] == ["/usr/bin/espanso", "status"]


def test_restart_native_polls_until_running(capsys):
    not_yet = "espanso is not running\n"
    fake_run, calls = _runner(status_outputs=(not_yet, not_yet, "espanso is running\n"))
    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso, "_find_espanso_executable", return_value="/usr/bin/espanso"),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep") as sleep,
    ):
        assert _real_restart_espanso() is True

    assert [c for c in calls if c[-1] == "status"] == [["/usr/bin/espanso", "status"]] * 3
    assert sleep.call_count == 2


def test_restart_native_fails_on_nonzero_exit(capsys):
    fake_run, calls = _runner(restart_rc=2)
    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso, "_find_espanso_executable", return_value="/usr/bin/espanso"),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is False

    out = capsys.readouterr().out
    assert "Espanso restart failed (exit 2)" in out
    assert "boom" in out
    assert all(c[-1] != "status" for c in calls)  # no point verifying a failed launch


def test_restart_native_fails_when_status_never_reports_running(capsys):
    fake_run, calls = _runner(status_outputs=("espanso is not running\n",))
    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso, "_find_espanso_executable", return_value="/usr/bin/espanso"),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is False

    assert "did not report running" in capsys.readouterr().out
    assert len([c for c in calls if c[-1] == "status"]) == 5


def test_restart_returns_false_silently_without_executable(capsys):
    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "_find_espanso_executable", return_value=None),
        patch.object(espanso.subprocess, "run") as run,
    ):
        assert _real_restart_espanso() is False
    run.assert_not_called()
    assert capsys.readouterr().out == ""


def test_restart_windows_hides_console_window():
    fake_run, _ = _runner()
    seen = {}

    def recording_run(argv, **kwargs):
        seen.update(kwargs)
        return fake_run(argv, **kwargs)

    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "is_windows", return_value=True),
        patch.object(espanso, "_find_espanso_executable", return_value=r"C:\espanso\espanso.cmd"),
        patch.object(espanso.subprocess, "run", side_effect=recording_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is True
    assert seen["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_restart_wsl2_uses_noprofile_and_verifies_status():
    fake_run, calls = _runner()
    with (
        patch.object(espanso, "is_wsl2", return_value=True),
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso, "_restart_espanso_wsl2", _real_restart_espanso_wsl2),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is True

    assert calls[0][:3] == ["powershell.exe", "-NoProfile", "-NonInteractive"]
    script = calls[0][-1]
    assert (
        script.index("New-CimInstance")
        < script.index("service stop")
        < script.index("Invoke-CimMethod -ClassName Win32_Process -MethodName Create")
    )
    assert "ShowWindow = [uint16]0" in script
    assert "service start" in script
    assert calls[1] == espanso._WSL_STATUS_ARGV


@pytest.fixture
def host_install(tmp_path, monkeypatch):
    """Keep service commands from falling through to a real installation on PATH."""
    install = tmp_path / "Owner's Espanso [test]"
    install.mkdir()
    powershell_dir = Path(shutil.which("powershell.exe")).parent
    monkeypatch.setenv("PATH", os.pathsep.join([str(install), str(powershell_dir)]))
    monkeypatch.setenv("PATHEXT", ".EXE;.CMD")
    return install


@pytest.mark.skipif(sys.platform != "win32", reason="Run the WSL host command on Windows")
def test_wsl_status_prefers_sibling_daemon_and_preserves_launcher_exit(host_install):
    """Exercise the real PowerShell command without starting or stopping a service."""
    install = host_install
    (install / "espanso.cmd").write_text("@echo launcher %1\n@exit /b 7\n", encoding="ascii")

    # A standalone launcher is still usable, and its failure must reach the caller.
    result = espanso._run_quiet(espanso._WSL_STATUS_ARGV, timeout=15)
    assert result.stdout.strip() == "launcher status"
    assert result.returncode == 7

    # where.exe reports the path of its argument, proving the sibling received "status".
    marker = install / "status.cmd"
    marker.touch()
    system = Path(os.environ["SystemRoot"]) / "System32"
    shutil.copyfile(system / "where.exe", install / "espansod.exe")
    result = espanso._run_quiet(espanso._WSL_STATUS_ARGV, timeout=15)
    assert result.returncode == 0
    assert str(marker).lower() in result.stdout.lower()


@pytest.mark.parametrize("output,code", [("", 0), ("espanso is running", 1)])
def test_wsl_status_requires_positive_output_and_success(output, code):
    fake_run, _ = _runner(status_outputs=(output,), status_rc=code)
    with patch.object(espanso.subprocess, "run", side_effect=fake_run):
        assert not espanso._wait_for_espanso_running(espanso._WSL_STATUS_ARGV, attempts=1)


@pytest.mark.skipif(sys.platform != "win32", reason="Run the WSL host command on Windows")
@pytest.mark.parametrize("result, expected", [("0", 0), ("5", 5), ("$null", 1)])
def test_wsl_launch_passes_a_quoted_command_and_checks_wmi(host_install, result, expected):
    """Use a disposable batch launcher and intercept WMI before it creates a process."""
    install = host_install
    launcher = install / "espanso.cmd"
    launcher.write_text('@echo %*>"%~dp0called.txt"\n', encoding="ascii")
    intercept = (
        "function Invoke-CimMethod { param($ClassName, $MethodName, $Arguments, $ErrorAction) "
        "Write-Host $Arguments.CommandLine; "
        "Write-Host $Arguments.ProcessStartupInformation.ShowWindow; "
        f"return @{{ ReturnValue = {result} }} }}; "
    )
    *args, script = espanso._WSL_RESTART_ARGV
    proc = espanso._run_quiet([*args, intercept + script], timeout=15)
    assert (install / "called.txt").read_text().strip() == "service stop"
    assert proc.stdout.splitlines() == [f'cmd.exe /d /s /c ""{launcher}" service start"', "0"]
    assert proc.returncode == expected


def test_restart_wsl2_reports_failure(capsys):
    fake_run, calls = _runner(restart_rc=1)
    with (
        patch.object(espanso, "is_wsl2", return_value=True),
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso, "_restart_espanso_wsl2", _real_restart_espanso_wsl2),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is False
    assert calls == [espanso._WSL_RESTART_ARGV]
    assert "Windows PowerShell" in capsys.readouterr().out


def test_restart_handles_subprocess_errors(capsys):
    with (
        patch.object(espanso, "is_wsl2", return_value=True),
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso, "_restart_espanso_wsl2", _real_restart_espanso_wsl2),
        patch.object(
            espanso.subprocess, "run", side_effect=subprocess.TimeoutExpired("powershell.exe", 20)
        ),
    ):
        assert _real_restart_espanso() is False
    assert "Espanso restart failed" in capsys.readouterr().out


def test_restart_espanso_wsl2_helper_reports_success_only_when_running(capsys):
    fake_run, calls = _runner(status_outputs=("espanso is running\n",))
    with (
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso_wsl2() is True
    assert "Espanso restarted successfully." in capsys.readouterr().out
    assert all(call[1] == "-NoProfile" for call in calls)
    assert calls[-1] == espanso._WSL_STATUS_ARGV


def test_restart_espanso_wsl2_helper_prints_note_when_not_running(capsys):
    fake_run, _ = _runner(status_outputs=("espanso is not running\n",))
    with (
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso_wsl2() is False
    out = capsys.readouterr().out
    assert "restarted successfully" not in out
    assert "Run 'espanso restart' from Windows PowerShell" in out


def _recording_run(seen):
    def fake_run(argv, **kwargs):
        seen.append((list(argv), kwargs))
        command = " ".join(str(part) for part in argv)
        if "status" in command:
            return _cp(argv, 0, stdout="espanso is running\n")
        return _cp(argv, 0)

    return fake_run


def test_restart_command_does_not_inherit_pipes():
    """The daemon spawned by a restart must not inherit captured output pipes.

    With captured pipes the call never sees end-of-file while the daemon lives,
    which hung ``espansr setup`` on Windows; only the status poll reads output.
    """
    seen = []
    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "is_windows", return_value=True),
        patch.object(espanso, "_find_espanso_executable", return_value="C:/espanso.cmd"),
        patch.object(espanso, "_restart_espanso_outside_job_windows", return_value=False),
        patch.object(espanso.subprocess, "run", side_effect=_recording_run(seen)),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is True

    restart_argv, restart_kwargs = seen[0]
    assert restart_argv == ["C:/espanso.cmd", "restart"]
    for handle in ("stdin", "stdout", "stderr"):
        assert restart_kwargs[handle] is subprocess.DEVNULL, handle
    assert "capture_output" not in restart_kwargs
    assert seen[1][1].get("capture_output") is True


def test_wsl2_service_commands_do_not_inherit_pipes():
    seen = []
    with (
        patch.object(espanso, "is_windows", return_value=False),
        patch.object(espanso.subprocess, "run", side_effect=_recording_run(seen)),
        patch("time.sleep"),
    ):
        _real_restart_espanso_wsl2()

    assert [argv for argv, _ in seen] == [espanso._WSL_RESTART_ARGV, espanso._WSL_STATUS_ARGV]
    for handle in ("stdin", "stdout", "stderr"):
        assert seen[0][1][handle] is subprocess.DEVNULL, handle
    assert seen[1][1].get("capture_output") is True


# ── Native Windows: the daemon is started outside the caller's job object ─────

_real_espanso_job_membership = espanso.espanso_job_membership
_WINDOWS_EXE = r"C:\Esp\espansod.exe"


def _decoded_script(argv):
    assert argv[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    return base64.b64decode(argv[4]).decode("utf-16-le")


def _windows_runner(wmi_rc=0):
    seen = []

    def fake_run(argv, **kwargs):
        seen.append((list(argv), kwargs))
        if argv[0] == "powershell.exe":
            return _cp(argv, wmi_rc)
        if argv[-1] == "status":
            return _cp(argv, 0, stdout="espanso is running\n")
        return _cp(argv, 0)

    return fake_run, seen


def test_restart_windows_starts_daemon_outside_the_callers_job():
    """An agent host or IDE that groups its children in a job would otherwise
    take Espanso down with it when it closes, leaving every trigger dead."""
    fake_run, seen = _windows_runner()
    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "is_windows", return_value=True),
        patch.object(espanso, "_find_espanso_executable", return_value=_WINDOWS_EXE),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is True

    argvs = [argv for argv, _ in seen]
    assert argvs[0] == [_WINDOWS_EXE, "service", "stop"]
    script = _decoded_script(argvs[1])
    assert "Invoke-CimMethod -ClassName Win32_Process -MethodName Create" in script
    assert f"'\"{_WINDOWS_EXE}\" service start'" in script
    assert "ShowWindow = [uint16]0" in script
    assert argvs[2] == [_WINDOWS_EXE, "status"]
    assert not any(argv[-1] == "restart" for argv in argvs)
    for _, kwargs in seen[:2]:
        for handle in ("stdin", "stdout", "stderr"):
            assert kwargs[handle] is subprocess.DEVNULL, handle


def test_restart_windows_falls_back_to_espanso_restart_when_wmi_start_fails():
    fake_run, seen = _windows_runner(wmi_rc=1)
    with (
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "is_windows", return_value=True),
        patch.object(espanso, "_find_espanso_executable", return_value=_WINDOWS_EXE),
        patch.object(espanso.subprocess, "run", side_effect=fake_run),
        patch("time.sleep"),
    ):
        assert _real_restart_espanso() is True

    argvs = [argv for argv, _ in seen]
    assert [_WINDOWS_EXE, "restart"] in argvs
    assert argvs[-1] == [_WINDOWS_EXE, "status"]


def test_windows_wmi_start_script_quotes_paths_and_wraps_batch_files():
    script = espanso._windows_wmi_start_script(r"C:\Users\o'brien\espansod.exe")
    assert r"""'"C:\Users\o''brien\espansod.exe" service start'""" in script
    batch = espanso._windows_wmi_start_script(r"C:\Esp\espanso.cmd")
    assert r"""'cmd.exe /c "C:\Esp\espanso.cmd" service start'""" in batch


def test_espansod_pids_parses_tasklist_csv():
    output = (
        '"espansod.exe","6760","Console","1","15,668 K"\n'
        '"espansod.exe","27592","Console","1","28,940 K"\n'
    )
    with patch.object(espanso, "_run_quiet", return_value=_cp([], 0, stdout=output)):
        assert espanso._espansod_pids() == [6760, 27592]
    none_running = "INFO: No tasks are running which match the specified criteria.\n"
    with patch.object(espanso, "_run_quiet", return_value=_cp([], 0, stdout=none_running)):
        assert espanso._espansod_pids() == []


def test_espanso_job_membership_maps_each_process():
    with (
        patch.object(espanso, "is_windows", return_value=True),
        patch.object(espanso, "is_wsl2", return_value=False),
        patch.object(espanso, "_espansod_pids", return_value=[11, 22]),
        patch.object(espanso, "_process_in_job", side_effect=lambda pid: pid == 22),
    ):
        assert _real_espanso_job_membership() == {11: False, 22: True}


def test_espanso_job_membership_is_none_off_windows():
    with patch.object(espanso, "is_windows", return_value=False):
        assert _real_espanso_job_membership() is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job objects only")
def test_process_in_job_reads_a_real_process():
    assert espanso._process_in_job(os.getpid()) in (True, False)
