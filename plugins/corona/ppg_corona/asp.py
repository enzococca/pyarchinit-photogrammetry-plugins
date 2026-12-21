"""NASA Ames Stereo Pipeline (ASP, Apache-2.0), run as a program: the official build of this computer is downloaded
once (version pinned, SHA-256 checked) into a folder **without spaces**, or found where ``PPG_ASP`` says or on the
PATH; every tool is one call of its binary, read line by line for progress and errors, with a log per step.

ASP cannot run from a folder whose path has spaces: its Python launchers (``parallel_stereo``, ``mapproject``)
build shell commands with unquoted paths. The plugin's own folder often has one (``Application Support`` on macOS),
so the program goes to ``~/.ppg-corona`` instead, and says so; a work folder with spaces is reached through a link
without spaces (:func:`nospace`).

ASP has builds for macOS (arm64, x86_64) and Linux (x86_64, aarch64), none for Windows (there it runs only inside
WSL, which the plugin does not drive).

Citation: Beyer, R. A., Alexandrov, O., McMichael, S. (2018), *The Ames Stereo Pipeline: NASA's open source
software for deriving and processing terrain data*, Earth and Space Science 5, 537-548, doi:10.1029/2018EA000409.
"""
from __future__ import annotations

import hashlib
import os
import platform
import queue
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

VERSION = "3.8.0"
MIN_VERSION = "3.8.0"  # cam_gen --linescan-crop and the options of jitter_solve the chain uses
BASE = "https://github.com/NeoGeographyToolkit/StereoPipeline/releases/download/3.8.0/"
RELEASES = {  # (system, machine): (archive, SHA-256 published by GitHub for the asset)
    ("Darwin", "arm64"): ("StereoPipeline-3.8.0-2026-12-19-arm64-OSX.tar.bz2",
                          "67d78acfe17f3c49af258a97381bc1277b1ca5fe7b40ddaf865389a1443a8227", 368),
    ("Darwin", "x86_64"): ("StereoPipeline-3.8.0-2026-12-19-x86_64-OSX.tar.bz2",
                           "051a24dfeacd5a05b5a8ee0fb07f773beff48388ee6dda93a1316527d7f5ced9", 424),
    ("Linux", "x86_64"): ("StereoPipeline-3.8.0-2026-12-19-x86_64-Linux.tar.bz2",
                          "0923f671801b74fc48a76d69296162e667ae403a6bb0fcfc3c1be0f60a5df050", 705),
    ("Linux", "aarch64"): ("StereoPipeline-3.8.0-2026-12-19-aarch64-Linux.tar.bz2",
                           "9524d292fc2e359ec00c82a784feed0f69d906667b66ad3f23dd1d0c42a89858", 476),
}
LICENCE = "Apache-2.0"
HOMEPAGE = "https://github.com/NeoGeographyToolkit/StereoPipeline"
CITATION = ("Beyer, R. A., Alexandrov, O., McMichael, S. (2018). The Ames Stereo Pipeline: NASA's open source "
            "software for deriving and processing terrain data. Earth and Space Science 5, 537-548. "
            "doi:10.1029/2018EA000409")
USER_AGENT = "pyarchinit-photogrammetry plugin corona"
ENV_VAR = "PPG_ASP"
# variables of the program's Python that must not reach ASP's own Python and GDAL
CLEAN_ENV = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PROJ_DATA", "PROJ_LIB", "GDAL_DATA", "GDAL_DRIVER_PATH",
             "VIRTUAL_ENV", "__PYVENV_LAUNCHER__")
_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%\s*$")
_DIR: Path | None = None  # the plugin's folder (configure())


class AspMissing(RuntimeError):
    """No ASP and none could be installed."""


class AspUnsupported(AspMissing):
    """ASP has no build for this computer (Windows, another processor)."""


class ToolError(RuntimeError):
    """A tool of ASP failed: the message holds its last lines and the log."""

    def __init__(self, message: str, log: Path | None = None):
        super().__init__(message)
        self.log = log


def configure(context) -> None:
    """Remember the plugin's folder (``context.data_dir``)."""
    global _DIR
    _DIR = Path(context.data_dir)


