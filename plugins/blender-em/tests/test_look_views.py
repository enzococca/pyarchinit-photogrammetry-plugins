"""The 3D views under *Realistico* (``blender_look.views``, which runs in Blender): here with a stand-in for ``bpy``, as only what it
writes where is looked at; the same in a real Blender is in :mod:`test_blender_look`."""
from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

import pytest

import ppg_blender_em


class Screen(dict):
    """Custom properties as an ID has them, and its areas."""

    def __init__(self, name: str, kinds: list[tuple[str, str]]):
        super().__init__()
        shade = lambda how: types.SimpleNamespace(active=types.SimpleNamespace(shading=types.SimpleNamespace(type=how)))  # noqa: E731
        self.name, self.areas = name, [types.SimpleNamespace(type=kind, spaces=shade(how)) for kind, how in kinds]

    def shown(self) -> list[str]:
        return [a.spaces.active.shading.type for a in self.areas]


@pytest.fixture
def look(monkeypatch):
    """``blender_look`` with a ``bpy`` of one window; ``look.screen`` is its screen, ``look.opened()`` the same file opened again: what was in
    memory is gone, what was written on the screen is there."""
    bpy = types.ModuleType("bpy")
    bpy.context = types.SimpleNamespace(window_manager=types.SimpleNamespace(windows=[]))
    tree = types.ModuleType("mathutils.bvhtree")
    tree.BVHTree = object
    maths = types.ModuleType("mathutils")
    maths.Vector, maths.bvhtree = object, tree
    for name, module in (("bpy", bpy), ("mathutils", maths), ("mathutils.bvhtree", tree)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.syspath_prepend(str(Path(ppg_blender_em.__file__).parent))
    for name in ("blender_look", "blender_edge", "look_map"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("blender_look")
    module.screen = Screen("Layout", [("OUTLINER", "SOLID"), ("VIEW_3D", "SOLID"), ("VIEW_3D", "WIREFRAME"), ("VIEW_3D", "SOLID"), ("VIEW_3D", "RENDERED")])
    bpy.context.window_manager.windows.append(types.SimpleNamespace(screen=module.screen))
    yield module
    for name in ("blender_look", "blender_edge", "look_map"):
        sys.modules.pop(name, None)


def test_the_views_show_materials_and_go_back(look):
    look.views(True)
    assert look.screen.shown() == ["SOLID", "MATERIAL", "WIREFRAME", "MATERIAL", "RENDERED"]
    look.views(False)
    assert look.screen.shown() == ["SOLID", "SOLID", "WIREFRAME", "SOLID", "RENDERED"] and not dict(look.screen)


def test_a_file_saved_with_the_look_on_goes_back_when_opened_again(look):
    """Which views were changed is written on the screen, which is saved with the file: nothing of it is only in the memory of the session
    that changed them. A view the user set to something else meanwhile is left as they set it."""
    look.views(True)
    kept = dict(look.screen)  # what the file holds
    assert kept and all(isinstance(k, str) and k.startswith("ppg_") for k in kept)
    look.screen.areas[3].spaces.active.shading.type = "RENDERED"  # the user's
    look.views(True)  # looked after again: nothing more to change
    look.views(False)
    assert look.screen.shown() == ["SOLID", "SOLID", "WIREFRAME", "RENDERED", "RENDERED"] and not dict(look.screen)


def test_a_view_that_showed_materials_already_stays_so(look):
    look.screen.areas[1].spaces.active.shading.type = "MATERIAL"
    look.views(True)
    look.views(False)
    assert look.screen.shown() == ["SOLID", "MATERIAL", "WIREFRAME", "SOLID", "RENDERED"]
