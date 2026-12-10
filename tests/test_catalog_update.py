"""Restart and withdrawal cases at the installed publisher's transaction boundary."""

import hashlib
import json
import shutil

import pytest

from espansr.core import catalog_update as update
from espansr.core import templates
from espansr.core.capability_catalog import PUBLICATION_PATH, publish_catalog, read_publication


def put(root, name, content, **fields):
    data = {"name": name, "trigger": ":" + name, "content": content, **fields}
    path = root / (name + ".json")
    path.write_bytes(json.dumps(data, indent=2).encode())
    return path


@pytest.fixture
def installation(tmp_path):
    source, live = tmp_path / "bundle", tmp_path / "live"
    source.mkdir()
    for name in ("first", "second"):
        put(source, name, "Original " + name)
    shutil.copytree(source, live)
    previous = publish_catalog(source, live)
    return source, live, previous


def test_preserved_conflict_is_reported_before_changing_any_published_member(installation):
    source, live, previous = installation
    (live.parent / "preserved-starters.json").write_text('["second.json"]')
    put(source, "first", "improved")
    reviewed = put(source, "second", "reviewed merge")
    put(source, "third", "new definition")

    report, result = update.project_catalog(source, live)
    assert report.errors and "second.json" in report.errors[0]
    assert result.copied == result.updated == 0
    assert json.loads((live / "first.json").read_bytes())["content"] == "Original first"
    assert not (live / "third.json").exists()
    assert read_publication(live) == previous
    assert not (live / update.JOURNAL).exists()

    # The operator adopts the reviewed edit on its own exact item. Its
    # preservation policy survives that decision and all future installs.
    shutil.copyfile(reviewed, live / reviewed.name)
    report, result = update.project_catalog(source, live)
    assert not report.errors
    assert result.updated == result.copied == 1
    published = read_publication(live)
    assert published["publication"] == "qualified"
    assert published["coverage"]["templates"] == 3
    assert (live.parent / "preserved-starters.json").read_text() == '["second.json"]'


def interrupt(source, live, monkeypatch):
    put(source, "first", "changed first")
    put(source, "second", "changed second")
    copy = templates.atomic_copy

    def stop_after_first(src, dst):
        copy(src, dst)
        if dst == live / "first.json":
            raise SystemExit(90)

    with monkeypatch.context() as m:
        m.setattr(templates, "atomic_copy", stop_after_first)
        with pytest.raises(SystemExit):
            update.project_catalog(source, live)


def test_cold_reader_can_verify_interrupted_member_and_publisher_can_resume(
    installation, monkeypatch
):
    source, live, previous = installation
    old = (live / "first.json").read_bytes()
    interrupt(source, live, monkeypatch)
    active = read_publication(live)
    assert active == previous
    journal = json.loads((live / update.JOURNAL).read_bytes())
    assert journal["interface"] == "espansr-catalog-update-v1"
    assert journal["previous_catalog_sha256"] == active["catalog_sha256"]
    member = journal["members"]["first.json"]
    entry = next(e for e in active["entries"] if e["path"] == "first.json")
    assert member["after_sha256"] == hashlib.sha256((live / "first.json").read_bytes()).hexdigest()
    assert member["before_sha256"] == entry["installed"]["byte_sha256"]
    saved = (live / update.UPDATE / (member["before_sha256"] + ".bin")).read_bytes()
    assert saved == old and hashlib.sha256(saved).hexdigest() == member["before_sha256"]

    # This second invocation starts with the first projection already advanced.
    report, _ = update.project_catalog(source, live)
    assert not report.errors
    assert read_publication(live)["catalog_sha256"] != active["catalog_sha256"]
    assert (live / "second.json").read_bytes() == (source / "second.json").read_bytes()
    assert not (live / update.JOURNAL).exists()
    assert not list((live / update.UPDATE).glob("*.bin"))


def test_interrupted_generation_cannot_restore_a_newly_private_template(installation, monkeypatch):
    source, live, _ = installation
    interrupt(source, live, monkeypatch)
    old = json.loads((live / update.JOURNAL).read_bytes())
    put(live, "first", "private after interruption", local_only=True)
    actual = hashlib.sha256((live / "first.json").read_bytes()).hexdigest()
    assert actual != old["members"]["first.json"]["after_sha256"]

    report, _ = update.project_catalog(source, live)
    assert not report.errors
    assert json.loads((live / "first.json").read_bytes())["local_only"] is True
    assert b"first.json" not in (live / PUBLICATION_PATH).read_bytes()
    assert not (live / update.JOURNAL).exists()
    assert not list((live / update.UPDATE).glob("*.bin"))


def test_sharing_change_after_preflight_keeps_the_operator_edit(installation, monkeypatch):
    source, live, _ = installation
    put(source, "first", "new first")
    prepare = update._prepare_previous

    def make_private(*args):
        complete = prepare(*args)
        put(live, "first", "keep this", local_only=True)
        return complete

    monkeypatch.setattr(update, "_prepare_previous", make_private)
    report, _ = update.project_catalog(source, live)
    assert report.errors
    assert json.loads((live / "first.json").read_bytes())["content"] == "keep this"
    assert not (live / PUBLICATION_PATH).exists()
    assert not (live / update.JOURNAL).exists()


def test_new_bundle_cannot_displace_an_unmanaged_trigger(installation):
    source, live, previous = installation
    put(live, "custom", "personal data", trigger=":incoming")
    put(source, "incoming", "proposed bundled definition")
    report, _ = update.project_catalog(source, live)
    assert report.errors == ["Invalid prospective trigger set. Check espansr validate."]
    assert not (live / "incoming.json").exists()
    assert read_publication(live) == previous
