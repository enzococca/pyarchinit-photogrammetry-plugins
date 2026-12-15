"""Where LoopStructural runs: a Python that has it, never the program's process.

* the program's own Python, when LoopStructural is installed beside it with what the engine needs:
  looked up with :func:`importlib.util.find_spec`, never imported here - it pulls in pandas and a good
  part of the scientific stack, which stay out of the window's process;
* otherwise an environment the plugin installs on request with ``uv`` (Python 3.12, about 300 MB)
  in ``<plugin data>/loop-env`` (``PPG_GEOARCH_LOOP_ENV`` to put it elsewhere): the packaged
  application, which is not a Python and has no pip, works this way.

The environment comes in two commands. The libraries first, with their dependencies; then
LoopStructural and its two companions with ``--no-deps``: their declared dependencies would bring
VTK (650 MB more), and the only thing they use it for is drawing. The worker puts a stub in the
place of pyvista. All of it has wheels for macOS (Apple Silicon and Intel), Linux (x86-64 and
aarch64) and Windows (x64 and ARM64).

The native solver of loop-interpolation (``loop-interpolation-core``, the extra
``loop-interpolation[native]``) is never installed on its own: :func:`install_native`, on the user's
request, adds it to the environment of the plugin, wheels only (there is none for Windows ARM64; nor
is it added to the program's own Python, which is not the plugin's to change: :func:`native_problem`).
The engine falls back to the Python solver when it is not there or a native solve fails
(:class:`implicit_engine.Solver`).

The engine of this plugin is made for LoopStructural 1.12 (:data:`NEEDED`): an environment of an older
plugin (LoopStructural 1.10) is not usable, and the pane and :func:`status_text` say to install it
again (:func:`outdated`).

Before the first run of a session :func:`check` runs a probe in a process of its own: with the stub
in place it imports ``GeologicalModel``, pandas and scikit-image and reports the versions; a failure
stops there with what to do (:func:`problem_text`).
"""
from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from .texts import t

# the wheels, with their dependencies
PACKAGES = ("numpy", "scipy", "pandas", "scikit-image", "scikit-learn", "pydantic", "pyyaml")
# with --no-deps: the versions the engine was tried on (the API of LoopStructural is moving); the three
# move together, each LoopStructural asks for its own loop-common and loop-interpolation
PINNED = ("LoopStructural>=1.12,<1.13", "loop-common>=0.2,<0.3", "loop-interpolation>=0.3,<0.4")
# the native core of the solver of loop-interpolation (loop-interpolation[native]): wheels only, with --no-deps
NATIVE = ("loop-interpolation-core>=0.1,<0.2",)
NEEDED = (1, 12)  # the minor version of LoopStructural of PINNED
PYTHON = "3.12"
MARKER = "ppg-geoarch-loop.json"
BENCHMARK = "ppg-geoarch-solvers.json"  # the last benchmark of the solvers, in the plugin's folder
ENV_VAR = "PPG_GEOARCH_LOOP_ENV"
_DATA: Path | None = None  # the plugin's folder (configure())
# what a Python with LoopStructural answers (one line of JSON): the versions
CHECK = r"""
import importlib.metadata as md, json, logging, platform, sys, types
sys.modules["pyvista"] = types.ModuleType("pyvista")
logging.disable(logging.INFO)
out = {"python": platform.python_version()}
try:
    from LoopStructural import GeologicalModel
    import pandas, scipy.ndimage, skimage.measure
    out["loopstructural"] = md.version("LoopStructural")
    for name in ("numpy", "pandas", "scipy", "scikit-image"):
        out[name] = md.version(name)
    import importlib.util
    out["native"] = md.version("loop-interpolation-core") if importlib.util.find_spec("loop_interpolation_core") \
        else None
except Exception as exc:
    out["error"] = type(exc).__name__ + ": " + str(exc)
print(json.dumps(out))
"""
_CHECKED: dict[str, dict] = {}  # Python -> what check() found (a failure is looked at again next time)


class LoopMissing(RuntimeError):
    """No Python with LoopStructural for the worker: the message says why and what to do."""


def configure(context) -> None:
    """Remember the plugin's folder (``context.data_dir``), where the environment goes."""
    global _DATA
    _DATA = Path(context.data_dir)