def platform_key(system: str | None = None, machine: str | None = None) -> tuple[str, str]:
    system = system or platform.system()
    machine = machine or platform.machine()
    if machine in ("aarch64", "arm64"):
        machine = "arm64" if system == "Darwin" else "aarch64"
    if machine in ("AMD64", "amd64", "x86_64"):
        machine = "x86_64"
    return system, machine


def unsupported(system: str | None = None, machine: str | None = None) -> str | None:
    """Why ASP cannot be installed here (a sentence), None when it can."""
    from .texts import t

    system, machine = platform_key(system, machine)
    if system == "Windows":
        return t("Ames Stereo Pipeline non ha una versione per Windows: il plugin CORONA funziona su macOS e Linux "
                 "(su Windows solo dentro WSL, a mano).", "Ames Stereo Pipeline has no Windows build: the CORONA "
                 "plugin works on macOS and Linux (on Windows only inside WSL, by hand).")
    if (system, machine) not in RELEASES:
        return t(f"Ames Stereo Pipeline non ha una versione per {system} {machine}.",
                 f"Ames Stereo Pipeline has no build for {system} {machine}.")
    return None


def release(system: str | None = None, machine: str | None = None) -> tuple[str, str, int]:
    """``(url, sha256, size_mb)`` of the archive of this computer; :class:`AspUnsupported` without one."""
    problem = unsupported(system, machine)
    if problem:
        raise AspUnsupported(problem)
    name, sha, size = RELEASES[platform_key(system, machine)]
    return BASE + name, sha, size


_UNSAFE = re.compile(r"[^A-Za-z0-9._/+-]")


def unsafe(path) -> bool:
    """Whether a path holds a character that breaks ASP: its launchers build shell commands without quotes, so only
    letters without accents, digits and ``. _ - + /`` go through (a space, ``&``, ``'``, ``$``, ``(`` ... do not)."""
    return bool(_UNSAFE.search(str(path)))


def install_root(data_dir: Path | None = None) -> tuple[Path, bool]:
    """``(folder, fallback)``: where ASP goes - the plugin's folder when its path is safe (:func:`unsafe`), else
    ``~/.ppg-corona`` (``fallback`` True), else a folder of the system's temporary space."""
    data_dir = Path(data_dir) if data_dir is not None else _DIR
    if data_dir is not None and not unsafe(data_dir.resolve()):
        return data_dir / "asp", False
    for c in (Path.home() / ".ppg-corona", Path("/Users/Shared/ppg-corona"), Path(tempfile.gettempdir()) / "ppg-corona"):
        if not unsafe(c):
            return c / "asp", True
    raise AspMissing("no folder with a plain path (no spaces or symbols) for Ames Stereo Pipeline: set PPG_ASP to an installed copy")


def _bin_of(folder: Path) -> Path | None:
    for c in (folder / "bin", folder):
        if (c / "stereo").is_file() and (c / "parallel_stereo").exists():
            return c
    return None


def find() -> Path | None:
    """The ``bin`` folder of ASP: ``PPG_ASP`` (the install or its bin), the install of the plugin, the PATH."""
    env = os.environ.get(ENV_VAR)
    if env:
        b = _bin_of(Path(env).expanduser())
        if b is not None:
            return b
    try:
        root, _ = install_root()
    except AspMissing:
        root = None
    if root is not None and root.is_dir():
        for d in sorted(root.glob("StereoPipeline-*"), key=lambda p: _numbers(p.name), reverse=True):
            b = _bin_of(d)
            if b is not None:
                return b
    found = shutil.which("parallel_stereo")
    if found:
        b = _bin_of(Path(found).resolve().parent.parent)
        if b is not None:
            return b
    return None


def problem_of(bin_dir: Path | None) -> str | None:
    """What makes an ASP found unusable (a folder with spaces or symbols, a version too old), None when nothing."""
    from .texts import t

    if bin_dir is None:
        return None
    if unsafe(Path(bin_dir).resolve()):
        return t("Ames Stereo Pipeline è in una cartella con spazi o simboli nel percorso e non può funzionare lì: "
                 "spostalo o lascia che il plugin lo installi.", "Ames Stereo Pipeline is in a folder with spaces or "
                 "symbols in its path and cannot work there: move it or let the plugin install it.")
    ver = version(bin_dir)
    if ver and _numbers(ver) < _numbers(MIN_VERSION):
        return t(f"Ames Stereo Pipeline {ver} è troppo vecchio: serve la {MIN_VERSION} o successiva.",
                 f"Ames Stereo Pipeline {ver} is too old: {MIN_VERSION} or later is needed.")
    return None


