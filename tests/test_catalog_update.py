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


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _reader_accepts(live, publication):
    """OA's cold-reader rule: each member's live bytes are its source or its recorded install."""
    return all(
        _sha((live / entry["path"]).read_bytes())
        in {entry["source_byte_sha256"], entry["installed"]["byte_sha256"]}
        for entry in publication["entries"]
    )


def test_a_managed_update_skips_a_preserved_starter_and_reports_the_change(installation):
    """Decided 2026-12-11: a managed release skips any template marked as the user's own,
    reports the change it skipped, and the user applies that change by saying so."""
    source, live, previous = installation
    policy = live.parent / "preserved-starters.json"
    policy.write_text('["second.json"]')
    mine = (live / "second.json").read_bytes()
    put(source, "first", "improved")
    reviewed = put(source, "second", "reviewed merge")
    put(source, "third", "new definition")

    report, result = update.project_catalog(source, live)

    assert not report.errors
    assert (live / "second.json").read_bytes() == mine  # never rewritten
    assert (live / "first.json").read_bytes() == (source / "first.json").read_bytes()
    assert (live / "third.json").read_bytes() == (source / "third.json").read_bytes()
    assert result.updated == result.copied == 1  # the starters that are not preserved
    [change] = report.skipped_preserved
    assert (change.filename, change.bundled_path, change.local_path) == (
        "second.json",
        reviewed,
        live / "second.json",
    )
    assert change.bundled_sha256 == _sha(reviewed.read_bytes())
    assert change.local_sha256 == _sha(mine)
    assert change.fields == ["content"]
    lines = "\n".join(templates.describe_skipped_preserved(report))
    for detail in (
        "second.json: bundled " + change.bundled_sha256[:12],
        "differs from yours " + change.local_sha256[:12] + " in: content",
        f"skipped bundled version: {reviewed}",
        "espansr starters --adopt second.json",
    ):
        assert detail in lines, detail
    assert "reviewed merge" not in lines and "Original second" not in lines  # never the text

    published = read_publication(live)
    assert published["publication"] == "qualified" and published != previous
    entry = next(e for e in published["entries"] if e["path"] == "second.json")
    assert entry["installed"]["status"] == "preserved"
    assert entry["installed"]["byte_sha256"] == change.local_sha256
    assert entry["source_byte_sha256"] == change.bundled_sha256  # the skipped version, recorded
    assert _reader_accepts(live, published)
    assert not (live / update.JOURNAL).exists()

    # Every later update keeps skipping it and reporting the same change.
    report, result = update.project_catalog(source, live)
    assert not report.errors and result.updated == result.copied == 0
    assert report.skipped_preserved == [change]
    assert (live / "second.json").read_bytes() == mine

    # The user says so: that exact change is applied after a byte-exact backup,
    # and the starter stays preserved for every later release.
    report, result = update.project_catalog(source, live, adopt=["second.json"])
    assert not report.errors and result.updated == 1 and not report.skipped_preserved
    assert (live / "second.json").read_bytes() == reviewed.read_bytes()
    backups = sorted((live / "_versions" / "second").glob("preserved-before-adopting-bundled-*"))
    assert [backup.read_bytes() for backup in backups] == [mine]
    assert policy.read_text() == '["second.json"]'
    published = read_publication(live)
    entry = next(e for e in published["entries"] if e["path"] == "second.json")
    assert entry["installed"]["status"] == "equal"
    assert _reader_accepts(live, published)
    adopted = (live / "second.json").read_bytes()
    put(source, "second", "a later release")
    report, _ = update.project_catalog(source, live)
    assert [c.filename for c in report.skipped_preserved] == ["second.json"]
    assert (live / "second.json").read_bytes() == adopted


def test_only_the_preservation_policy_lets_a_differing_member_qualify(installation):
    """The same difference is drift, and unqualified, unless the policy lists that file."""
    source, live, _ = installation
    put(live, "second", "hand edit")
    policy = live.parent / "preserved-starters.json"
    for text, status in (
        (None, "drift"),
        ("{", "drift"),
        ('["first.json"]', "drift"),
        ('["second.json"]', "preserved"),
    ):
        if text is not None:
            policy.write_text(text)
        catalog = update.build_catalog(source, live)
        entry = next(e for e in catalog["entries"] if e["path"] == "second.json")
        assert entry["installed"]["status"] == status, text
        assert catalog["publication"] == ("qualified" if status == "preserved" else "unqualified")
        if status == "drift":
            assert "second.json" in str(update.qualification_error(catalog, "retained"))


@pytest.mark.parametrize(
    "name, error",
    [
        ("first.json", "not a live starter listed in preserved-starters.json"),
        ("absent.json", "not a live starter listed in preserved-starters.json"),
        ("mine.json", "no bundled starter has that filename"),
    ],
)
def test_adopting_needs_a_preserved_starter_with_a_bundled_version(installation, name, error):
    source, live, previous = installation
    put(live, "mine", "my own prompt")
    (live.parent / "preserved-starters.json").write_text('["second.json", "mine.json"]')
    put(source, "second", "reviewed merge")
    before = {path.name: path.read_bytes() for path in live.glob("*.json")}

    report, result = update.project_catalog(source, live, adopt=[name])

    assert any(error in message for message in report.errors) and result.updated == 0
    assert {path.name: path.read_bytes() for path in live.glob("*.json")} == before
    assert read_publication(live) == previous


def test_a_local_only_preserved_starter_is_never_adopted(installation):
    source, live, _ = installation
    put(live, "second", "private copy", local_only=True)
    (live.parent / "preserved-starters.json").write_text('["second.json"]')
    mine = (live / "second.json").read_bytes()

    report, _ = update.project_catalog(source, live, adopt=["second.json"])

    assert "marked Local only" in report.errors[0]
    assert (live / "second.json").read_bytes() == mine
    report, _ = update.project_catalog(source, live)
    assert not report.skipped_preserved  # private copies are never described
    assert (live / "second.json").read_bytes() == mine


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
