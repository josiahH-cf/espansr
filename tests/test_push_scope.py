"""Real Git checks for the explicit legacy template push."""

import json
import subprocess
from pathlib import Path

import pytest

from espansr.core.config import Config, ConfigManager
from espansr.core.remote import RemoteError, RemoteManager

SECRET = "PRIVATE-PUSH-SCOPE-6203"
PRIVATE = {
    "name": "Private",
    "trigger": ":private",
    "content": f"{SECRET} body",
    "local_only": True,
}


@pytest.fixture(autouse=True)
def git_identity(monkeypatch):
    for key in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(key, "espansr test")
    for key in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(key, "test@example.invalid")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _write(repo: Path, rel: str, data) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _holds_secret(bare: Path) -> bool:
    objects = [t for t in _git(bare, "rev-list", "--objects", "--all").split() if len(t) == 40]
    batch = subprocess.run(
        ["git", "-C", str(bare), "cat-file", "--batch"],
        input="\n".join(objects).encode() + b"\n",
        capture_output=True,
        check=True,
    ).stdout
    return SECRET.encode() in batch


def _refs(bare: Path) -> dict:
    out = _git(bare, "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(line.split() for line in out.splitlines())


def _bare(tmp_path: Path, name: str) -> Path:
    bare = tmp_path / f"{name}.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    return bare


@pytest.fixture()
def store_on_origin(tmp_path):
    """A template store whose origin already holds a private version its mirror lacks."""
    origin, mirror, store = (
        _bare(tmp_path, "s-origin"),
        _bare(tmp_path, "s-mirror"),
        tmp_path / "store",
    )
    store.mkdir()
    _git(store, "init", "-q", "-b", "main")
    _write(store, "greeting.json", {"name": "Greeting", "trigger": ":greet", "content": "hi"})
    config = ConfigManager(config_path=tmp_path / "config.json")
    config.save(Config())
    manager = RemoteManager(templates_dir=store, config_manager=config)
    manager.set_remote(str(origin))
    manager.push()
    _git(store, "push", "-q", str(mirror), "main")
    _write(store, "private.json", PRIVATE)
    _commit(store, "private version sent by plain git")
    _git(store, "push", "-q", "origin", "main")
    _git(store, "rm", "-q", "private.json")
    _commit(store, "remove it")
    _write(store, "greeting.json", {"name": "Greeting", "trigger": ":greet", "content": "hello"})
    _commit(store, "safe change")
    return store, mirror, manager


def test_the_template_push_checks_what_its_pushurl_has(store_on_origin):
    store, mirror, manager = store_on_origin
    _git(store, "config", "remote.origin.pushurl", str(mirror))
    before = _refs(mirror)

    with pytest.raises(
        RemoteError, match=r"contain local-only templates: private\.json"
    ) as refused:
        manager.push()

    assert _refs(mirror) == before and not _holds_secret(mirror)
    assert "take them out of those commits" in str(refused.value)
    assert "reset --soft" not in str(refused.value)


def test_the_template_push_to_its_fetch_url_is_unchanged(store_on_origin):
    """Fetched and pushed alike: the history origin has is not sent again or refused."""
    store, _, manager = store_on_origin
    assert manager.push() is True
    assert _git(store, "rev-parse", "origin/main") == _git(store, "rev-parse", "HEAD")


def _template_push(manager: RemoteManager, entry: str) -> bool:
    return manager.push() if entry == "push" else manager.push_templates(["greeting.json"])


@pytest.mark.parametrize("entry", ["push", "push_templates"])
def test_a_template_push_after_set_remote_reads_the_new_repository(
    store_on_origin, tmp_path, entry
):
    """set_remote() leaves origin's tracking refs describing the old repository, not the new one."""
    store, _, manager = store_on_origin
    empty = _bare(tmp_path, "s-empty")
    manager.set_remote(str(empty))
    _write(store, "greeting.json", {"name": "Greeting", "trigger": ":greet", "content": "hey"})

    with pytest.raises(
        RemoteError, match=r"contain local-only templates: private\.json"
    ) as refused:
        _template_push(manager, entry)

    assert _refs(empty) == {} and not _holds_secret(empty)
    assert "take them out of those commits" in str(refused.value)
    assert "reset --soft" not in str(refused.value)  # origin/main is the old repository's


@pytest.mark.parametrize("entry", ["push", "push_templates"])
def test_public_history_still_goes_to_the_repository_set_remote_names(tmp_path, entry):
    old, new, store = _bare(tmp_path, "p-old"), _bare(tmp_path, "p-new"), tmp_path / "store"
    store.mkdir()
    _git(store, "init", "-q", "-b", "main")
    _write(store, "greeting.json", {"name": "Greeting", "trigger": ":greet", "content": "hi"})
    config = ConfigManager(config_path=tmp_path / "config.json")
    config.save(Config())
    manager = RemoteManager(templates_dir=store, config_manager=config)
    manager.set_remote(str(old))
    manager.push()
    manager.set_remote(str(new))
    _write(store, "greeting.json", {"name": "Greeting", "trigger": ":greet", "content": "hey"})

    assert _template_push(manager, entry) is True

    assert _refs(new)["refs/heads/main"] == _git(store, "rev-parse", "HEAD")