def _numbers(text: str) -> tuple[int, ...]:
    """``(3, 8, 0)`` of ``3.8.0`` or ``StereoPipeline-3.8.0-...``, for comparing versions."""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    return tuple(int(v) for v in m.groups()) if m else (0, 0, 0)


def can_install() -> bool:
    """Whether installing ASP would help: it can be here, and there is none, or the one found cannot be used."""
    b = find()
    return unsupported() is None and not os.environ.get(ENV_VAR) and (b is None or problem_of(b) is not None)


def clean_env(bin_dir: Path | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in CLEAN_ENV}
    if bin_dir is not None:
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    return env


_VERSIONS: dict = {}


def version(bin_dir: Path | None = None) -> str:
    """``3.8.0`` from ``stereo --version`` (cached per folder), "" when it cannot be read."""
    bin_dir = bin_dir or find()
    if bin_dir is None:
        return ""
    key = str(bin_dir)
    if key in _VERSIONS:
        return _VERSIONS[key]
    try:
        proc = subprocess.run([str(Path(bin_dir) / "stereo"), "--version"], capture_output=True, text=True,
                              timeout=120, env=clean_env(Path(bin_dir)), close_fds=False)
        text = (proc.stdout or "") + (proc.stderr or "")
    except (OSError, subprocess.SubprocessError):
        text = ""
    m = re.search(r"(?:ASP|Ames Stereo Pipeline)\s+v?(\d+\.\d+\.\d+)", text) or re.search(r"(\d+\.\d+\.\d+)", text)
    _VERSIONS[key] = m.group(1) if m else ""
    return _VERSIONS[key]


def where() -> tuple[Path | None, str]:
    """``(bin folder, version)`` of the ASP in use, ``(None, "")`` when there is none."""
    b = find()
    return (b, version(b)) if b is not None else (None, "")


def status_text() -> tuple[str, str]:
    """``(line, tooltip)`` for the pane and the command line: the line names no folder, the tooltip does."""
    from .texts import t

    problem = unsupported()
    if problem:
        return problem, ""
    b, ver = where()
    if b is not None:
        p = problem_of(b)
        if p:
            return p, str(b.parent)
        return (t(f"Ames Stereo Pipeline {ver or '?'} pronto", f"Ames Stereo Pipeline {ver or '?'} ready"),
                str(b.parent))
    _url, _sha, size = release()
    try:
        root, fallback = install_root()
    except AspMissing as exc:
        return str(exc), ""
    note = t(" (in una cartella dal percorso semplice fuori da quella del plugin)",
             " (into a folder with a plain path outside the plugin's)") if fallback else ""
    return (t(f"Ames Stereo Pipeline {VERSION} non è installato: circa {size} MB da scaricare, 1,2 GB su disco{note}",
              f"Ames Stereo Pipeline {VERSION} is not installed: about {size} MB to download, 1.2 GB on disk{note}"),
            str(root))


