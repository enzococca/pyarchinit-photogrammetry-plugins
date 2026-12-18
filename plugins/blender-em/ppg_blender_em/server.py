"""rust-blender-mcp, the MCP server that drives Blender: one version, downloaded, checked and started.

The plugin uses one release of https://github.com/EL4CTEO/rust-blender-mcp (Apache-2.0), whose archives
have the SHA-256 written here: a later one comes with a release of the plugin. An archive holds a folder
with the server and, beside it, the bridge - the native module Blender loads. ``rust-blender-mcp install``
packs that bridge as an extension and has Blender install and enable it; it would download a bridge only
if there were none beside the server, so here both must be there.
"""
from __future__ import annotations

import hashlib
import http.client
import logging
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PureWindowsPath

from . import blender as _blender
from .texts import t

log = logging.getLogger(__name__)
VERSION = "0.5.7"
RELEASE = f"https://github.com/EL4CTEO/rust-blender-mcp/releases/download/v{VERSION}"
SHA256 = {  # of the release's SHA256SUMS
    "rust-blender-mcp-aarch64-apple-darwin.tar.gz": "796caf2c030938becf35f669ea8852a69828e97547cd6618b22ab800e74f4fd6",
    "rust-blender-mcp-x86_64-apple-darwin.tar.gz": "405ad92794c052ff86ab76d7c142e4b32bee1e3e7034134d64018ef0bd29e1c5",
    "rust-blender-mcp-aarch64-unknown-linux-gnu.tar.gz": "18279073f1a3f06b281e55a421063d5d80e9e0356ebf47fadcdd6cca08ee9fc7",
    "rust-blender-mcp-x86_64-unknown-linux-gnu.tar.gz": "ebb4554c7456b129c81c8772a5b4de3385120cf18be14c3be8211c6eea8e5cc9",
    "rust-blender-mcp-x86_64-pc-windows-msvc.zip": "d854de33200818319916c5eb261a1e31003dbab645e9c876fdfdad4e71d625ab",
}
SIZE = {"aarch64-apple-darwin": 6.2, "x86_64-apple-darwin": 6.5, "aarch64-unknown-linux-gnu": 6.3, "x86_64-unknown-linux-gnu": 6.8,
        "x86_64-pc-windows-msvc": 6.8}  # MB of each archive, for the question before the download
HOME = "github.com/EL4CTEO/rust-blender-mcp"
_SYSTEMS = {  # sys.platform: the end of the archive's name, the server and its bridge in it
    "darwin": ("apple-darwin.tar.gz", "rust-blender-mcp", "libbmcp_bridge.dylib"),
    "linux": ("unknown-linux-gnu.tar.gz", "rust-blender-mcp", "libbmcp_bridge.so"),
    "win32": ("pc-windows-msvc.zip", "rust-blender-mcp.exe", "bmcp_bridge.dll"),
}


def archive() -> str | None:
    """The file of the release for this computer, ``None`` when there is none (Windows on ARM)."""
    arch = {"arm64": "aarch64", "aarch64": "aarch64", "x86_64": "x86_64", "amd64": "x86_64"}.get(platform.machine().lower())
    system = _SYSTEMS.get(sys.platform)
    name = f"rust-blender-mcp-{arch}-{system[0]}" if system else None
    return name if name in SHA256 else None


def supported() -> bool:
    """The server has a build for this computer."""
    return archive() is not None


def megabytes() -> float:
    """How large the archive for this computer is."""
    return next((v for k, v in SIZE.items() if k in (archive() or "")), 0.0)


def _folder(data_dir: str | Path) -> Path:
    return Path(data_dir).resolve() / "bin" / f"rust-blender-mcp-{VERSION}"


def _server_in(folder: Path) -> Path | None:
    """The server in ``folder``, when its bridge is there too."""
    _end, exe, bridge = _SYSTEMS[sys.platform]
    return folder / exe if (folder / exe).is_file() and (folder / bridge).is_file() else None


