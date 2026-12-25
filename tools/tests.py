"""Self-tests for the free, local plumbing: project resolution and move_item.

Run: .venv/bin/python tools/tests.py — builds throwaway project trees in a temp dir,
points server.PROJECTS at them, and asserts the intended behaviour of each case.
No network, no paid calls, nothing under projects/ is touched.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import envkeys  # noqa: E402
import server  # noqa: E402
import stems as stems_lib  # noqa: E402

ORIG_ROOT, ORIG_PROJECTS = server.ROOT, server.PROJECTS
FAILS: list[str] = []


def case(name):
    def deco(fn):
        tmp = Path(tempfile.mkdtemp(prefix="mm-tests-"))
        server.ROOT = tmp
        server.PROJECTS = tmp / "projects"
        try:
            fn(tmp)
            print(f"ok    {name}")
        except AssertionError as e:
            FAILS.append(name)
            print(f"FAIL  {name}: {e}")
        finally:
            server.ROOT, server.PROJECTS = ORIG_ROOT, ORIG_PROJECTS
            shutil.rmtree(tmp, ignore_errors=True)
        return fn
    return deco


def mkproject(tmp: Path, name: str) -> Path:
    p = tmp / "projects" / name
    (p / "output").mkdir(parents=True)
    return p


def item_ids(project: Path) -> list[str]:
    return sorted(d.name for d in (project / "output").iterdir() if d.is_dir())


# ---- _project resolution ----

@case("named existing project resolves")
def _(tmp):
    mkproject(tmp, "acme")
    assert server._project("acme") == tmp / "projects" / "acme"

@case("named missing project refuses")
def _(tmp):
    mkproject(tmp, "acme")
    try:
        server._project("ghost")
        assert False, "no error raised"
    except ValueError as e:
        assert "no project folder" in str(e), str(e)

@case("empty name with exactly one project resolves to it")
def _(tmp):
    mkproject(tmp, "acme")
    assert server._project("") == tmp / "projects" / "acme"

@case("empty name with several projects refuses and lists them")
def _(tmp):
    mkproject(tmp, "acme")
    mkproject(tmp, "zenith")
    try:
        server._project("")
        assert False, "no error raised"
    except ValueError as e:
        assert "acme" in str(e) and "zenith" in str(e), str(e)

@case("empty name with no projects refuses")
def _(tmp):
    try:
        server._project("")
        assert False, "no error raised"
    except ValueError as e:
        assert "none exist" in str(e), str(e)

@case("a tool call without a project surfaces the listing as error text")
def _(tmp):
    mkproject(tmp, "acme")
    mkproject(tmp, "zenith")
    out = server.create_item("stray")
    assert out.startswith("error:") and "acme" in out and "zenith" in out, out


# ---- create_item basics the move test relies on ----

@case("create_item numbers items per project and links work/public/video")
def _(tmp):
    mkproject(tmp, "acme")
    a = server.create_item("first", project="acme")
    b = server.create_item("second", project="acme")
    assert a.endswith("0001-first") and b.endswith("0002-second"), (a, b)
    assert (server.PROJECTS / "acme" / "output" / "0001-first" / "work" / "public" / "video").is_symlink()


# ---- move_item ----

@case("move_item renumbers, rewrites every plan id and rebuilds both ledgers")
def _(tmp):
    mkproject(tmp, "acme")
    mkproject(tmp, "zenith")
    server.create_item("keeper", project="zenith")
    server.create_item("stray", project="acme")
    stray = server.PROJECTS / "acme" / "output" / "0001-stray"
    (stray / "plan.v2.md").write_text((stray / "plan.md").read_text(), encoding="utf-8")
    out = server.move_item("0001-stray", to_project="zenith", project="acme")
    assert "->" in out and "0002-stray" in out, out
    moved = server.PROJECTS / "zenith" / "output" / "0002-stray"
    assert moved.is_dir() and item_ids(server.PROJECTS / "acme") == [], out
    for pf in ("plan.md", "plan.v2.md"):
        text = (moved / pf).read_text(encoding="utf-8")
        assert re.search(r"(?m)^id: 0002$", text), f"{pf} id not rewritten"
    for proj, want in (("acme", 0), ("zenith", 2)):
        db = sqlite3.connect(server.PROJECTS / proj / "ledger.sqlite")
        n = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        db.close()
        assert n == want, f"{proj} ledger has {n} items, wanted {want}"

@case("move_item refuses an item that already has gate lines")
def _(tmp):
    mkproject(tmp, "acme")
    mkproject(tmp, "zenith")
    server.create_item("gated", project="acme")
    server.record_gate("0001-gated", "gate1", "approved", project="acme")
    out = server.move_item("0001-gated", to_project="zenith", project="acme")
    assert out.startswith("error:") and "gate" in out, out
    assert (server.PROJECTS / "acme" / "output" / "0001-gated").is_dir(), "item was moved despite gates"

@case("move_item refuses a move into the same project")
def _(tmp):
    mkproject(tmp, "acme")
    server.create_item("same", project="acme")
    out = server.move_item("0001-same", to_project="acme", project="acme")
    assert out.startswith("error:") and "already" in out, out

@case("move_item refuses a missing target project")
def _(tmp):
    mkproject(tmp, "acme")
    server.create_item("x", project="acme")
    out = server.move_item("0001-x", to_project="ghost", project="acme")
    assert out.startswith("error:") and "ghost" in out, out

@case("move_item refuses a missing item")
def _(tmp):
    mkproject(tmp, "acme")
    mkproject(tmp, "zenith")
    out = server.move_item("0009-nothing", to_project="zenith", project="acme")
    assert out.startswith("error:"), out


# ---- create_project ----

@case("create_project scaffolds the documented tree and the project works at once")
def _(tmp):
    out = server.create_project("Acme Brand!")
    assert out.startswith("projects/acme-brand"), out
    p = server.PROJECTS / "acme-brand"
    for d in ["brand/examples", "brand/assets/logos", "brand/assets/fonts", "brand/assets/images", "brand/assets/video",
              "brand/assets/audio/foley", "brand/assets/audio/music", "characters", "series", "ideas", "planning", "inbox", "output"]:
        assert (p / d).is_dir(), f"missing {d}"
    for f in ["CLAUDE.md", "brand/BRAND.md", "brand/claims.md", "brand/taste.md", "brand/tokens.json",
              "brand/models.json", "brand/assets/audio/index.md", ".env.example", "ledger.sqlite"]:
        assert (p / f).is_file(), f"missing {f}"
    item = server.create_item("hello", project="acme-brand")
    assert item.endswith("0001-hello"), item

@case("create_project refuses an existing name and a garbage name")
def _(tmp):
    server.create_project("acme")
    out = server.create_project("acme")
    assert out.startswith("error:") and "exists" in out, out
    out2 = server.create_project("!!!")
    assert out2.startswith("error:"), out2


# ---- secrets: shell > project .env > root .env ----

@case("secrets resolve shell over project over root, and never cross projects")
def _(tmp):
    (tmp / ".env").write_text("K1=root1\nK2=root2\nK3=root3\n")
    a = tmp / "projects" / "acme"; a.mkdir(parents=True)
    (a / ".env").write_text("K2=proj2\nK3=proj3\n")
    b = tmp / "projects" / "zenith"; b.mkdir(parents=True)
    orig_file, orig_shell = envkeys.ENV_FILE, envkeys._shell
    envkeys.ENV_FILE = tmp / ".env"
    envkeys._shell = {"K3": "shell3"}
    try:
        assert envkeys.secret("K1", a) == "root1", "root fallback"
        assert envkeys.secret("K2", a) == "proj2", "project overrides root"
        assert envkeys.secret("K3", a) == "shell3", "shell overrides both"
        assert envkeys.secret("K2") == "root2", "no project named: root"
        assert envkeys.secret("K2", b) == "root2", "A's key invisible to B"
        try:
            envkeys.secret("NOPE", a)
            assert False, "missing key did not raise"
        except KeyError as e:
            assert "NOPE" in str(e)
    finally:
        envkeys.ENV_FILE, envkeys._shell = orig_file, orig_shell


# ---- stems guards and prune ----

@case("stem size is arithmetic and the guard kills an oversized file")
def _(tmp):
    exp = stems_lib._expected_bytes(2714, 30)  # the 90.47 s school film
    assert 17_000_000 < exp < 18_000_000, exp
    ok = tmp / "voice.wav"; ok.write_bytes(b"\0" * exp)
    stems_lib._size_guard(ok, exp)  # correct size passes untouched
    assert ok.exists()
    small_exp = 1000
    runaway = tmp / "music.wav"; runaway.write_bytes(b"\0" * 2_200_000)  # over limit (1000*1.1 + 1 MiB)
    try:
        stems_lib._size_guard(runaway, small_exp)
        assert False, "oversized file not caught"
    except stems_lib.StemsError as e:
        assert "deleted" in str(e) and not runaway.exists(), "file survived the guard"

@case("the disk guard refuses an impossible build and allows a sane one")
def _(tmp):
    try:
        stems_lib._disk_guard(tmp, 10**18, 5)
        assert False, "impossible build not refused"
    except stems_lib.StemsError as e:
        assert "free disk" in str(e)
    stems_lib._disk_guard(tmp, 1000, 5)  # sane: no error

@case("prune_caches covers stems, segments and bundle, keeps the newest per name")
def _(tmp):
    mkproject(tmp, "acme")
    server.create_item("film", project="acme")
    work = server.PROJECTS / "acme" / "output" / "0001-film" / "work"
    for kind, base, n in (("stems", "scene", 4), ("stems", "teaser", 1), ("segments", "scene", 3), ("bundle", "scene", 2)):
        for v in range(1, n + 1):
            d = work / kind / f"{base}.v{v}"; d.mkdir(parents=True, exist_ok=True)
            (d / "f.bin").write_bytes(b"\0" * 1000)
    out = json.loads(server.prune_caches("0001-film", project="acme"))  # default keep=1
    assert out["deleted"] == ["stems/scene.v1", "stems/scene.v2", "stems/scene.v3", "segments/scene.v1", "segments/scene.v2", "bundle/scene.v1"], out
    assert set(out["kept"]) == {"stems/scene.v4", "stems/teaser.v1", "segments/scene.v3", "bundle/scene.v2"}, out
    assert out["freed_bytes"] == 6000, out
    out2 = json.loads(server.prune_caches("0001-film", project="acme"))
    assert out2["deleted"] == [] and out2["freed_bytes"] == 0, out2

@case("prune_caches keep=2 and name narrowing behave as the render auto-prune does")
def _(tmp):
    mkproject(tmp, "acme")
    server.create_item("film", project="acme")
    work = server.PROJECTS / "acme" / "output" / "0001-film" / "work"
    for base, n in (("scene", 4), ("teaser", 3)):
        for v in range(1, n + 1):
            d = work / "stems" / f"{base}.v{v}"; d.mkdir(parents=True)
            (d / "f.bin").write_bytes(b"\0" * 10)
    out = json.loads(server.prune_caches("0001-film", name="scene", keep=2, project="acme"))
    assert out["deleted"] == ["stems/scene.v1", "stems/scene.v2"], out
    assert (work / "stems" / "teaser.v1").is_dir(), "name narrowing leaked into another composition"


if FAILS:
    print(f"\n{len(FAILS)} failing: {', '.join(FAILS)}")
    sys.exit(1)
print("\nall tests pass")
