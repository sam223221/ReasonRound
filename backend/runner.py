"""Compile and run a student's Solution.cs against a hidden test harness.

C# is compiled by calling Roslyn (`csc.dll`) directly against the reference assemblies,
which takes a second or two instead of the many seconds `dotnet build` needs, and run
on the shared .NET runtime.

Two backends:
  docker  a throwaway .NET SDK container per run: no network, read-only root, dropped
          capabilities, an unprivileged user, memory/CPU/process limits. The sandbox; use it
          for real students (LEAGUE_RUNNER=docker, or auto when Docker is up).
  local   the same script as a child process of the server, in its own process group that is
          killed whole on a timeout. NOT a sandbox: student code runs as the server's user and
          can read what the server can. It only runs when LEAGUE_ALLOW_UNSANDBOXED=1 says so
          (the app's own image sets it; see the README on deployment).

`auto` prefers docker, then local (when allowed). At most LEAGUE_RUNNER_SLOTS runs at once;
a run that can't get a slot within SLOT_WAIT seconds is refused as busy, so a burst of Run
presses can't hold the server's worker threads indefinitely.
"""

import functools
import io
import os
import re
import secrets
import shutil
import signal
import subprocess
import tarfile
import tempfile
import threading
import time

from . import config, lessons

OUTPUT_LIMIT = 64_000
LOCAL_TIMEOUT = 60  # seconds a local run may take in all (compile + run) before its process group is killed
DRAIN_WAIT = 2  # seconds to collect output after that kill, and again for the shell to exit
SLOT_WAIT = 20  # seconds a run waits for a free slot before it is refused as busy
BACKEND_TTL = 60  # seconds the detected backend is remembered (`docker info` takes ~0.6 s)
_slots = threading.BoundedSemaphore(config.RUNNER_SLOTS)

BUSY = "The C# runner is busy. Try again in a moment."
UNSANDBOXED = (
    "LEAGUE_RUNNER=local runs student code without a sandbox, so it is off. "
    "Use LEAGUE_RUNNER=docker, or set LEAGUE_ALLOW_UNSANDBOXED=1 to accept the risk."
)

# Compiles every .cs file in the working directory into app.dll, then runs it.
# Prints the compiler output, then SEP, then the program output, then SEP + "EXIT:<code>".
SCRIPT = r"""
D="${DOTNET_ROOT:-/usr/share/dotnet}"
CSC=$(ls "$D"/sdk/*/Roslyn/bincore/csc.dll | sort -V | tail -1)
REF=$(ls -d "$D"/packs/Microsoft.NETCore.App.Ref/*/ref/net* | sort -V | tail -1)
FW=$(ls "$D"/shared/Microsoft.NETCore.App | sort -V | tail -1)
REFS=""
for f in "$REF"/*.dll; do REFS="$REFS -r:$f"; done
timeout -s KILL 30s "$D/dotnet" "$CSC" -nologo -noconfig -nostdlib -warn:0 -langversion:latest -nullable:disable \
  -target:exe -out:app.dll $REFS *.cs 2>&1
code=$?
if [ $code -ne 0 ]; then echo "$1COMPILE:$code"; exit 3; fi
printf '{"runtimeOptions":{"framework":{"name":"Microsoft.NETCore.App","version":"%s"}}}' "$FW" > app.runtimeconfig.json
echo "$1"
timeout -s KILL 8s "$D/dotnet" app.dll 2>&1
code=$?
echo
echo "$1EXIT:$code"
"""

ENV = {
    "HOME": "/tmp",
    "TMPDIR": "/tmp",
    "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
    "DOTNET_NOLOGO": "1",
    "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1",
    "DOTNET_gcServer": "0",
    "DOTNET_TieredPGO": "0",
}


class RunnerUnavailable(Exception):
    pass