def unsupported(system: str | None = None, machine: str | None = None) -> str | None:
    """Why LoopStructural cannot run on this computer, or None. ``system`` (``sys.platform``) and
    ``machine`` (``platform.machine()``) for the tests."""
    system = system or sys.platform
    machine = (machine or platform.machine() or "").lower()
    ok = {"darwin": ("arm64", "x86_64"), "win32": ("amd64", "x86_64", "arm64", "aarch64"),
          "linux": ("x86_64", "amd64", "aarch64", "arm64")}
    family = "linux" if system.startswith("linux") else system
    if machine not in ok.get(family, ()):
        return t("LoopStructural non ha una versione per questo computer ({0} {1}).",
                 "LoopStructural has no build for this computer ({0} {1}).").format(system, machine)
    return None


def local_available() -> bool:
    """LoopStructural 1.12 and what the engine needs installed for this Python (looked up, not imported).
    Never in the packaged application: its executable is not a Python."""
    if getattr(sys, "frozen", False):
        return False
    try:
        found = all(importlib.util.find_spec(name) is not None for name in ("LoopStructural", "pandas", "skimage"))
    except (ImportError, ValueError):
        return False
    return found and recent(local_version())  # another LoopStructural there: the environment of the plugin


def local_version() -> str:
    try:
        from importlib.metadata import version

        return version("LoopStructural")
    except Exception:  # noqa: BLE001
        return ""


def env_dir() -> Path:
    if os.environ.get(ENV_VAR):
        return Path(os.environ[ENV_VAR]).expanduser().absolute()
    if _DATA is None:
        raise LoopMissing("the plugin has no folder for the environment of LoopStructural (configure() first)")
    return _DATA / "loop-env"


