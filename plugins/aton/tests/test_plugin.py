from test_aton import live, login, make_chunk

import ppg_aton
from ppg_aton import AtonPlugin
from ppg_aton.publish import Server


def test_a_server_that_still_takes_the_sample_users_is_said(monkeypatch):
    monkeypatch.setattr(Server, "_call", lambda self, o, m, url, body=None, kind="": (200, b"{}"))
    assert Server("http://localhost:8080", "anna", "x").sample_users_open() == ["ra", "bastet"]
    monkeypatch.setattr(Server, "_call", lambda self, o, m, url, body=None, kind="": (401, b""))
    assert Server("http://localhost:8080", "anna", "x").sample_users_open() == []


def test_plugin_adds_its_action_and_command():
    class Context:
        actions, commands = [], []

        def add_action(self, title, callback, **kw):
            self.actions.append(title)

        def add_command(self, name, function, **kw):
            self.commands.append(name)

    AtonPlugin().activate(Context())
    assert Context.commands == ["aton"] and len(Context.actions) == 1


@live
def test_command_publishes_a_chunk_of_a_project(tmp_path, monkeypatch, capsys):
    url, user, password = login()
    chunk = make_chunk(tmp_path)
    monkeypatch.setattr(ppg_aton, "open_chunk", lambda project, label: chunk)
    monkeypatch.setenv("PPG_ATON_PASSWORD", password)
    assert AtonPlugin().command("p.ppg", "--server", url, "--user", user) == 0
    assert f"{url}/s/{user}/" in capsys.readouterr().out
