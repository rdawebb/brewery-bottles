"""Tests for Homebrew's GHCR naming and image index."""

import json

from bottles.ghcr import (
    annotations,
    image_index,
    image_name,
    image_tag,
    truncate_license,
)

KRB5 = (
    "BSD-2-Clause AND BSD-2-Clause-first-lines AND BSD-3-Clause AND BSD-4-Clause AND "
    "Brian-Gladman-2-Clause AND CMU-Mach-nodoc AND FSFULLRWD AND HPND AND HPND-export2-US AND "
    "HPND-export-US AND HPND-export-US-acknowledgement AND HPND-export-US-modify AND ISC AND "
    "MIT AND MIT-CMU AND OLDAP-2.8 AND OpenVision AND (BSD-2-Clause OR GPL-2.0-or-later)"
)


def test_truncate_license() -> None:
    """Test that an over-long licence keeps whole AND parts, and an OR one can't be shortened."""
    assert truncate_license("MIT") == "MIT"

    short = truncate_license(KRB5)
    assert len(short) <= 255
    assert short.endswith(" AND LicenseRef-Homebrew-truncated")
    assert KRB5.startswith(
        short.removesuffix(" AND LicenseRef-Homebrew-truncated") + " AND "
    )

    assert truncate_license(KRB5, 339) == KRB5.rsplit(" AND (", 1)[0] + (
        " AND LicenseRef-Homebrew-truncated"
    )

    assert (
        truncate_license(" OR ".join(["MIT"] * 90))
        == "LicenseRef-Homebrew-cannot-represent"
    )


def test_names_match_homebrew() -> None:
    """Test that the image name and tag are constructed correctly."""
    assert image_name("python@3.13") == "python/3.13"
    assert image_name("libxml++") == "libxmlxx"
    assert image_tag("1.0_1", 0) == "1.0_1"
    assert image_tag("1.0_1", 2) == "1.0_1-2"


def test_image_index() -> None:
    """Test that the image index is constructed correctly."""
    tab = {"arch": "x86_64", "built_on": {"os_version": "macOS 15.7"}}
    formula = {"name": "go", "pkg_version": "1.27.4", "license": None}
    entry = {
        "formula": formula,
        "bottle": {"rebuild": 1, "tags": {"sequoia": {"sha256": "abc", "tab": tab}}},
    }
    manifest = {"mediaType": "m", "digest": "sha256:def", "size": 9}
    notes = annotations(formula, "https://go.dev/src.tar.gz")
    index = image_index(entry, manifest, notes)

    assert "org.opencontainers.image.licenses" not in notes
    assert index["annotations"] == notes
    [m] = index["manifests"]
    assert m["digest"] == "sha256:def"
    assert m["platform"]["os.version"] == "macOS 15.7"
    assert m["annotations"]["org.opencontainers.image.ref.name"] == "1.27.4.sequoia.1"
    assert m["annotations"]["sh.brew.bottle.digest"] == "abc"
    assert json.loads(m["annotations"]["sh.brew.tab"]) == tab
