from test_package import make_project

from ppg_heriverse import HeriversePlugin


def test_command_writes_the_zip_and_says_what_is_in_it(tmp_path, capsys):
    root = make_project(tmp_path)
    assert HeriversePlugin().command(str(root), "--out", str(tmp_path / "a.zip")) == 0
    assert (tmp_path / "a.zip").is_file()
    assert "2 proxy" in capsys.readouterr().out


def test_command_says_why_it_cannot(tmp_path, capsys):
    assert HeriversePlugin().command(str(tmp_path)) == 2
    assert "ppg_scene.json" in capsys.readouterr().out


def test_plugin_adds_its_action_and_command():
    class Context:
        actions, commands = [], []

        def add_action(self, title, callback, **kw):
            self.actions.append(title)

        def add_command(self, name, function, **kw):
            self.commands.append(name)

    plugin = HeriversePlugin()
    plugin.activate(Context())
    assert Context.commands == ["heriverse"] and len(Context.actions) == 1
