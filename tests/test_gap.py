"""Tests for finding the Intel gap."""

import json
from collections.abc import Sequence

import pytest

from bottles.__main__ import main
from bottles.gap import (
    bottle_filename,
    dependencies,
    find_gap,
    load,
    selection,
    waves,
)

ARM = ("arm64_tahoe", "arm64_sequoia", "arm64_linux", "x86_64_linux")


def formula(
    name: str,
    tags: Sequence[str] = ARM,
    version: str = "1.0",
    revision: int = 0,
    **extra,
) -> dict:
    """Build a `formula.json` entry with just the fields `gap` reads.

    Args:
        name: The formula name.
        tags: The bottle tags for the formula.
        version: The formula version.
        revision: The formula revision.
        extra: Extra fields to include in the formula.

    Returns:
        A dictionary representing the formula.
    """
    return {
        "name": name,
        "versions": {"stable": version},
        "revision": revision,
        "disabled": False,
        "requirements": [],
        "dependencies": [],
        "build_dependencies": [],
        "test_dependencies": [],
        "bottle": {"stable": {"files": {t: {} for t in tags}}},
    } | extra


FORMULAE = load(
    [
        formula("intel", [*ARM, "sonoma"]),
        formula("all", ["all"]),
        formula("arm-only"),
        formula("no-bottle", [], bottle={}),
        formula("disabled", disabled=True),
        formula("needs-arm", requirements=[{"name": "arch", "version": "arm64"}]),
        formula("needs-linux", ["x86_64_linux"], requirements=[{"name": "linux"}]),
        formula("needs-tahoe", requirements=[{"name": "macos", "version": "26"}]),
        formula(
            "max-sonoma", requirements=[{"name": "maximum_macos", "version": "14"}]
        ),
        formula("needs-sequoia", requirements=[{"name": "macos", "version": "15"}]),
        formula("indexed", version="2.0", revision=1),
        formula("bumped", version="2.1"),
        formula("revised", revision=1),
        formula("skipped", version="3.0", revision=2),
        formula("failed-once"),
    ]
)

INDEX = {
    "bottles": {
        "indexed": {"version": "2.0", "revision": 1},
        "bumped": {"version": "2.0", "revision": 0},
        "revised": {"version": "1.0", "revision": 0},
    }
}

STATE = {"skipped@3.0_2": {"failures": 3}, "failed-once@1.0": {"failures": 1}}


def test_gap() -> None:
    """Test that `find_gap` finds only the formulae that need an Intel bottle."""
    assert find_gap(FORMULAE, FORMULAE, INDEX, STATE) == [
        "arm-only",
        "bumped",
        "failed-once",
        "needs-sequoia",
        "no-bottle",
        "revised",
    ]


def test_empty_index_and_state() -> None:
    """Test that before the first publish, every buildable gap formula is in the gap."""
    assert find_gap(FORMULAE, ["indexed", "skipped", "intel"], {}, {}) == [
        "indexed",
        "skipped",
    ]


def test_chain_builds_the_leaf_first() -> None:
    """Test that `a→b→c`, all in the gap, gives wave `[c]` with `a` and `b` blocked."""
    formulae = {
        "a": formula("a", dependencies=["b"]),
        "b": formula("b", build_dependencies=["c"]),
        "c": formula("c"),
    }
    assert waves(formulae, ["a"], {}, {}) == (["c"], ["a", "b"])


def test_test_dependencies_of_unpublished_formulae_are_built() -> None:
    """Test that a build's test dependency is built first; a poured bottle's isn't needed."""
    formulae = {
        "a": formula("a", dependencies=["intel"], test_dependencies=["t"]),
        "intel": formula("intel", ["sonoma"], test_dependencies=["unneeded"]),
        "t": formula("t"),
        "unneeded": formula("unneeded"),
    }
    assert waves(formulae, ["a"], {}, {}) == (["t"], ["a"])


