"""The macOS service commands, with a stand-in for launchctl (nothing is installed)."""
import plistlib
import socket
import subprocess

import pytest

from lectern import cli, service


class FakeLaunchd:
    def __init__(self):
        self.loaded = False
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args[0])
        code, out = 0, ""
        if args[0] == "bootstrap":
            self.loaded = True
        elif args[0] == "bootout":
            self.loaded = False
        elif args[0] == "print":
            code, out = (0, "\tstate = running\n\tpid = 42\n") if self.loaded else (113, "")
        return subprocess.CompletedProcess(args, code, out, "")


@pytest.fixture
def launchd(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LECTERN_HOME", str(tmp_path / ".lectern"))
    fake = FakeLaunchd()
    monkeypatch.setattr(service, "_launchctl", fake)
    monkeypatch.setattr(service, "_answers", lambda port, timeout=2: fake.loaded)
    monkeypatch.setattr(service, "_port_in_use", lambda port: False)
    return fake


def test_install_writes_the_agent(launchd):
    service.install(8123, "kokoro-fp16")
    agent = plistlib.loads(service.plist_path().read_bytes())
    assert agent["ProgramArguments"][1:] == ["-m", "lectern.cli", "serve", "--port", "8123", "--engine", "kokoro-fp16"]
    assert agent["RunAtLoad"] and agent["KeepAlive"]
    assert agent["StandardOutPath"] == agent["StandardErrorPath"] == str(service.log_path())
    assert service.log_path().stat().st_mode & 0o777 == 0o600
    assert "token" not in str(agent).lower()
    assert launchd.loaded


def test_install_again_replaces_the_service(launchd):
    service.install(8123, "kokoro-fp16")
    launchd.calls.clear()
    service.install(8124, "kokoro-fp16")
    assert launchd.calls.index("bootout") < launchd.calls.index("bootstrap")
    assert service._installed_port() == 8124


def test_install_refuses_a_busy_port(launchd, monkeypatch):
    monkeypatch.setattr(service, "_port_in_use", lambda port: True)
    with pytest.raises(SystemExit, match="already in use"):
        service.install(8123, "kokoro-fp16")
    assert not service.plist_path().exists() and not launchd.loaded


def test_status_restart_and_uninstall(launchd, capsys):
    service.install(8123, "kokoro-fp16")
    history = service.store.home() / "history.db"
    history.write_text("kept")
    service.status()
    assert "Running (pid 42) on http://127.0.0.1:8123" in capsys.readouterr().out
    launchd.calls.clear()
    service.log_path().unlink()
    service.restart()
    assert service.log_path().stat().st_mode & 0o777 == 0o600
    assert "bootout" in launchd.calls and "bootstrap" in launchd.calls
    service.uninstall()
    assert not service.plist_path().exists() and not launchd.loaded
    assert history.read_text() == "kept" and service.log_path().exists()
    with pytest.raises(SystemExit):
        service.status()
    with pytest.raises(SystemExit, match="not installed"):
        service.restart()


def test_port_in_use():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert service._port_in_use(port)
    assert not service._port_in_use(port)


def test_command_line(monkeypatch):
    seen = []
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    monkeypatch.setattr(cli, "engine_from", lambda name: None)
    monkeypatch.setattr(service, "install", lambda port, engine: seen.append((port, engine)))
    cli.main(["service", "install", "--port", "9000", "--engine", "kokoro-fp16"])
    assert seen == [(9000, "kokoro-fp16")]