def binary(data_dir: str | Path) -> Path | None:
    """The server installed under ``data_dir``, ``None`` when it is not (or not whole)."""
    return _server_in(_folder(data_dir)) if supported() else None


def command(binary: str | Path, pid: int) -> list[str]:
    """The command line of the server for the Blender of process ``pid``, and no other."""
    return [str(binary), "--exec", "guarded", "--pid", str(pid)]


def environment() -> dict:
    """The environment of the server, which starts Blender in it: the one Blender gets from the plugin (no key, token,
    secret or password of the program in it),
    without the settings of rust-blender-mcp the user may have for other programs (``BMCP_CONNECT``
    would send the calls to another Blender)."""
    return {k: v for k, v in _blender.environment().items() if not k.startswith("BMCP_")}


def install(data_dir: str | Path, blender: str, progress=None) -> Path:
    """The server under ``data_dir`` and its extension in ``blender`` (the executable); returns the server.

    It is downloaded only when it is not there yet. It is unpacked in a working folder, which takes its place
    in ``data_dir/bin``; only then is its extension installed in Blender, from there. A failure raises
    ``RuntimeError`` and leaves nothing in ``data_dir``, and no extension in Blender unless it is Blender that
    failed half way. Blender must not be running with the extension loaded: the server refuses then."""
    progress = progress or (lambda *a: None)
    name = archive()
    if name is None:
        raise RuntimeError(t("rust-blender-mcp non esiste per questo computer ({0} {1})",
                             "rust-blender-mcp has no build for this computer ({0} {1})")
                           .format(platform.system(), platform.machine()))
    exe = binary(data_dir)
    if exe is None:
        target = _folder(data_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".install-", dir=target.parent))
        try:
            _download(name, work / name, lambda f, m: progress(0.7 * f, m))
            progress(0.7, t("Scompatto rust-blender-mcp", "Unpacking rust-blender-mcp"))
            unpack(work / name, work / "unpacked")
            folder = work / "unpacked" / name.removesuffix(".zip").removesuffix(".tar.gz")
            exe = _server_in(folder)
            if exe is None:
                raise RuntimeError(t("L'archivio {0} non contiene il server e il suo modulo per Blender",
                                     "The archive {0} does not hold the server and its module for Blender").format(name))
            if target.exists():  # what is left of an installation that is not whole
                shutil.rmtree(target)
            folder.rename(target)
            try:  # last: a server that did not take its place has no extension in Blender
                _into_blender(target / exe.name, blender, progress)
            except BaseException:
                shutil.rmtree(target, ignore_errors=True)
                raise
            exe = target / exe.name
        except (OSError, http.client.HTTPException, tarfile.TarError, zipfile.BadZipFile, EOFError) as exc:
            raise RuntimeError(t("rust-blender-mcp non è stato installato: {0}", "rust-blender-mcp was not installed: {0}")
                               .format(exc)) from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)
    else:
        _into_blender(exe, blender, progress)
    progress(1.0, f"rust-blender-mcp {VERSION}")
    return exe