@functools.cache
def _local_dotnet() -> str | None:
    """The .NET root if a usable SDK and `timeout` exist on this machine."""
    dotnet = shutil.which("dotnet")
    if not dotnet or not shutil.which("timeout"):
        return None
    root = os.path.dirname(os.path.realpath(dotnet))
    try:
        ok = subprocess.run([dotnet, "--list-sdks"], capture_output=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return root if ok else None


def _docker() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _local_allowed() -> str | None:
    return _local_dotnet() if config.ALLOW_UNSANDBOXED else None


def _detect() -> str | None:
    if config.RUNNER == "local":
        return "local" if _local_allowed() else None
    if config.RUNNER == "docker":
        return "docker" if _docker() else None
    if _docker():
        return "docker"
    return "local" if _local_allowed() else None


_cached: tuple[float, str | None] | None = None


def backend() -> str | None:
    """docker | local | None, remembered for BACKEND_TTL seconds."""
    global _cached
    now = time.monotonic()
    if _cached is None or now - _cached[0] > BACKEND_TTL:
        _cached = (now, _detect())
    return _cached[1]


def _execute(files: dict[str, str]) -> dict:
    """Compile and run. Returns {compiled, compile_output, output, timed_out}."""
    which = backend()
    if not which:
        if config.RUNNER == "local" and not config.ALLOW_UNSANDBOXED:
            raise RunnerUnavailable(UNSANDBOXED)
        raise RunnerUnavailable("C# isn't available on the server. Start Docker, or install the .NET SDK, then try again.")
    sep = "@@" + secrets.token_hex(6) + "@@"
    files = {"GlobalUsings.cs": lessons.GLOBAL_USINGS, **files}
    if not _slots.acquire(timeout=SLOT_WAIT):
        raise RunnerUnavailable(BUSY)
    try:
        raw, killed = _run_local(files, sep) if which == "local" else _run_docker(files, sep)
    finally:
        _slots.release()
    if sep + "COMPILE:" in raw or sep not in raw:
        compile_out, _, code = raw.partition(sep + "COMPILE:")
        return {"compiled": False, "compile_output": compile_out, "output": "", "timed_out": killed or code.strip() == "137"}
    compile_out, _, rest = raw.partition(sep + "\n")
    output, _, code = rest.rpartition(sep + "EXIT:")
    # GNU timeout exits 124, or 128+9 when it has to send SIGKILL.
    return {"compiled": True, "compile_output": compile_out, "output": output, "timed_out": killed or code.strip() in ("124", "137")}


def _run_local(files, sep):
    with tempfile.TemporaryDirectory(prefix="league-") as work:
        for name, text in files.items():
            with open(os.path.join(work, name), "w") as f:
                f.write(text)
        env = {**ENV, "PATH": os.environ.get("PATH", ""), "DOTNET_ROOT": _local_dotnet(), "TMPDIR": work, "HOME": work}
        # Its own process group, so a timeout (or anything the program left running) is killed whole,
        # not just the shell at the top.
        proc = subprocess.Popen(
            ["sh", "-c", SCRIPT, "runner", sep], cwd=work, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True,
        )
        killed = False
        try:
            out, _ = proc.communicate(timeout=LOCAL_TIMEOUT)
        except subprocess.TimeoutExpired:
            killed = True
            _kill_group(proc.pid)
            out = _drain(proc)
        finally:
            _kill_group(proc.pid)
        return (out or b"")[:OUTPUT_LIMIT].decode(errors="replace"), killed


def _drain(proc: subprocess.Popen) -> bytes:
    """What a killed run wrote, collected within seconds. A process the program started in a session of
    its own (`setsid`) escapes the group kill and can hold the output pipe open for ever; waiting for
    the pipe's end then would hang this request and its runner slot. So stop reading after DRAIN_WAIT,
    close the pipe and keep what was read."""
    try:
        out, _ = proc.communicate(timeout=DRAIN_WAIT)
        return out or b""
    except subprocess.TimeoutExpired as e:
        out = e.stdout or b""
    if proc.stdout:
        proc.stdout.close()
    try:
        proc.wait(timeout=DRAIN_WAIT)
    except subprocess.TimeoutExpired:
        pass
    return out


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _run_docker(files, sep):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    name = "league-run-" + secrets.token_hex(6)
    cmd = [
        "docker", "run", "--rm", "-i", "--name", name,
        "--network", "none", "--memory", "768m", "--cpus", "2", "--pids-limit", "256",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--read-only",
        "--tmpfs", "/work:rw,exec,nosuid,size=64m,mode=1777", "--tmpfs", "/tmp:rw,exec,nosuid,size=64m,mode=1777",
        "--user", "65534:65534", "--workdir", "/work",
        *[x for k, v in ENV.items() for x in ("-e", f"{k}={v}")],
        config.DOTNET_IMAGE, "sh", "-c", "tar -x -C /work && cd /work && " + SCRIPT, "runner", sep,
    ]
    try:
        proc = subprocess.run(cmd, input=buf.getvalue(), capture_output=True, timeout=75)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", name], capture_output=True)
        return "", True
    if proc.returncode == 125:
        raise RunnerUnavailable("Docker couldn't start the C# container. Check that the .NET SDK image is pulled.")
    return proc.stdout[:OUTPUT_LIMIT].decode(errors="replace"), False


def _clean_compile(text: str, student_file: str = "Solution.cs") -> str:
    """Errors with the student's line numbers; errors in hidden files only if nothing else."""
    errors = [l.strip() for l in text.splitlines() if ": error " in l]
    mine = [re.sub(rf"^{re.escape(student_file)}\((\d+),\d+\): ", r"line \1: ", l) for l in errors if l.startswith(student_file)]
    others = [re.sub(r"^\w+\.cs\(\d+,\d+\): ", "", l) for l in errors if not l.startswith(student_file)]
    lines = mine or others or [l for l in text.splitlines() if l.strip()]
    return "\n".join(dict.fromkeys(lines[:30]))


def run(exercise: dict, code: str) -> dict:
    """Returns {status, tests: [{name, passed, message}], compile_error, output}.

    status: passed | failed | compile_error | timeout
    Raises RunnerUnavailable when C# can't run at all, which is not the student's fault.
    """
    mark = "#" + secrets.token_hex(6) + "#"
    r = _execute({"Solution.cs": code, "Tests.cs": lessons.harness(exercise, mark)})
    names = [name for name, _, _ in exercise["tests"]]
    if not r["compiled"]:
        return {
            "status": "timeout" if r["timed_out"] else "compile_error",
            "compile_error": None if r["timed_out"] else _clean_compile(r["compile_output"]),
            "tests": [{"name": n, "passed": False, "message": None} for n in names],
            "output": "",
        }
    results, output = {}, []
    for line in r["output"].splitlines():
        if line.startswith(mark):
            verdict, _, rest = line[len(mark):].partition("\t")
            name, _, message = rest.partition("\t")
            results[name] = {"name": name, "passed": verdict == "PASS", "message": message or None}
        elif line.strip():
            output.append(line)
    timed_out = r["timed_out"]
    tests = [results.get(n, {"name": n, "passed": False, "message": "Timed out" if timed_out else "Did not run"}) for n in names]
    passed = all(t["passed"] for t in tests)
    return {
        "status": "timeout" if timed_out and not passed else ("passed" if passed else "failed"),
        "compile_error": None,
        "tests": tests,
        "output": "\n".join(output)[-4000:],
    }


def run_program(source: str) -> dict:
    """Compile and run one top-level-statements program. Used to verify answer keys."""
    r = _execute({"Program.cs": source})
    return {
        "compiled": r["compiled"],
        "compile_error": None if r["compiled"] else r["compile_output"],
        "output": r["output"].strip()[-4000:],
        "timed_out": r["timed_out"],
    }