def test_published_dependencies_dont_block() -> None:
    """Test that a dependency with an official bottle, or with a bottle at its current version, is poured."""
    formulae = {
        "a": formula("a", dependencies=["intel"], build_dependencies=["ours"]),
        "intel": formula("intel", ["sonoma"]),
        "ours": formula("ours"),
    }
    index = {"bottles": {"ours": {"version": "1.0", "revision": 0}}}
    assert waves(formulae, ["a"], index, {}) == (["a"], [])


def test_poured_bottle_needs_its_runtime_dependencies_only() -> None:
    """Test that a poured bottle's unpublished runtime dependency blocks."""
    formulae = {
        "a": formula("a", dependencies=["intel"]),
        "intel": formula(
            "intel", ["sonoma"], dependencies=["runtime"], build_dependencies=["build"]
        ),
        "runtime": formula("runtime"),
        "build": formula("build"),
    }
    assert waves(formulae, ["a"], {}, {}) == (["runtime"], ["a"])


def test_unbuildable_dependency_blocks() -> None:
    """Test that a dependency that can't be built leaves its dependents blocked."""
    formulae = {
        "a": formula("a", dependencies=["skipped"]),
        "skipped": formula("skipped"),
    }
    state = {"skipped@1.0": {"failures": 3}}
    assert waves(formulae, ["a"], {}, state) == ([], ["a"])


def test_unbuildable_formulas_dependencies_arent_built() -> None:
    """Test that an arm64-only formula's dependencies aren't built, and its dependents block."""
    formulae = {
        "a": formula("a", dependencies=["vm"]),
        "vm": formula(
            "vm",
            requirements=[{"name": "arch", "version": "arm64"}],
            dependencies=["firmware"],
        ),
        "firmware": formula("firmware"),
    }
    assert waves(formulae, ["a"], {}, {}) == ([], ["a"])


def test_load_applies_sequoia_variation() -> None:
    """Test that Intel Sequoia's `variations` replace the top-level fields."""
    f = formula("a", dependencies=["x"])
    f["variations"] = {
        "sequoia": {"dependencies": ["y"]},
        "x86_64_linux": {"dependencies": ["z"]},
    }
    assert load([f])["a"]["dependencies"] == ["y"]


def test_our_dependencies_install_in_order() -> None:
    """Test that bottles come after their own dependencies; official bottles are left to brew."""
    formulae = {
        "a": formula("a", ARM, dependencies=["intel", "x"], build_dependencies=["y"]),
        "intel": formula("intel", ["sonoma"]),
        "x": formula("x", ARM, dependencies=["y"], build_dependencies=["unneeded"]),
        "y": formula("y", ARM),
        "unneeded": formula("unneeded", ARM),
    }
    row = {"version": "1.0", "revision": 0}
    index = {"bottles": {"x": row, "y": row, "unneeded": row}}
    assert dependencies(formulae, "a", index) == ["y", "x"]


def test_our_dependencies_refuses_unpublished() -> None:
    """Test that a missing or stale row fails instead of building or pouring the wrong version."""
    formulae = {
        "a": formula("a", ARM, dependencies=["x", "y"]),
        "x": formula("x", ARM),
        "y": formula("y", ARM, version="2.0"),
    }
    index = {"bottles": {"y": {"version": "1.0", "revision": 0}}}
    with pytest.raises(ValueError, match="a needs unpublished bottles: x y"):
        dependencies(formulae, "a", index)


def test_deps_writes_the_core_commit(tmp_path, monkeypatch, capsys) -> None:
    """Test that `deps` lists our bottles and writes the core commit they were planned from."""
    row = {"version": "1.0", "revision": 0, "rebuild": 0, "image": "t", "sha256": "abc"}
    (tmp_path / "index.json").write_text(json.dumps({"bottles": {"t": row}}))
    api = [
        formula("a", test_dependencies=["t"], tap_git_head="c0ffee"),
        formula("t", tap_git_head="c0ffee"),
    ]
    monkeypatch.setattr("bottles.gap.fetch_json", lambda url, missing=None: api)

    head = tmp_path / "head.txt"
    main(["deps", "a", "--pages", str(tmp_path), "--core-head", str(head)])

    assert capsys.readouterr().out == "t abc t--1.0.sequoia.bottle.tar.gz\n"
    assert head.read_text() == "c0ffee\n"


