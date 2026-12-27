import pytest

from scripts.release_version import release_tag


def check(ref, version="1.2.3", package="1.2.3", lock="1.2.3", root="1.2.3"):
    return release_tag(version, {"version": package},
                       {"version": lock, "packages": {"": {"version": root}}}, ref)


@pytest.mark.parametrize("ref", ["refs/heads/main", "refs/tags/v1.2.3"])
def test_accepts_main_and_matching_tag(ref):
    assert check(ref) == "v1.2.3"


@pytest.mark.parametrize("ref", ["refs/heads/dev", "refs/tags/v1.2.4", "refs/tags/v1.2.3-rc1"])
def test_rejects_wrong_release_ref(ref):
    with pytest.raises(ValueError):
        check(ref)


@pytest.mark.parametrize("field", ["package", "lock", "root"])
def test_rejects_inconsistent_versions(field):
    with pytest.raises(ValueError):
        check("refs/heads/main", **{field: "1.2.2"})


@pytest.mark.parametrize("version", ["01.0.0", "v1.2.3", "1.2.3-rc1", "1.2.3\ntag=other"])
def test_rejects_invalid_version_even_when_files_agree(version):
    with pytest.raises(ValueError):
        check("refs/heads/main", version, version, version, version)
