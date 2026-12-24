"""What the wheel carries: the built web application and the invented example."""
from ppg_virtualp import EXAMPLE, WEB


def test_the_web_app_is_in_the_package():
    assert (WEB / "index.html").is_file() and (WEB / "costruttore.html").is_file()
    assert list((WEB / "wasm").glob("*.wasm")) and (WEB / "models" / "hand_landmarker.task").is_file()
    assert not list(WEB.rglob("voce-it.tar.gz"))
    model = EXAMPLE / "modelli" / "torre-esempio"
    assert (model / "em.json").is_file() and len(list((model / "EM" / "proxies").glob("*.glb"))) == 13
    assert (EXAMPLE / "presentazione.json").is_file() and (EXAMPLE / "modelli" / "pianta-esempio" / "pianta.json").is_file()


def test_only_the_runtime_that_is_loaded():
    assert sorted(p.name for p in (WEB / "wasm").iterdir()) == ["vision_wasm_internal.js", "vision_wasm_internal.wasm"]