def doctor(binary: str | Path, blender: str) -> str:
    """What ``rust-blender-mcp doctor`` finds: Blender, the extension in it, the Blenders that are open. It starts Blender
    in the background: not to be called in the thread of the interface."""
    try:
        done = subprocess.run([str(binary), "--blender", str(blender), "doctor"], env=environment(), timeout=180, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, close_fds=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(t("Il controllo non è riuscito: {0}", "The check failed: {0}").format(exc)) from exc
    return done.stdout.decode("utf-8", "replace").strip()


def _download(name: str, path: Path, progress) -> None:
    """The archive ``name`` of the release in ``path``; raises ``RuntimeError`` when its SHA-256 is not the one written here."""
    digest, done = hashlib.sha256(), 0
    request = urllib.request.Request(f"{RELEASE}/{name}", headers={"User-Agent": "pyarchinit-photogrammetry plugin blender-em"})
    with urllib.request.urlopen(request, timeout=60, context=_ssl_context()) as response, open(path, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        while chunk := response.read(1 << 16):
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            progress(min(1.0, done / total) if total else 0.0, f"rust-blender-mcp: {done / 1e6:.1f} MB")
    if digest.hexdigest() != SHA256[name]:
        raise RuntimeError(t("{0} scaricato non ha lo SHA-256 previsto: non viene installato",
                             "{0} as downloaded does not have the expected SHA-256: it is not installed").format(name))


def _ssl_context():
    """The certificates of certifi when the program carries it (a packaged application may not find the
    system's), else those of the system."""
    import ssl

    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def unpack(path: Path, folder: Path) -> None:
    """A zip or a tar.gz unpacked into ``folder``; ``RuntimeError``, with nothing written, when a member would
    leave it or is not a plain file or folder."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            members = [(i.filename, i.is_dir(), stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG, stat.S_IFDIR), i)
                       for i in z.infolist()]
            _write_members(members, z.open, folder)
    else:
        with tarfile.open(path, "r:gz") as tar:
            members = [(i.name, i.isdir(), i.isreg() or i.isdir(), i) for i in tar.getmembers()]
            _write_members(members, tar.extractfile, folder)


def _write_members(members: list[tuple], read, folder: Path) -> None:
    for name, _is_dir, plain, _info in members:
        inside = PureWindowsPath(name)  # reads both kinds of separator, and the drives
        if not plain or inside.anchor or ".." in inside.parts:
            raise RuntimeError(t("L'archivio contiene un elemento non ammesso: {0}",
                                 "The archive holds a member that is not allowed: {0}").format(name))
    for name, is_dir, _plain, info in members:
        out = folder / name
        if is_dir:
            out.mkdir(parents=True, exist_ok=True)
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        with read(info) as source, open(out, "wb") as f:
            shutil.copyfileobj(source, f)
        out.chmod(0o755)


def _into_blender(exe: Path, blender: str, progress) -> None:
    """``rust-blender-mcp install`` for ``blender``: its extension, installed and enabled."""
    progress(0.8, t("Installo l'estensione in Blender", "Installing the extension in Blender"))
    with tempfile.TemporaryFile() as out:  # not a pipe: a Blender left running would hold it past the timeout
        try:
            done = subprocess.run([str(exe), "--blender", str(blender), "install"], env=environment(), timeout=300,
                                  stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                  close_fds=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            failure = str(exc)
        else:
            if done.returncode == 0:
                return
            out.seek(0)
            failure = out.read().decode("utf-8", "replace").strip()
            if failure.endswith(":"):  # the server says what Blender wrote, and it wrote nothing: what is there is asked
                found = _extension_found(exe, blender)
                if found == "installed":
                    log.warning("rust-blender-mcp install: %s - the extension is installed all the same", failure)
                    return
                failure += " " + t("Blender si è chiuso senza dire perché.", "Blender ended without saying why.")
                if found:
                    failure += " " + t("Il controllo trova l'estensione: {0}", "The check finds the extension: {0}").format(found)
    raise RuntimeError(t("L'estensione non è stata installata in Blender: {0}",
                         "The extension was not installed in Blender: {0}").format(failure))


def _extension_found(exe: Path, blender: str) -> str | None:
    """What ``doctor`` says of the extension in ``blender`` (``installed``, ``not installed; ...``); None when it cannot tell.
    Blender may install and enable it and then end badly, without a word: the server then reports a failure with no reason."""
    try:
        said = doctor(exe, blender)
    except RuntimeError:
        return None
    return next((line.split("extension:", 1)[1].strip() for line in said.splitlines() if line.lstrip().startswith("[") and "] extension:" in line), None)


__all__ = ["VERSION", "HOME", "supported", "megabytes", "binary", "install", "doctor", "command", "environment"]
