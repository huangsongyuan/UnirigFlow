import importlib.util
import json
import re
import tomllib
import zipfile
from pathlib import Path

import unirigflow

REPO = Path(__file__).resolve().parents[1]


def _load_check_dist():
    path = REPO / "scripts" / "check_dist.py"
    spec = importlib.util.spec_from_file_location("check_dist", path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_version_matches_pyproject_and_init():
    with (REPO / "pyproject.toml").open("rb") as fh:
        project = tomllib.load(fh)["project"]
    assert project["version"] == unirigflow.__version__
    assert project["license"] == "MIT"
    assert "THIRD_PARTY_NOTICES.md" in project["license-files"]
    urls = project["urls"]
    assert urls["Homepage"] == "https://github.com/huangsongyuan/UnirigFlow"
    assert urls["Repository"] == "https://github.com/huangsongyuan/UnirigFlow"
    assert urls["Issues"].endswith("/issues")
    scripts = project["scripts"]
    assert scripts["unirigflow-mcp"] == "unirigflow.server:main"
    assert scripts["unirigflow-doctor"] == "unirigflow.doctor:main"
    assert "OS Independent" in " ".join(project["classifiers"])


def test_third_party_notices_has_official_disclaimer_and_pinned_versions():
    text = (REPO / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "非官方声明" in text
    assert "不分发声明" in text
    assert "6793c6640ff01c8fb389f3993434124bb43d2933" in text
    assert "36842e2b5947e9e60f89275b83208c8e74071c63" in text
    assert "08ab08cc4b72ff5593870b5d527cf4230323703c" in text
    assert "# Third-Party Notices" in text
    # Guard against the M1 regression where README content overwrote this file.
    assert "## 快速开始" not in text


def test_readme_disclaims_unofficial_status():
    text = (REPO / "README.md").read_text(encoding="utf-8")
    assert "非官方声明" in text.splitlines()[2]
    for link in ("docs/clients.md", "docs/macos-postprocess.md", "docs/releasing.md", "docs/wsl.md"):
        assert link in text


def test_install_ps1_has_wsl_guidance():
    # The file carries a UTF-8 BOM so Windows PowerShell 5.1 reads Chinese text correctly.
    raw = (REPO / "install.ps1").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    for token in (
        "-Distro",
        "-InstallWsl",
        "-Run",
        "-NoWeights",
        "wsl.exe -l -q",
        "wslpath",
        "install.sh",
        "--with-weights",
        "docs/wsl.md",
        "wsl.exe --install",
    ):
        assert token in text, token
    # Backslash is not an escape character in PowerShell strings.
    assert '\\"' not in text


def test_release_workflow_is_configured_for_tag_releases():
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/check_dist.py" in ci
    assert "scripts/verify_install.py" in ci
    release = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert 'tags:' in release and '"v*"' in release
    assert "scripts/check_dist.py" in release
    assert "scripts/verify_install.py" in release
    assert "gh release create" in release
    assert "PUBLISH_TO_PYPI" in release
    assert "pypa/gh-action-pypi-publish" in release
    assert re.search(r"tag.*version", release, re.IGNORECASE)


def test_ci_runs_python_matrix_with_coverage_and_packaging_job():
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"python-version:\s*\[\s*\"3\.11\"\s*,\s*\"3\.12\"\s*,\s*\"3\.13\"\s*\]", ci)
    assert "matrix.python-version" in ci
    assert "--cov=unirigflow" in ci
    assert "--cov-report=term-missing" in ci
    assert "--cov-report=xml" in ci
    assert "actions/upload-artifact@v4" in ci
    assert "name: coverage-xml" in ci
    assert re.search(r"^  package:", ci, re.MULTILINE)
    assert "scripts/verify_install.py" in ci


def test_dev_dependencies_and_coverage_config():
    with (REPO / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    dev = data["project"]["optional-dependencies"]["dev"]
    assert any(dep.startswith("pytest-cov") for dep in dev)
    assert data["tool"]["coverage"]["run"]["source"] == ["unirigflow"]
    assert data["tool"]["coverage"]["run"]["branch"] is True
    assert data["tool"]["coverage"]["report"]["show_missing"] is True
    gitignore = (REPO / ".gitignore").read_text(encoding="utf-8")
    for entry in (".coverage", "coverage.xml", "htmlcov/"):
        assert entry in gitignore


def test_community_files_and_docs_exist():
    for relative in (
        "CONTRIBUTING.md",
        "SECURITY.md",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/ISSUE_TEMPLATE/config.yml",
        "docs/clients.md",
        "docs/macos-postprocess.md",
        "docs/releasing.md",
        "scripts/check_dist.py",
        "scripts/verify_install.py",
    ):
        assert (REPO / relative).is_file(), relative
    security = (REPO / "SECURITY.md").read_text(encoding="utf-8")
    assert "security/advisories/new" in security
    config = (REPO / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text(encoding="utf-8")
    assert "blank_issues_enabled: false" in config


def test_check_dist_flags_forbidden_and_missing_members(tmp_path):
    check_dist = _load_check_dist()
    wheel = tmp_path / "unirigflow-9.9.9-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as zf:
        zf.writestr("unirigflow/server.py", "")
        zf.writestr("unirigflow/model.ckpt", "weights")
        zf.writestr("unirigflow-9.9.9.dist-info/METADATA", "Metadata-Version: 2.1\nName: unirigflow\nVersion: 9.9.9\n")
    errors = check_dist.check_wheel(wheel, expected_version="0.1.0")
    joined = "\n".join(errors)
    assert "forbidden" in joined and "model.ckpt" in joined
    assert "missing" in joined
    assert "version" in joined
    assert check_dist.check_wheel(wheel, expected_version="9.9.9") == [e for e in errors if "version" not in e]


def test_check_dist_accepts_clean_synthetic_wheel(tmp_path):
    check_dist = _load_check_dist()
    wheel = tmp_path / "unirigflow-1.2.3-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as zf:
        for suffix in check_dist.WHEEL_REQUIRED_SUFFIXES:
            zf.writestr(f"unirigflow-1.2.3.dist-info/{suffix}" if suffix.startswith("licenses/") else suffix, "x")
        zf.writestr(
            "unirigflow-1.2.3.dist-info/METADATA",
            "Metadata-Version: 2.1\nName: unirigflow\nVersion: 1.2.3\n",
        )
    assert check_dist.check_wheel(wheel, expected_version="1.2.3") == []


def test_dist_examples_are_valid_json_and_manifest_version_matches():
    manifest = json.loads((REPO / "plugin" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == unirigflow.__version__