def _download(url: str, target: Path, sha256: str, progress=None, start=0.0, end=0.8) -> None:
    from .texts import t

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=120) as r, open(target, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        last = 0.0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            now = time.monotonic()
            if progress and total and now - last > 0.2:
                last = now
                progress(start + (end - start) * done / total,
                         t(f"Scarico Ames Stereo Pipeline: {done / 1e6:.0f} di {total / 1e6:.0f} MB",
                           f"Downloading Ames Stereo Pipeline: {done / 1e6:.0f} of {total / 1e6:.0f} MB"))
    if digest.hexdigest() != sha256:
        raise AspMissing(f"the archive of Ames Stereo Pipeline has SHA-256 {digest.hexdigest()}, not the published "
                         f"{sha256}: download refused")


def _extract(archive: Path, folder: Path) -> None:
    tar = shutil.which("tar")
    if tar and platform.system() != "Windows":
        proc = subprocess.run([tar, "-xjf", str(archive), "-C", str(folder)], capture_output=True, text=True,
                              close_fds=False)
        if proc.returncode == 0:
            return
    with tarfile.open(archive, "r:bz2") as z:
        try:
            z.extractall(folder, filter="tar")
        except TypeError:  # Python without extraction filters
            z.extractall(folder)


def install(progress=None, root: Path | None = None) -> Path:
    """Download ASP for this computer into ``root`` (the folder of :func:`install_root`), check it runs, return its
    ``bin`` folder."""
    from .texts import t

    url, sha, _size = release()
    if root is None:
        root, _fallback = install_root()
    root = Path(root)
    if unsafe(root.resolve() if root.exists() else root):
        raise AspMissing(f"{root}: ASP cannot be installed into a folder with spaces or symbols in its path")
    root.mkdir(parents=True, exist_ok=True)
    if progress:
        progress(0.0, t("Scarico Ames Stereo Pipeline", "Downloading Ames Stereo Pipeline"))
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        archive = Path(tmp) / url.rsplit("/", 1)[-1]
        _download(url, archive, sha, progress)
        if progress:
            progress(0.82, t("Estraggo Ames Stereo Pipeline (qualche minuto)", "Unpacking Ames Stereo Pipeline (a few minutes)"))
        unpack = Path(tmp) / "unpack"
        unpack.mkdir()
        _extract(archive, unpack)
        made = [d for d in unpack.iterdir() if d.is_dir()]
        if len(made) != 1 or _bin_of(made[0]) is None:
            raise AspMissing(f"the archive {archive.name} holds no ASP (bin/stereo)")
        target = root / made[0].name
        if target.exists():
            shutil.rmtree(target)
        made[0].rename(target)
    b = _bin_of(target)
    _VERSIONS.pop(str(b), None)
    ver = version(b)
    if not ver:
        raise AspMissing(f"Ames Stereo Pipeline was unpacked into {target} but 'stereo --version' does not answer")
    if progress:
        progress(1.0, t(f"Ames Stereo Pipeline {ver} pronto", f"Ames Stereo Pipeline {ver} ready"))
    return b


def ensure(progress=None) -> Path:
    """The ``bin`` folder of ASP, installed when missing."""
    b = find()
    if b is not None:
        problem = problem_of(b)
        if problem is None:
            return b
        if not can_install():
            raise AspMissing(problem)
    return install(progress)


def remove(root: Path | None = None) -> int:
    """Remove the copies of ASP the plugin installed; how many."""
    if root is None:
        root, _ = install_root()
    n = 0
    for d in Path(root).glob("StereoPipeline-*"):
        shutil.rmtree(d, ignore_errors=True)
        n += 1
    return n


# ---------------------------------------------------------------- paths ASP can use
def links_dir() -> Path:
    root, _ = install_root()
    return root.parent / "links"


def nospace(path: Path) -> Path:
    """``path``, or a link to it with a plain name (in the plugin's folder of links) when its path has spaces or
    symbols (:func:`unsafe`)."""
    path = Path(path)
    if not unsafe(path):
        return path
    real = path.resolve()
    folder = links_dir()
    folder.mkdir(parents=True, exist_ok=True)
    link = folder / hashlib.sha1(str(real).encode()).hexdigest()[:12]
    if link.is_symlink() and Path(os.readlink(link)) != real:
        link.unlink()
    if not link.exists() and not link.is_symlink():
        link.symlink_to(real, target_is_directory=real.is_dir())
    return link


# ---------------------------------------------------------------- running a tool
POLL_S = 0.5  # seconds between two looks at the user's cancel while a tool says nothing


def _pump(stream) -> queue.Queue:
    """The output of a tool, read by a thread into a queue (b"" at its end), so that reading never blocks a cancel."""
    out: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            while True:
                chunk = stream.read1(65536) if hasattr(stream, "read1") else stream.read(65536)
                out.put(chunk)
                if not chunk:
                    return
        except (OSError, ValueError):  # closed by a stop
            out.put(b"")

    threading.Thread(target=work, daemon=True, name="corona-asp-output").start()
    return out


class Runner:
    """Runs the tools of one ASP for one run: every call is logged into ``log_dir`` (``NN-tool.log``, the command
    first), its progress bars turned into ``progress(fraction, message)`` (which raises when the user cancels: the
    tool and its children are stopped), its failure into :class:`ToolError` with the last lines."""

    spawn = staticmethod(subprocess.Popen)  # the subprocess boundary (tests replace it)

    def __init__(self, bin_dir: Path, log_dir: Path, progress=None, threads: int | None = None):
        self.bin_dir = Path(bin_dir)
        self.log_dir = Path(log_dir)
        self.progress = progress
        self.threads = threads
        self.calls: list[dict] = []
        self.count = len(list(self.log_dir.glob("*.log"))) if self.log_dir.is_dir() else 0

    def command(self, tool: str, args) -> list[str]:
        exe = self.bin_dir / tool
        return [str(exe)] + [str(a) for a in args]

    def run(self, tool: str, args, label: str = "", start: float = 0.0, end: float = 1.0,
            expect: tuple = ()) -> list[str]:
        """Run ``tool`` with ``args``; ``expect``: files it must write. Returns its lines."""
        cmd = self.command(tool, args)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.count += 1
        log = self.log_dir / f"{self.count:02d}-{tool}.log"
        label = label or tool
        lines: list[str] = []
        t0 = time.monotonic()
        state = {"pct": -1.0, "logged": -10.0, "t": 0.0, "poll": 0.0, "said": (0.0, label)}

        def report(fraction: float, msg: str) -> None:
            state["said"] = (fraction, msg)
            if self.progress is not None:
                self.progress(start + (end - start) * min(max(fraction, 0.0), 1.0), msg)

        report(0.0, label)
        with open(log, "w", encoding="utf-8", errors="replace") as fh:
            fh.write("$ " + " ".join(cmd) + "\n")
            proc = self.spawn(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=clean_env(self.bin_dir),
                              close_fds=False, start_new_session=True)
            output = _pump(proc.stdout)
            try:
                buf = b""
                while True:
                    try:
                        chunk = output.get(timeout=POLL_S)
                    except queue.Empty:  # a quiet tool: say the same again, so that a cancel is seen
                        report(*state["said"])
                        continue
                    if not chunk:
                        break
                    now = time.monotonic()
                    if now - state["poll"] > POLL_S:  # lines without a progress bar
                        report(*state["said"])
                        state["poll"] = now
                    buf += chunk
                    parts = re.split(rb"[\r\n]", buf)
                    buf = parts.pop()
                    for raw in parts:
                        self._line(raw.decode("utf-8", "replace").rstrip(), lines, fh, state, report, label)
                if buf:
                    self._line(buf.decode("utf-8", "replace").rstrip(), lines, fh, state, report, label)
                while True:  # its output closed, it may still be at work
                    try:
                        code = proc.wait(timeout=POLL_S)
                        break
                    except subprocess.TimeoutExpired:
                        report(*state["said"])
            except BaseException:
                self._stop(proc)
                fh.write("[stopped]\n")
                raise
            finally:
                try:
                    proc.stdout.close()
                except Exception:  # noqa: BLE001
                    pass
            seconds = time.monotonic() - t0
            fh.write(f"[exit {code} after {seconds:.1f} s]\n")
        self.calls.append({"tool": tool, "seconds": round(seconds, 1), "code": code, "log": log.name})
        missing = [str(p) for p in expect if not Path(p).exists()]
        if code != 0 or missing:
            tail = [ln for ln in lines if ln.strip()][-6:]
            why = f"exit code {code}" if code != 0 else f"no {', '.join(Path(m).name for m in missing)}"
            raise ToolError(f"{tool}: {why}: " + " | ".join(tail)[-600:], log)
        report(1.0, label)
        return lines

    @staticmethod
    def _line(line: str, lines: list, fh, state: dict, report, label: str) -> None:
        if not line:
            return
        m = _PERCENT.search(line)
        if m and "[" in line:  # a progress bar: logged every 10 %, reported at most 5 times a second
            pct = float(m.group(1))
            if pct >= state["logged"] + 10 or pct >= 100:
                fh.write(line + "\n")
                state["logged"] = pct
            now = time.monotonic()
            if now - state["t"] > 0.2 or pct >= 100:
                state["t"] = now
                head = line.split("[", 1)[0].strip()
                report(pct / 100.0 * 0.95, f"{label}: {head} {pct:.0f}%" if head else f"{label} {pct:.0f}%")
            return
        lines.append(line)
        fh.write(line + "\n")

    @staticmethod
    def _stop(proc) -> None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (OSError, AttributeError):
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (OSError, AttributeError):
                proc.kill()
            proc.wait()
