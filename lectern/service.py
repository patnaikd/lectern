"""Run the server as a macOS service: a launchd LaunchAgent for the current user.

It starts at login and launchd starts it again if it stops. The agent runs this
Python environment and this copy of the code, so install it again after moving
the folder.
"""
import http.client
import os
import plistlib
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import store

LABEL = "com.github.patnaikd.lectern"
START_TIMEOUT = 60  # seconds; loading the model takes a while on a slow disk


def plist_path():
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def log_path():
    return store.home() / "service.log"


def plist(port, engine):
    env = {"PYTHONUNBUFFERED": "1"}
    # launchd does not pass on the shell's environment
    env.update({k: os.path.abspath(os.environ[k]) for k in ("LECTERN_HOME", "LECTERN_MODELS") if os.environ.get(k)})
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-m", "lectern.cli", "serve", "--port", str(port), "--engine", engine],
        "EnvironmentVariables": env,
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Interactive",  # someone is waiting for the audio
        "Umask": 0o077,
        "StandardOutPath": str(log_path()),
        "StandardErrorPath": str(log_path()),
    }


def _launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _domain():
    return f"gui/{os.getuid()}"


def _target():
    return f"{_domain()}/{LABEL}"


def _loaded():
    """launchd's description of the service, or None if it is not loaded."""
    result = _launchctl("print", _target())
    return result.stdout if result.returncode == 0 else None


def _pid(description):
    for line in (description or "").splitlines():
        key, _, value = line.strip().partition(" = ")
        if key == "pid":
            return int(value)
    return None


def _installed_port():
    args = plistlib.loads(plist_path().read_bytes())["ProgramArguments"]
    return int(args[args.index("--port") + 1])


def _port_in_use(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _answers(port, timeout=2):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        response.read()
        return response.status == 200 and (response.getheader("Server") or "").startswith("lectern")
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def _wait_until_answering(port):
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if _loaded() and _answers(port):
            return
        time.sleep(0.5)
    sys.exit(f"the service did not answer on port {port} within {START_TIMEOUT}s. See {log_path()}")


def _stop():
    if not _loaded():
        return
    result = _launchctl("bootout", _target())
    for _ in range(100):  # bootout can return before the job is gone
        if not _loaded():
            return
        time.sleep(0.1)
    sys.exit(f"could not stop the service: {result.stderr.strip()}")


def _start():
    # launchd would create a missing log readable by everyone
    os.close(os.open(log_path(), os.O_WRONLY | os.O_CREAT, 0o600))
    _launchctl("enable", _target())  # undoes an earlier `launchctl disable`
    result = _launchctl("bootstrap", _domain(), str(plist_path()))
    if result.returncode:
        sys.exit(f"launchctl bootstrap failed: {result.stderr.strip()}")


def install(port, engine):
    if not 0 < port < 65536:
        sys.exit("--port must be from 1 to 65535")
    _stop()  # so that installing again replaces the service
    if _port_in_use(port):
        if plist_path().exists():  # put the old service back rather than leave none
            _start()
        sys.exit(f"port {port} is already in use. Stop what is using it, or pass another --port.")
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(plist(port, engine)))
    _start()
    _wait_until_answering(port)
    print(f"Installed. lectern is serving on http://127.0.0.1:{port} and starts when you log in.")
    print(f"Install the userscript: http://127.0.0.1:{port}/lectern.user.js")
    print(f"Log: {log_path()}")


def _need_installed():
    if not plist_path().exists():
        sys.exit("the service is not installed. Run: lectern service install")


def restart():
    _need_installed()
    port = _installed_port()
    _stop()
    if _port_in_use(port):
        sys.exit(f"port {port} is already in use by another program. The service is stopped.")
    _start()
    _wait_until_answering(port)
    print(f"Restarted. lectern is serving on http://127.0.0.1:{port}")


def uninstall():
    installed = plist_path().exists()
    _stop()
    plist_path().unlink(missing_ok=True)
    if installed:
        print(f"Uninstalled. Your reading history, token and log are still in {store.home()}")
    else:
        print("The service is not installed.")


def status():
    """Print the state. Exit with 1 unless the service is running and answering."""
    if not plist_path().exists():
        print("Not installed.")
        sys.exit(1)
    port = _installed_port()
    description = _loaded()
    pid = _pid(description)
    answering = bool(pid) and _answers(port)
    if answering:
        print(f"Running (pid {pid}) on http://127.0.0.1:{port}")
    elif pid:
        print(f"Running (pid {pid}) but not answering on port {port} yet")
    elif description:
        print("Loaded but not running; launchd will try to start it again")
    else:
        print("Installed but not loaded. Run: lectern service restart")
    print(f"Log: {log_path()}")
    if not answering:
        sys.exit(1)
