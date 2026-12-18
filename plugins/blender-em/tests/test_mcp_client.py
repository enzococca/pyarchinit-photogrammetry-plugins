"""The MCP client against a fake server on stdio, and the pinned rust-blender-mcp installed from
archives made here: nothing is downloaded, the real server and Blender are never started."""
from __future__ import annotations

import hashlib
import io
import json
import os
import signal
import stat
import sys
import tarfile
import threading
import time
import zipfile
from pathlib import Path

import pytest
import studio

from ppg_blender_em import mcp_client, server
from ppg_blender_em.mcp_client import McpClient

FAKE = Path(__file__).resolve().with_name("fake_mcp_server.py")


@pytest.fixture
def connect():
    """``connect(*arguments of the fake, timeout=...)``: a client started, closed at the end."""
    clients = []

    def make(*args, timeout=20.0, start=True):
        client = McpClient([sys.executable, str(FAKE), *args], timeout=timeout)
        clients.append(client)
        if start:
            client.start()
        return client

    yield make
    for client in clients:
        client.close()


def _wait(condition, seconds=20.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# -- the client --------------------------------------------------------------------------------

def test_lists_the_tools(connect):
    tools = connect().tools()
    assert [t["name"] for t in tools][:3] == ["echo", "plain", "pair"] and len(tools) == 12  # both pages
    assert tools[0]["inputSchema"] == {"type": "object"}


def test_the_server_is_told_the_client_is_ready(connect):
    assert connect().call("seen", {})["seen"][0]["method"] == "notifications/initialized"


def test_a_call_returns_the_json_of_the_text(connect):
    out = connect().call("echo", {"name": "Muro è"})
    assert out["name"] == "Muro è" and out["pid"]


def test_texts_that_are_not_one_json_object(connect):
    client = connect()
    assert client.call("plain", {}) == {"text": "two objects\n42"}  # the image is left out
    assert client.call("pair", {}) == {"content": ["made", {"name": "Cube"}]}


@pytest.mark.parametrize("texts, data, answer", [
    (["2 objects, the rest left out"], {"n": 2}, {"text": "2 objects, the rest left out", "data": {"n": 2}}),
    (['{"name": "Cube"}'], {"n": 2}, {"name": "Cube", "data": {"n": 2}}),
    (['{"data": 1}'], {"n": 2}, {"text": {"data": 1}, "data": {"n": 2}}),  # nothing of the text is overwritten
    (["made", "[1]"], [3], {"content": ["made", [1]], "data": [3]}),
    ([], {"n": 2}, {"text": "", "data": {"n": 2}}),
], ids=["prose", "object", "object with data", "mixed", "no text"])
def test_the_structured_content_is_the_data_of_the_answer(connect, texts, data, answer):
    client = connect()
    assert client.call("both", {"texts": texts, "data": data}) == answer
    assert client.call("both", {"texts": ["it failed"], "data": data, "fails": True}) == {"error": "it failed", "data": data}


@pytest.mark.parametrize("value", [Path("/x"), float("nan"), float("inf")], ids=str)
def test_arguments_that_are_not_json_answer_error(connect, value):
    client = connect()
    assert set(client.call("echo", {"value": value})) == {"error"}
    assert not client._pending
    assert client.call("echo", {"k": 1})["k"] == 1


def test_a_tool_error_becomes_error(connect):
    client = connect()
    assert client.call("fail", {}) == {"error": "no object called Wall"}
    assert client.call("nothing", {}) == {"error": "tool not found: nothing"}  # an error of JSON-RPC
    assert client.alive()


def test_notifications_and_other_answers_are_skipped(connect):
    assert connect().call("chatty", {}) == {"ok": True}


def test_a_full_stderr_does_not_block(connect):
    assert connect().call("noisy", {}) == {"ok": True}


def test_calls_from_several_threads_get_their_own_answers(connect):
    client, out = connect(), {}
    threads = [threading.Thread(target=lambda k=k: out.update({k: client.call("echo", {"k": k})["k"]}))
               for k in range(20)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(20)
    assert out == {k: k for k in range(20)}


def test_a_dead_server_answers_error_and_alive_is_false(connect, tmp_path):
    client, out, busy = connect(timeout=60), [], tmp_path / "busy"
    pid = client.call("echo", {})["pid"]
    thread = threading.Thread(target=lambda: out.append(client.call("hang", {"busy": str(busy)})))
    thread.start()
    _wait(busy.exists)
    assert client.alive()
    os.kill(pid, signal.SIGTERM)
    thread.join(20)  # long before the timeout
    assert not thread.is_alive() and set(out[0]) == {"error"}
    assert not client.alive()
    assert set(client.call("echo", {})) == {"error"}
    with pytest.raises(RuntimeError):
        client.tools()


def test_a_server_that_dies_in_a_call_says_why_without_paths(connect):
    said = "x" * 3000 + "\npanicked at '/Users/someone/Scavo segreto/core.rs': no scene\n"
    error = connect().call("die", {"said": said})["error"]
    assert "panicked at 'core.rs': no scene" in error
    assert "someone" not in error and "segreto" not in error and len(error) < 500


@pytest.mark.parametrize("text, kept", [
    ("open /Users/me/My Site/a b.blend failed", "open a b.blend failed"),
    ("copy /one/two.so to /three/four.so", "copy two.so to four.so"),
    ("copy '/one/d'arte/two.so' to '/three/four.so'", "copy 'two.so' to 'four.so'"),
    (r"open C:\Users\me\My Site\a.blend", "open a.blend"),
    (r'open "C:\\Users\\me\\a.blend"', 'open "a.blend"'),
    (r"open \\nas\scavi\a.blend", "open a.blend"),
    ("at=/a/b.rs:12:5", "at=b.rs:12:5"),
    ("failed.../home/me/a.blend and ~/b/c", "failed...a.blend and c"),
    ("src/main.rs and/or 3 / 4", "src/main.rs and/or 3 / 4"),
])
def test_absolute_paths_become_file_names(text, kept):
    assert mcp_client._without_folders(text) == kept


def test_a_server_that_closes_its_input_is_not_alive(connect):
    client = connect(timeout=60)
    assert client.call("shut", {}) == {"ok": True}
    began = time.monotonic()
    assert set(client.call("echo", {})) == {"error"}
    assert time.monotonic() - began < 10 and not client.alive()


def test_a_call_is_given_up_when_its_caller_says_so(connect, tmp_path):
    class Enough(Exception):
        pass

    client, began = connect(), time.monotonic()

    def check():
        if time.monotonic() - began > 0.4:
            raise Enough

    with pytest.raises(Enough):
        client.call("hang", {"busy": str(tmp_path / "busy")}, check=check)
    assert time.monotonic() - began < 5 and not client._pending
    assert client.call("seen", {})["seen"][-1]["method"] == "notifications/cancelled"
    began = time.monotonic()
    assert "error" in client.call("hang", {"busy": str(tmp_path / "busy")}, timeout=0.3) and time.monotonic() - began < 5


def test_a_call_without_an_answer_ends_at_the_timeout(connect, tmp_path):
    client = connect()
    client.timeout = 0.5
    began = time.monotonic()
    assert "0.5" in client.call("hang", {"busy": str(tmp_path / "busy")})["error"]
    assert time.monotonic() - began < 5
    client.timeout = 20
    # the server is told to give up, and still answers the next calls
    assert client.call("seen", {})["seen"][-1]["method"] == "notifications/cancelled"


def test_a_server_that_stops_reading_does_not_block(connect):
    client = connect()
    client.timeout = 0.5
    assert "error" in client.call("deaf", {})
    began = time.monotonic()
    assert "error" in client.call("echo", {"big": "x" * 2_000_000})  # more than the pipe holds
    client.close()
    assert time.monotonic() - began < 15 and not client.alive()


def test_start_fails_on_a_server_that_does_not_answer(connect, tmp_path):
    with pytest.raises(RuntimeError):
        connect("--mute", timeout=0.5)
    with pytest.raises(RuntimeError):
        McpClient([str(tmp_path / "missing")]).start()
    with pytest.raises(RuntimeError, match="broken on purpose"):  # what the server wrote before it ended
        McpClient([sys.executable, "-c", "import sys; sys.exit('broken on purpose')"], timeout=20).start()


def test_a_client_not_started_or_closed_answers_error(connect):
    client = connect(start=False)
    assert not client.alive() and "error" in client.call("echo", {})
    client.close()
    client = connect()
    client.close()
    client.close()
    assert not client.alive() and "error" in client.call("echo", {})


@pytest.mark.skipif(os.name == "nt", reason="signals of POSIX")
def test_close_ends_its_own_server_only(connect, monkeypatch):
    monkeypatch.setattr(mcp_client, "GRACE", 0.3)
    stubborn, other = connect("--stubborn"), connect()
    pid = stubborn.call("echo", {})["pid"]
    stubborn.close()
    assert not _running(pid)
    assert other.alive() and other.call("echo", {"k": 1})["k"] == 1


# -- the pinned server -------------------------------------------------------------------------

def _computer(monkeypatch, system, machine):
    monkeypatch.setattr(server.sys, "platform", system)
    monkeypatch.setattr(server.platform, "machine", lambda: machine)


def test_windows_arm64_is_not_supported(monkeypatch, tmp_path):
    _computer(monkeypatch, "win32", "ARM64")
    assert not server.supported()
    with pytest.raises(RuntimeError):
        server.install(tmp_path, "blender")
    assert server.binary(tmp_path) is None


@pytest.mark.parametrize("system, machine, name", [
    ("darwin", "arm64", "rust-blender-mcp-aarch64-apple-darwin.tar.gz"),
    ("darwin", "x86_64", "rust-blender-mcp-x86_64-apple-darwin.tar.gz"),
    ("linux", "aarch64", "rust-blender-mcp-aarch64-unknown-linux-gnu.tar.gz"),
    ("linux", "x86_64", "rust-blender-mcp-x86_64-unknown-linux-gnu.tar.gz"),
    ("win32", "AMD64", "rust-blender-mcp-x86_64-pc-windows-msvc.zip"),
])
def test_every_build_has_its_digest(monkeypatch, system, machine, name):
    _computer(monkeypatch, system, machine)
    assert server.supported() and server.archive() == name and len(server.SHA256[name]) == 64


def test_the_command_of_the_server():
    assert server.VERSION == "0.5.7"
    assert server.command(Path("/x/rust-blender-mcp"), 12) == [str(Path("/x/rust-blender-mcp")), "--exec", "guarded",
                                                               "--pid", "12"]


SCRIPT = """#!{python}
import json, os, sys
with open({log!r}, "a") as f:
    f.write(json.dumps([sys.argv[1:], sorted(k for k in os.environ if k.startswith(("BMCP_", "PYTHON")))]) + "\\n")
if os.path.exists({fail!r}):
    sys.exit("Blender is running with the bridge loaded")
"""


@pytest.fixture
def release(monkeypatch, tmp_path):
    """A release folder on disk in place of GitHub's, for a Mac; ``release(members)`` writes its archive
    (the good one without ``members``) and pins its digest."""
    studio.isolate(tmp_path / "alone", monkeypatch.setenv)  # the server says it opens a Blender
    if os.name == "nt":
        pytest.skip("the fake server is a script")
    _computer(monkeypatch, "darwin", "arm64")
    folder = tmp_path / "release"
    folder.mkdir()
    monkeypatch.setattr(server, "RELEASE", folder.as_uri())
    top = "rust-blender-mcp-aarch64-apple-darwin"

    def make(members=None):
        script = SCRIPT.format(python=sys.executable, log=str(tmp_path / "log"), fail=str(tmp_path / "fail"))
        path = folder / f"{top}.tar.gz"
        with tarfile.open(path, "w:gz") as tar:
            for info, data in members if members is not None else [
                    (_file(f"{top}/rust-blender-mcp"), script.encode()), (_file(f"{top}/libbmcp_bridge.dylib"), b"bridge")]:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        monkeypatch.setitem(server.SHA256, path.name, hashlib.sha256(path.read_bytes()).hexdigest())
        return path

    make.log = lambda: [json.loads(x) for x in (tmp_path / "log").read_text().splitlines()]
    make.fail, make.top = tmp_path / "fail", top
    return make


def _file(name, kind=tarfile.REGTYPE, link=""):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, link
    return info


def _left(data_dir) -> list:
    return [p for p in data_dir.rglob("*") if p.is_file()] if data_dir.exists() else []


def test_install_unpacks_and_installs_into_blender(release, tmp_path, monkeypatch):
    release()
    monkeypatch.setenv("BMCP_CONNECT", "elsewhere:1")
    monkeypatch.setenv("PYTHONHOME_TEST", "1")
    data, steps = tmp_path / "data", []
    assert server.binary(data) is None
    exe = server.install(data, "/apps/Blender 5", progress=lambda f, m: steps.append(f))
    assert exe == server.binary(data) and exe.is_absolute() and server.VERSION in str(exe)
    assert exe.stat().st_mode & stat.S_IXUSR and (exe.parent / "libbmcp_bridge.dylib").read_bytes() == b"bridge"
    assert release.log() == [[["--blender", "/apps/Blender 5", "install"], []]]
    assert steps == sorted(steps) and steps[-1] == 1.0
    assert [p.name for p in (data / "bin").iterdir()] == [exe.parent.name]  # no working folder left


def test_install_for_another_blender_does_not_download_again(release, tmp_path):
    archive = release()
    data = tmp_path / "data"
    exe = server.install(data, "/one")
    archive.unlink()
    assert server.install(data, "/two") == exe
    assert [args[1] for args, _env in release.log()] == ["/one", "/two"]


def test_a_wrong_digest_is_refused(release, tmp_path, monkeypatch):
    archive = release()
    monkeypatch.setitem(server.SHA256, archive.name, "0" * 64)
    data = tmp_path / "data"
    with pytest.raises(RuntimeError, match="SHA-256"):
        server.install(data, "/one")
    assert server.binary(data) is None and not list((data / "bin").iterdir())
    assert not (tmp_path / "log").exists()


def test_a_failed_download_or_blender_leaves_nothing(release, tmp_path):
    archive, data = release(), tmp_path / "data"
    release.fail.touch()
    with pytest.raises(RuntimeError, match="bridge loaded"):  # the words of the server
        server.install(data, "/one")
    assert server.binary(data) is None and not list((data / "bin").iterdir())
    archive.unlink()
    with pytest.raises(RuntimeError):
        server.install(data, "/one")
    assert server.binary(data) is None and not list((data / "bin").iterdir())


def test_a_half_installed_server_is_not_returned_and_is_replaced(release, tmp_path):
    release()
    data = tmp_path / "data"
    exe = server.install(data, "/one")
    (exe.parent / "libbmcp_bridge.dylib").unlink()
    assert server.binary(data) is None
    assert server.install(data, "/one") == exe == server.binary(data)


@pytest.mark.parametrize("bad", [
    _file("../outside"), _file("/outside"), _file("a/../../outside"), _file("C:\\outside"), _file("..\\outside"),
    _file("link", tarfile.SYMTYPE, "/etc"), _file("hard", tarfile.LNKTYPE, "../outside"), _file("pipe", tarfile.FIFOTYPE),
], ids=lambda info: info.name)
def test_an_archive_that_leaves_its_folder_is_refused(release, tmp_path, bad):
    release([(_file(f"{release.top}/rust-blender-mcp"), b""), (bad, b"")])
    data = tmp_path / "data"
    with pytest.raises(RuntimeError, match="archivio"):
        server.install(data, "/one")
    assert not _left(data) and not (tmp_path / "log").exists()


def test_an_archive_without_the_bridge_is_refused(release, tmp_path):
    release([(_file(f"{release.top}/rust-blender-mcp"), b"")])
    with pytest.raises(RuntimeError, match="archivio"):
        server.install(tmp_path / "data", "/one")
    assert not _left(tmp_path / "data")


def test_the_zip_of_windows_is_unpacked_with_the_same_checks(tmp_path):
    good, bad, link = tmp_path / "good.zip", tmp_path / "bad.zip", tmp_path / "link.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.writestr("top/", "")
        z.writestr("top/rust-blender-mcp.exe", b"exe")
    server.unpack(good, tmp_path / "out")
    assert (tmp_path / "out" / "top" / "rust-blender-mcp.exe").read_bytes() == b"exe"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("top/fine", b"")
        z.writestr("../outside", b"")
    with zipfile.ZipFile(link, "w") as z:
        info = zipfile.ZipInfo("top/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, "/etc")
    for archive in (bad, link):
        with pytest.raises(RuntimeError, match="archivio"):
            server.unpack(archive, tmp_path / "refused")
    assert not (tmp_path / "outside").exists() and not _left(tmp_path / "refused")


def test_the_extension_goes_into_blender_only_when_the_server_is_in_its_place(release, tmp_path, monkeypatch):
    """A server that cannot take its folder is not installed, as the message says: and then Blender has no extension of it either."""
    from pathlib import Path

    release()
    data, rename = tmp_path / "data", Path.rename

    def full(self, target):
        if Path(target).parent == data / "bin":
            raise OSError(28, "No space left on device")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", full)
    with pytest.raises(RuntimeError, match="non è stato installato"):
        server.install(data, "/one")
    assert server.binary(data) is None and not list((data / "bin").iterdir())
    assert not (tmp_path / "log").exists()  # the server was never asked to install its extension


def test_no_secret_of_the_program_goes_to_blender_or_to_the_server(monkeypatch):
    """Blender runs scripts of whoever made the file, and the server is somebody else's program: the keys the program was started
    with - of the models, of a database, of the web - stay with it."""
    from ppg_blender_em import blender

    kept = {"PATH": "/usr/bin", "HOME": "/home/x", "LANG": "it_IT.UTF-8", "BLENDER_USER_SCRIPTS": "/s", "DISPLAY": ":0", "XDG_RUNTIME_DIR": "/run/x", "TMPDIR": "/tmp/x"}
    secret = {"ANTHROPIC_API_KEY": "k", "OPENAI_API_KEY": "k", "HF_TOKEN": "t", "github_token": "t", "AWS_SECRET_ACCESS_KEY": "s", "PGPASSWORD": "p",
              "Database_Password": "p", "R2_ACCESS_KEY_ID": "k", "CLOUDFLARE_API_TOKEN": "t", "MY_SECRET": "s"}
    assert blender.environment({**kept, **secret}) == kept
    for name, value in {**kept, **secret, "BMCP_CONNECT": "elsewhere:1"}.items():
        monkeypatch.setenv(name, value)
    env = server.environment()
    assert not {*secret, "BMCP_CONNECT"} & {*env} and kept.items() <= env.items()


QUIET = """#!{python}
import sys
if sys.argv[-1] == "install":
    print("Installing into " + sys.argv[2] + " ...")
    sys.exit("Error: Blender could not install the extension: ")
print("[ ok ] Blender: " + sys.argv[2])
print("[{mark}] extension: {state}")
"""


@pytest.mark.parametrize("state", ["installed", "not installed; run: rust-blender-mcp install", "installed but disabled: enable it"])
def test_a_blender_that_ends_without_saying_why_is_asked_whether_it_did_it(tmp_path, monkeypatch, state):
    """Blender may install and enable the extension and then end badly, saying nothing: the server reports a failure with no reason.
    What is there is asked: done, it is done; else the message says what was found."""
    studio.isolate(tmp_path / "alone", monkeypatch.setenv)
    if os.name == "nt":
        pytest.skip("the fake server is a script")
    fake = tmp_path / "rust-blender-mcp"
    fake.write_text(QUIET.format(python=sys.executable, mark="ok" if state == "installed" else "FAIL", state=state))
    fake.chmod(0o755)
    if state == "installed":
        server._into_blender(fake, "/one", lambda *a: None)
        return
    with pytest.raises(RuntimeError) as said:
        server._into_blender(fake, "/one", lambda *a: None)
    assert "senza dire perché" in str(said.value) and state.split(";")[0].split(":")[0] in str(said.value)


def test_a_reason_is_not_asked_again(tmp_path, monkeypatch):
    """Blender open with the bridge, for one: the extension there may be of another version, so that it is there tells nothing."""
    studio.isolate(tmp_path / "alone", monkeypatch.setenv)
    if os.name == "nt":
        pytest.skip("the fake server is a script")
    fake = tmp_path / "rust-blender-mcp"
    fake.write_text(QUIET.format(python=sys.executable, mark="ok", state="installed")
                    .replace("Error: Blender could not install the extension: ", "Blender is running with the bridge loaded (pid 7). Close it first"))
    fake.chmod(0o755)
    with pytest.raises(RuntimeError, match="bridge loaded"):
        server._into_blender(fake, "/one", lambda *a: None)
