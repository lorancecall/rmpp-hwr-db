"""The checks on pull requests (scripts/validate.py) and on language names from issues.

  python tests/test_checks.py           also runs under pytest; needs git, no network
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)                                      # validate.py reads languages.json from the current folder
sys.path.insert(0, str(ROOT / "scripts"))
import add_language  # noqa: E402
import languages  # noqa: E402
import validate  # noqa: E402

ALICE, BOB = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
ISSUES = {1: ("alice", True), 2: ("bob", True), 3: ("alice", False)}      # number: (opened by, approved)


def git(*a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a], check=True, capture_output=True)


def put(wid, issue, pages=1, lang="ko"):
    d = Path("data") / lang / wid
    (d / ("a" * 16)).mkdir(parents=True, exist_ok=True)
    (d / "writer.json").write_text(json.dumps({"writer": wid, "consent_issue": issue, "license": "CC-BY-4.0"}))
    for p in range(pages):
        (d / ("a" * 16) / f"page-{p:02d}.json").write_text(json.dumps({
            "format": validate.FORMAT, "writer": wid, "session": "a" * 16, "page": p, "items": [], "assign": [],
            "strokes": [], "qc": [], "template": {"page_px": [1620, 2160]}}))


def check(change, author):
    """A dataset with alice's data, `change` on a branch -> (passed, output)."""
    def issue(repo, num):
        login, ok = ISSUES[num]
        return {"number": num, "user": {"login": login}, "labels": [{"name": "consent-approved"}] if ok else []}
    log = io.StringIO()
    with tempfile.TemporaryDirectory() as t:
        os.chdir(t)
        try:
            git("init", "-q", "-b", "main")
            put(ALICE, 1, pages=2)
            Path("README.md").write_text("x")
            git("add", "-A"); git("commit", "-q", "-m", "base"); git("checkout", "-q", "-b", "pr")
            change()
            git("add", "-A"); git("commit", "-q", "-m", "change")
            args = ["validate.py", "--base", "main", "--author", author, "--repo", "owner/db"]
            with mock.patch.object(validate, "gh_issue", issue), mock.patch.object(sys, "argv", args), redirect_stdout(log):
                try:
                    validate.main()
                except SystemExit as e:
                    return not e.code, log.getvalue()
        finally:
            os.chdir(ROOT)


def remove():
    shutil.rmtree(Path("data/ko") / ALICE)


def test_contributing_still_works():
    for change, author in ((lambda: put(BOB, 2), "bob"), (lambda: put(ALICE, 1, pages=3), "alice"),
                           (lambda: Path("README.md").write_text("y"), "owner")):
        ok, log = check(change, author)
        assert ok, log


def test_removing_data():
    assert not check(remove, "bob")[0]
    assert check(remove, "alice")[0]                 # the contributor's own
    ok, log = check(remove, "owner")                 # the maintainer, for a withdrawal request
    assert ok and f"removes data/ko/{ALICE}/writer.json" in log
    assert not check(lambda: Path("README.md").unlink(), "bob")[0]
    assert not check(lambda: (Path("data/ko") / ALICE / "writer.json").unlink(), "alice")[0]   # pages would remain


def test_removing_needs_no_approval():
    with mock.patch.dict(ISSUES, {1: ("alice", False)}):
        assert check(remove, "alice")[0]
        assert not check(lambda: put(ALICE, 1, pages=3), "alice")[0]


def test_data_of_others_is_not_taken_over():
    assert not check(lambda: put(ALICE, 2, pages=2), "bob")[0]             # own consent issue written into it
    assert not check(lambda: put(ALICE, 2, lang="en"), "bob")[0]           # the same writer id in another language
    assert not check(lambda: put(ALICE, 2, pages=2), "owner")[0]
    assert not check(lambda: put(BOB, 3), "alice")[0]                      # not approved


def test_type_changes_and_renames():
    page = Path("data/ko") / ALICE / ("a" * 16) / "page-00.json"

    def link():
        page.unlink()
        page.symlink_to("page-01.json")
    assert not check(link, "alice")[0]
    assert not check(lambda: shutil.move(Path("data/ko") / ALICE, Path("data/ko") / BOB), "bob")[0]


def request(language="_No response_", other="_No response_"):
    return f"### Language\n\n{language}\n\n### Other language\n\n{other}\n"


def test_names_come_from_the_table():
    assert set(languages.NAMES) == languages.ISO_639_1 | languages.VARIANTS
    assert languages.parse_request(request("Georgian / ქართული (ka)")) == ("ka", "Georgian", "ქართული")
    assert languages.parse_request(request('Any "text" / here (ka)')) == ("ka", "Georgian", "ქართული")
    assert languages.parse_request(request(other='ka "text" / here')) == ("ka", "Georgian", "ქართული")
    assert languages.parse_request(request(other="nothing useful")) == ("nothing", "", "")
    assert languages.parse_request(request()) == ("", "", "")


def test_every_language_gives_valid_forms():
    try:
        import yaml
    except ImportError:
        print("     (PyYAML is not installed: forms not parsed)")
        return
    general = (ROOT / ".github/ISSUE_TEMPLATE/join.yml").read_text(encoding="utf-8")
    for code, (name, native) in languages.NAMES.items():
        form = yaml.safe_load(add_language.join_form(code, name, native))
        assert f"lang:{code}" in form["labels"]
        with tempfile.TemporaryDirectory() as t:
            tpl = Path(t) / ".github" / "ISSUE_TEMPLATE"
            shutil.copytree(ROOT / ".github/ISSUE_TEMPLATE", tpl)
            with mock.patch.object(add_language, "ROOT", Path(t)):
                add_language.update_forms(code, name, native)
            for f in tpl.glob("*.yml"):
                yaml.safe_load(f.read_text(encoding="utf-8"))
    assert general == (ROOT / ".github/ISSUE_TEMPLATE/join.yml").read_text(encoding="utf-8")


def test_add_language_refuses_quotes():
    with mock.patch.object(sys, "argv", ["add_language.py", "ka", 'a "b"', "c"]):
        try:
            add_language.main()
        except SystemExit as e:
            assert "must not contain" in str(e)
        else:
            raise AssertionError("accepted")


if __name__ == "__main__":
    bad = 0
    for name, f in [(n, f) for n, f in globals().items() if n.startswith("test_")]:
        try:
            f()
            print("ok  ", name)
        except Exception as e:  # noqa: BLE001
            bad += 1
            print("FAIL", name, type(e).__name__, e)
    sys.exit(1 if bad else 0)