def test_bottle_filename() -> None:
    """Test that revision and rebuild appear as `brew bottle` writes them."""
    row = {"version": "1.0", "revision": 0, "rebuild": 0}
    assert bottle_filename("go", row) == "go--1.0.sequoia.bottle.tar.gz"
    row = {"version": "3.13.1", "revision": 2, "rebuild": 1}
    assert (
        bottle_filename("python@3.13", row)
        == "python@3.13--3.13.1_2.sequoia.bottle.1.tar.gz"
    )


def test_claims_leave_live_runs_alone(tmp_path, monkeypatch, capsys) -> None:
    """Test that a live run's claim is left out and kept, a finished run's is retaken."""
    (tmp_path / "extra.txt").write_text("busy dead new")
    (tmp_path / "claims.json").write_text('{"busy": 1, "dead": 2}')
    (tmp_path / "exclude.txt").write_text("")
    api = [formula("busy"), formula("dead"), formula("new")]
    monkeypatch.setattr(
        "bottles.gap.fetch_json",
        lambda url, missing=None: {"items": []} if "analytics" in url else api,
    )

    main(
        ["gap", "--extra", str(tmp_path / "extra.txt"), "--pages", str(tmp_path)]
        + ["--exclude", str(tmp_path / "exclude.txt")]
        + ["--claim", "9", "--live", "1", "9"]
    )

    plan = json.loads(capsys.readouterr().out)
    assert [leg["name"] for leg in plan["matrix"]["include"]] == ["dead", "new"]
    assert plan["building"] == ["busy"]
    assert json.loads((tmp_path / "claims.json").read_text()) == {
        "busy": 1,
        "dead": 9,
        "new": 9,
    }


def test_excluded_formula_blocks_and_isnt_built(tmp_path, monkeypatch, capsys) -> None:
    """Test that an excluded formula isn't planned, nor its dependencies, and its dependents block."""
    (tmp_path / "extra.txt").write_text("app other")
    (tmp_path / "exclude.txt").write_text("lib\ngone\n")
    api = [
        formula("app", dependencies=["lib"]),
        formula("lib", dependencies=["sub"]),
        formula("sub"),
        formula("other"),
    ]
    monkeypatch.setattr(
        "bottles.gap.fetch_json",
        lambda url, missing=None: {"items": []} if "analytics" in url else api,
    )

    main(
        ["gap", "--pages", str(tmp_path)]
        + ["--extra", str(tmp_path / "extra.txt")]
        + ["--exclude", str(tmp_path / "exclude.txt")]
    )

    out, err = capsys.readouterr()
    plan = json.loads(out)
    assert "gone" in err
    assert [leg["name"] for leg in plan["matrix"]["include"]] == ["other"]
    assert plan["blocked"] == ["app"]


def test_selection(monkeypatch) -> None:
    """Test that both rankings' top core formulae are picked, by rank, plus the extras."""

    def ranking(*names: str) -> dict:
        return {"items": [{"number": i, "formula": n} for i, n in enumerate(names, 1)]}

    analytics = {
        "install-on-request": ranking("hashicorp/tap/terraform", "gh", "node", "low"),
        "install": ranking("openssl@3", "gh", "low"),
    }
    analytics["install"]["items"].reverse()  # ranked by `number`, not file order
    monkeypatch.setattr(
        "bottles.gap.fetch_json",
        lambda url, missing=None: analytics[url.split("/")[-2]],
    )
    monkeypatch.setattr("bottles.gap.TOP", 2)
    formulae = {n: {} for n in ("gh", "node", "low", "openssl@3", "rust")}

    assert selection(formulae, ["rust"]) == {"gh", "node", "openssl@3", "rust"}