def env_python(env: Path | None = None) -> Path:
    env = Path(env) if env is not None else env_dir()
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def installed_info(env: Path | None = None) -> dict:
    """What the environment was installed with (empty when it is not)."""
    try:
        env = Path(env) if env is not None else env_dir()
        if not env_python(env).exists():
            return {}
        return json.loads((env / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError, LoopMissing):
        return {}


def is_installed(env: Path | None = None) -> bool:
    return bool(installed_info(env))


def where() -> tuple[str | None, str]:
    """``("local", version)`` (this Python), ``("environment", version)`` or ``(None, "")``."""
    if unsupported():
        return None, ""
    if local_available():
        return "local", local_version()
    info = installed_info()
    if info:
        return "environment", str(info.get("loopstructural", ""))
    return None, ""


def status_text() -> str:
    """Where LoopStructural runs, in a line for the pane and the command line (with what the last
    check of this session found wrong, if anything)."""
    problem = unsupported()
    if problem:
        return problem
    kind, version = where()
    if kind is not None and not recent(version):
        return _old_text(version)
    if kind is not None:
        try:
            known = _CHECKED.get(str(_python()))
        except LoopMissing:
            known = None
        if known is not None and not usable(known):
            return problem_text(known)
    native = native_version()
    solver = (t(", solutore nativo {0}", ", native solver {0}").format(native) if native
              else t(", solutore Python", ", Python solver"))
    if kind == "local":
        return t("LoopStructural {0} di questo Python, in un processo separato{1}.",
                 "LoopStructural {0} of this Python, in a process of its own{1}.").format(version, solver)
    if kind == "environment":
        return t("LoopStructural {0} nell'ambiente del plugin ({1}){2}.",
                 "LoopStructural {0} in the environment of the plugin ({1}){2}.").format(version, env_dir(), solver)
    return t("LoopStructural non è installato: Installa LoopStructural lo scarica in un ambiente del plugin "
             "(circa 300 MB).",
             "LoopStructural is not installed: Install LoopStructural downloads it into an environment of the "
             "plugin (about 300 MB).")


def _python() -> Path:
    """The Python that has LoopStructural (:class:`LoopMissing` when there is none), not checked."""
    problem = unsupported()
    if problem:
        raise LoopMissing(problem)
    if local_available():
        return Path(sys.executable)
    if is_installed():
        return env_python()
    raise LoopMissing(t("LoopStructural non è installato: installalo dal pannello Geoarcheologia o con "
                        "«ppg plugin geoarchaeology implicit-install».",
                        "LoopStructural is not installed: install it from the Geoarchaeology pane or with "
                        "'ppg plugin geoarchaeology implicit-install'."))


def worker_python() -> Path:
    """The Python the worker runs with, checked (:func:`check`) once a session: :class:`LoopMissing`
    when there is none or LoopStructural does not work there, with what to do."""
    python = _python()
    info = check(python=python)
    if not usable(info):
        raise LoopMissing(problem_text(info))
    return python


def native_version() -> str | None:
    """The version of the native solver where LoopStructural runs (None without it): what the check of this
    session found, else the marker of the environment, else (this Python) a look at its metadata."""
    try:
        known = _CHECKED.get(str(_python()))
    except LoopMissing:
        return None
    if known is not None and usable(known) and "native" in known:
        return known.get("native") or None
    kind, _version = where()
    if kind == "environment":
        return installed_info().get("native") or None
    if kind == "local" and importlib.util.find_spec("loop_interpolation_core") is not None:
        import importlib.metadata as md

        try:
            return md.version("loop-interpolation-core")
        except md.PackageNotFoundError:
            return None
    return None


def probe(python: Path) -> dict:
    """Run :data:`CHECK` with ``python`` in a process of its own (isolated: neither the program's
    variables nor its folder) and return what it answered; ``error`` when it did not answer."""
    try:
        out = subprocess.run([str(python), "-I", "-c", CHECK], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", env=clean_environment(), close_fds=False, timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    for line in reversed((out.stdout or "").strip().splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    said = ((out.stderr or "") + "\n" + (out.stdout or "")).strip()
    return {"error": t("il controllo di LoopStructural si è chiuso (codice {0})",
                       "the check of LoopStructural closed (code {0})").format(out.returncode),
            "warning": said[-4000:]}


def recent(version) -> bool:
    """``version`` is a LoopStructural the engine is made for (:data:`NEEDED`)."""
    try:
        return tuple(int(p) for p in str(version or "").split(".")[:2]) == NEEDED
    except ValueError:
        return False


def outdated() -> bool:
    """LoopStructural is there but of another version (an environment of an older plugin)."""
    kind, version = where()
    return kind is not None and not recent(version)


def usable(info: dict) -> bool:
    """LoopStructural 1.12 and what the engine needs import."""
    return bool(info.get("loopstructural")) and not info.get("error") and recent(info.get("loopstructural"))


def check(progress=None, python: Path | None = None, again: bool = False) -> dict:
    """Whether LoopStructural works with ``python`` (the worker's by default): :data:`CHECK` run once
    a session when it works; a failure is looked at again at the next call (the user may have
    installed what was missing meanwhile)."""
    python = Path(python) if python is not None else _python()
    key = str(python)
    known = _CHECKED.get(key)
    if known is not None and usable(known) and not again:
        return known
    if progress is not None:
        progress(0.1, t("Prova di LoopStructural", "Trying LoopStructural"))
    info = probe(python)
    _CHECKED[key] = info
    if progress is not None:
        progress(1.0, t("LoopStructural funziona", "LoopStructural works") if usable(info) else problem_text(info))
    return info


def known_usable() -> bool:
    """LoopStructural was found working in this session (no check needed before a run)."""
    try:
        known = _CHECKED.get(str(_python()))
    except LoopMissing:
        return False
    return known is not None and usable(known)


def problem_text(info: dict) -> str:
    """Why LoopStructural does not work, from what :func:`check` found, and what to do."""
    if info.get("loopstructural") and not info.get("error") and not recent(info["loopstructural"]):
        return _old_text(info["loopstructural"])
    said = (info.get("error") or "?").strip().splitlines() or ["?"]
    return t("LoopStructural non si importa ({0}). Installa di nuovo LoopStructural.",
             "LoopStructural does not import ({0}). Install LoopStructural again.").format(said[-1][:300])


def _old_text(version: str) -> str:
    return t("LoopStructural {0} è di una versione precedente del plugin, che ora vuole LoopStructural {1}: installalo di "
             "nuovo (Installa LoopStructural).",
             "LoopStructural {0} is from an older version of the plugin, which now needs LoopStructural {1}: install "
             "it again (Install LoopStructural).").format(version, ".".join(map(str, NEEDED)))


def clean_environment(for_uv: bool = False) -> dict:
    """The variables of this process without those of its Python (the worker must not take the
    program's paths for its own; ``for_uv``: nor the conda environment, where uv would install)."""
    drop = ("PYTHON", "VIRTUAL_ENV", "__PYVENV") + (("CONDA",) if for_uv else ())
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def find_uv(progress=None) -> Path:
    """``uv``: the program's (on the PATH, in its data folder, or downloaded from its official
    release, as for the SAM environment)."""
    found = shutil.which("uv")
    if found:
        return Path(found)
    from pyarchinit_photogrammetry.ai.sam_env import find_uv as program_uv

    return Path(program_uv(progress))


class CommandFailed(RuntimeError):
    """A command of the installation failed: ``lines`` holds what it printed, ``fraction`` where the
    bar was."""

    def __init__(self, message: str, lines: list[str], fraction: float = 0.0):
        super().__init__(message)
        self.lines, self.fraction = lines, fraction


def cache_refused(lines) -> bool:
    """uv could not write in its cache (a cache with files of another user, made by a program run as root)."""
    text = "\n".join(lines).lower()
    return "permission denied" in text and "cache" in text


def _run(cmd: list[str], env: dict, progress, start: float, end: float) -> list[str]:
    """``cmd`` (absolute path, the file descriptors inherited, no working directory: posix_spawn,
    as every process the program starts), its lines moving the bar from ``start`` to ``end``;
    cancelling stops it."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", env=env, close_fds=False)
    lines: list[str] = []
    fraction = start
    try:
        for k, raw in enumerate(proc.stdout, 1):
            line = raw.rstrip()
            lines.append(line)
            fraction = min(end, start + (end - start) * (1 - 1 / (1 + k / 20)))
            progress(fraction, line[-120:] or "...")
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    finally:
        proc.stdout.close()
    if proc.wait() != 0:
        raise CommandFailed(t("Installazione non riuscita:", "Installation failed:") + "\n" + "\n".join(lines[-25:]),
                            lines, fraction)
    return lines


def _uv(cmd: list[str], env: dict, progress, start: float, end: float, own_cache: Path) -> None:
    """A uv command; when uv cannot write in its usual cache, once more with a cache of the plugin
    (``UV_CACHE_DIR`` = ``own_cache``, kept in ``env`` for the commands after), said in the log."""
    try:
        _run(cmd, env, progress, start, end)
    except CommandFailed as exc:
        if "UV_CACHE_DIR" in env or not cache_refused(exc.lines):
            raise
        progress(exc.fraction, t("uv non può scrivere nella sua cache (permesso negato): riprovo con una cache del "
                                 "plugin in {0}", "uv cannot write in its cache (permission denied): trying again "
                                 "with a cache of the plugin in {0}").format(own_cache))
        env["UV_CACHE_DIR"] = str(own_cache)
        _run(cmd, env, progress, exc.fraction, end)


def native_command(uv: Path, python: Path, system: str | None = None, machine: str | None = None) -> list[str] | None:
    """The command that adds the native solver, wheels only; None where there is no wheel (Windows ARM64)."""
    system = system or sys.platform
    machine = (machine or platform.machine()).lower()
    if system.startswith("win") and machine in ("arm64", "aarch64"):
        return None
    return [str(uv), "pip", "install", "--upgrade", "--no-deps", "--only-binary", ":all:", "--python", str(python),
            *NATIVE]


def _write_marker(env: Path, info: dict) -> None:
    (env / MARKER).write_text(json.dumps({k: info.get(k) for k in ("loopstructural", "numpy", "pandas", "python",
                                                                    "native")}), encoding="utf-8")


def commands(uv: Path, python: Path) -> list[list[str]]:
    """The two commands that fill the environment: the libraries, then LoopStructural without VTK."""
    return [[str(uv), "pip", "install", "--upgrade", "--python", str(python), *PACKAGES],
            [str(uv), "pip", "install", "--upgrade", "--no-deps", "--python", str(python), *PINNED]]


def install(progress=None, env: Path | None = None, uv: Path | None = None) -> Path:
    """Create the environment of the plugin: Python 3.12 and LoopStructural from PyPI, with ``uv``
    (``uv``: another one, for the tests). A few minutes, about 300 MB; returns the folder."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    progress = as_progress(progress)
    problem = unsupported()
    if problem:
        raise LoopMissing(problem)
    env = Path(env) if env is not None else env_dir()
    uv = Path(uv) if uv is not None else find_uv(progress)
    env.parent.mkdir(parents=True, exist_ok=True)
    clean = clean_environment(for_uv=True)
    if env.exists():  # a failure leaves no environment that looks ready
        (env / MARKER).unlink(missing_ok=True)
    own_cache = (_DATA or env.parent) / "uv-cache"
    progress(0.05, t("Creazione dell'ambiente Python per LoopStructural",
                     "Creating the Python environment for LoopStructural"))
    _uv([str(uv), "venv", "--python", PYTHON, "--allow-existing", str(env)], clean, progress, 0.05, 0.2, own_cache)
    progress(0.2, t("Installazione di LoopStructural (alcuni minuti)", "Installing LoopStructural (a few minutes)"))
    libraries, loop = commands(uv, env_python(env))
    _uv(libraries, clean, progress, 0.2, 0.8, own_cache)
    _uv(loop, clean, progress, 0.8, 0.9, own_cache)
    if clean.get("UV_CACHE_DIR") == str(own_cache):  # the environment does not need the cache any more
        shutil.rmtree(own_cache, ignore_errors=True)
    progress(0.92, t("Prova di LoopStructural", "Trying LoopStructural"))
    info = probe(env_python(env))
    _CHECKED[str(env_python(env))] = info
    if not usable(info):
        raise LoopMissing(problem_text(info))
    _write_marker(env, info)
    progress(1.0, t("LoopStructural pronto ({0})", "LoopStructural ready ({0})").format(info.get("loopstructural", "")))
    return env


def native_problem() -> str | None:
    """Why the native solver cannot be added here (None when it can): no LoopStructural of the plugin, an
    environment of an older plugin, LoopStructural in the program's own Python (or the packaged application),
    which the plugin does not change, no wheel for this computer."""
    kind, version = where()
    if kind is None:
        return t("Prima installa LoopStructural.", "Install LoopStructural first.")
    if not recent(version):
        return _old_text(version)
    if kind == "local":
        return t("LoopStructural è nel Python del programma: il plugin non lo modifica, resta il solutore Python.",
                 "LoopStructural is in the program's own Python: the plugin does not change it, the Python solver "
                 "stays.")
    if native_command(Path("uv"), Path("python")) is None:
        return t("Il solutore nativo non c'è per Windows ARM64: resta il solutore Python.",
                 "There is no native solver for Windows ARM64: the Python solver stays.")
    return None


def install_native(progress=None, env: Path | None = None, uv: Path | None = None) -> str:
    """Add the native solver to the environment of the plugin, on request; its version. Raises when it cannot
    (:func:`native_problem`) or the installation fails: the environment stays as it was."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    progress = as_progress(progress)
    problem = native_problem() if env is None else None
    if problem:
        raise LoopMissing(problem)
    env = Path(env) if env is not None else env_dir()
    if not recent(installed_info(env).get("loopstructural")):
        raise LoopMissing(_old_text(installed_info(env).get("loopstructural") or "?"))
    python = env_python(env)
    command = native_command(Path(uv) if uv is not None else find_uv(progress), python)
    if command is None:
        raise LoopMissing(native_problem() or "?")
    clean = clean_environment(for_uv=True)
    own_cache = (_DATA or env.parent) / "uv-cache"
    progress(0.1, t("Installazione del solutore nativo", "Installing the native solver"))
    _uv(command, clean, progress, 0.1, 0.8, own_cache)
    if clean.get("UV_CACHE_DIR") == str(own_cache):
        shutil.rmtree(own_cache, ignore_errors=True)
    progress(0.85, t("Prova di LoopStructural", "Trying LoopStructural"))
    info = probe(python)
    _CHECKED[str(python)] = info
    if not usable(info):
        raise LoopMissing(problem_text(info))
    if not info.get("native"):
        raise RuntimeError(t("Il solutore nativo è installato ma non si trova.",
                             "The native solver is installed but cannot be found."))
    _write_marker(env, info)
    progress(1.0, t("Solutore nativo pronto ({0})", "Native solver ready ({0})").format(info["native"]))
    return str(info["native"])


def _benchmark_file() -> Path:
    return (_DATA if _DATA is not None else env_dir().parent) / BENCHMARK


def benchmark_info() -> dict:
    """The last benchmark of the solvers (:func:`save_benchmark`): ``{"when", "runs": {solver: {...}}}``."""
    try:
        return json.loads(_benchmark_file().read_text(encoding="utf-8"))
    except (OSError, ValueError, LoopMissing):
        return {}


def save_benchmark(runs: dict) -> dict:
    """Keep ``runs`` (solver -> what :func:`implicit_engine.benchmark` found) with the date, for the report."""
    import datetime

    info = {"when": datetime.datetime.now().isoformat(timespec="seconds"), "runs": runs}
    path = _benchmark_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info


def remove(env: Path | None = None) -> None:
    shutil.rmtree(Path(env) if env is not None else env_dir(), ignore_errors=True)
