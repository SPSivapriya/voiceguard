import json
import subprocess
import tomllib
from pathlib import Path

from scripts import run_docker

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _completed(
    command: list[str],
    *,
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=command,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def test_dependency_manifest_and_lock_pin_python_and_runtime_dependencies() -> None:
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((PROJECT_ROOT / "uv.lock").read_text(encoding="utf-8"))

    assert project["project"]["requires-python"] == "==3.12.10"
    assert project["dependency-groups"]["build"] == ["hatchling==1.33.0"]
    assert all("==" in dependency for dependency in project["project"]["dependencies"])
    assert lock["requires-python"] == "==3.12.10"
    assert run_docker._locked_runtime_dependencies(PROJECT_ROOT)
    forbidden = run_docker._locked_build_and_test_dependencies(PROJECT_ROOT)
    assert {"hatchling", "packaging", "pytest", "ruff", "uv"}.issubset(forbidden)
    for package in lock["package"]:
        if package["source"].get("registry"):
            assert package.get("sdist") or package.get("wheels")


def test_build_and_test_packages_exclude_runtime_dependencies() -> None:
    runtime = set(run_docker._locked_runtime_dependencies(PROJECT_ROOT))
    forbidden = set(run_docker._locked_build_and_test_dependencies(PROJECT_ROOT))

    assert runtime.isdisjoint(forbidden)
    assert {"hatchling", "pytest", "ruff", "uv"}.issubset(forbidden)


def test_docker_run_records_fail_findings_and_copies_report(tmp_path: Path) -> None:
    expected_dependencies = run_docker._locked_runtime_dependencies(PROJECT_ROOT)
    report_body = json.dumps({"summary": {"FAIL": 1, "PASS": 0, "REVIEW": 2}})
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        if command == ["make", "--version"]:
            return _completed(command, stdout="GNU Make 4.4.1\n")
        if command == ["docker", "--version"]:
            return _completed(command, stdout="Docker version 27.1.0, build test")
        if command[:2] == ["docker", "build"]:
            return _completed(command)
        if command[:3] == ["docker", "run", "--rm"]:
            return _completed(
                command,
                stdout=json.dumps({"python": "3.12.10", "packages": expected_dependencies}),
            )
        if command[:2] == ["docker", "create"]:
            return _completed(command, stdout="container-id\n")
        if command[:3] == ["docker", "start", "--attach"]:
            return _completed(command, returncode=2)
        if command[:2] == ["docker", "cp"]:
            Path(command[-1]).write_text(report_body, encoding="utf-8")
            return _completed(command)
        if command[:3] == ["docker", "rm", "--force"]:
            return _completed(command)
        raise AssertionError(f"Unexpected Docker invocation: {command}")

    exit_code = run_docker.run_compliance(
        project_root=PROJECT_ROOT,
        output_directory=tmp_path,
        command_runner=fake_run,
    )

    record = json.loads((tmp_path / "phase11_compliance.json").read_text(encoding="utf-8"))
    assert exit_code == 2
    assert record["build"]["status"] == "success"
    assert record["runtime"]["status"] == "completed_with_fail_findings"
    assert record["runtime"]["report_copied"] is True
    assert record["container_python_version"] == "3.12.10"
    assert record["container_dependencies"] == expected_dependencies
    assert record["container_build_and_test_tools"] == []
    assert record["elapsed_seconds"] >= record["build"]["elapsed_seconds"]
    assert record["make_version"] == "GNU Make 4.4.1"
    assert "--no-cache" in commands[2]
    assert "--pull" in commands[2]
    assert (tmp_path / "phase11_audit_report.json").read_text(encoding="utf-8") == report_body


def test_missing_docker_is_recorded_as_unverified_not_success(tmp_path: Path) -> None:
    def missing_docker(_command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("docker")

    exit_code = run_docker.run_compliance(
        project_root=PROJECT_ROOT,
        output_directory=tmp_path,
        command_runner=missing_docker,
    )
    record = json.loads((tmp_path / "phase11_compliance.json").read_text(encoding="utf-8"))

    assert exit_code == 127
    assert record["build"]["status"] == "blocked_docker_unavailable"
    assert record["runtime"]["status"] == "not_run"
    assert record["exit_code"] == 127
    assert record["container_build_and_test_tools"] is None
    assert record["elapsed_seconds"] >= 0


def test_image_is_digest_pinned_non_root_and_uses_locked_build_dependencies() -> None:
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert (
        "python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db"
        in dockerfile
    )
    assert "uv sync --locked --no-default-groups --group build --no-install-project" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert "COPY --from=build" in dockerfile
    assert "COPY --from=frontend-build" in dockerfile
    assert "pip install" not in dockerfile.split(" AS runtime", maxsplit=1)[1]
    assert "ollama pull" not in dockerfile.lower()


def test_resolve_project_root_supports_cwd_fallback_in_wheel_installs(
    tmp_path: Path, monkeypatch
) -> None:
    from voiceguard.paths import resolve_project_root

    fake_wheel_file = (
        tmp_path
        / ".venv"
        / "lib"
        / "python3.12"
        / "site-packages"
        / "voiceguard"
        / "api"
        / "app.py"
    )
    fake_wheel_file.parent.mkdir(parents=True)
    fake_wheel_file.write_text("", encoding="utf-8")
    (tmp_path / "data" / "policies").mkdir(parents=True)

    monkeypatch.delenv("VOICEGUARD_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    assert resolve_project_root(fake_wheel_file) == tmp_path.resolve()
