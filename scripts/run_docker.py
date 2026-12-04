"""Cold-build the VoiceGuard image, run the sample, and record execution evidence."""

import json
import platform
import re
import subprocess
import time
import tomllib
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
IMAGE = "voiceguard:phase11"
BASE_IMAGE = (
    "python:3.12.10-slim-bookworm@sha256:"
    "fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db"
)
REQUIRED_PYTHON = "3.12.10"
REPORT_RELATIVE_PATH = Path("data") / "generated" / "phase11_audit_report.json"
METADATA_RELATIVE_PATH = Path("data") / "generated" / "phase11_compliance.json"
RUN_VERSION_PROBE = (
    "import importlib.metadata as m,json,platform;"
    "print(json.dumps({'python':platform.python_version(),"
    "'packages':{d.metadata['Name'].lower().replace('_','-'):d.version "
    "for d in m.distributions() if d.metadata.get('Name')}}))"
)
CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


def _canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _locked_runtime_dependencies(project_root: Path) -> dict[str, str]:
    lock_data = tomllib.loads((project_root / "uv.lock").read_text(encoding="utf-8"))
    packages = {_canonical_name(item["name"]): item for item in lock_data["package"]}
    pending = [_canonical_name(item["name"]) for item in packages["voiceguard"]["dependencies"]]
    resolved: dict[str, str] = {}
    while pending:
        name = pending.pop()
        if name in resolved:
            continue
        package = packages[name]
        resolved[name] = package["version"]
        pending.extend(
            _canonical_name(dependency["name"]) for dependency in package.get("dependencies", [])
        )
    return dict(sorted(resolved.items()))


def _locked_build_and_test_dependencies(project_root: Path) -> list[str]:
    lock_data = tomllib.loads((project_root / "uv.lock").read_text(encoding="utf-8"))
    packages = {_canonical_name(item["name"]): item for item in lock_data["package"]}
    groups = packages["voiceguard"].get("dev-dependencies", {})
    pending = [
        _canonical_name(dependency["name"])
        for group in ("build", "dev")
        for dependency in groups.get(group, [])
    ]
    resolved: set[str] = set()
    while pending:
        name = pending.pop()
        if name in resolved:
            continue
        resolved.add(name)
        pending.extend(
            _canonical_name(dependency["name"])
            for dependency in packages[name].get("dependencies", [])
        )
    resolved.difference_update(_locked_runtime_dependencies(project_root))
    resolved.add("uv")
    return sorted(resolved)


def _invoke(
    runner: CommandRunner,
    command: Sequence[str],
    *,
    cwd: Path,
    capture_output: bool = False,
) -> subprocess.CompletedProcess[str]:
    return runner(
        list(command),
        cwd=cwd,
        check=False,
        text=True,
        capture_output=capture_output,
    )


def _write_record(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def run_compliance(
    *,
    project_root: Path = PROJECT_ROOT,
    output_directory: Path | None = None,
    command_runner: CommandRunner = subprocess.run,
) -> int:
    """Run a no-cache image build and capture measured runtime/build metadata."""
    project_root = project_root.resolve()
    generated = output_directory or project_root / "data" / "generated"
    generated.mkdir(parents=True, exist_ok=True)
    report_path = generated / REPORT_RELATIVE_PATH.name
    metadata_path = generated / METADATA_RELATIVE_PATH.name

    started = time.perf_counter()
    record: dict[str, Any] = {
        "schema": "voiceguard.phase11-execution.v1",
        "started_at": datetime.now(UTC).isoformat(),
        "host_python_version": platform.python_version(),
        "make_version": None,
        "build_tool_uv_version": "0.13.12",
        "container_python_version": None,
        "docker_version": None,
        "base_image": BASE_IMAGE,
        "image": IMAGE,
        "target_platform": "linux/amd64",
        "locked_runtime_dependencies": _locked_runtime_dependencies(project_root),
        "forbidden_runtime_packages": _locked_build_and_test_dependencies(project_root),
        "container_dependencies": None,
        "container_build_and_test_tools": None,
        "build": {"status": "not_run", "exit_code": None, "elapsed_seconds": None},
        "runtime": {
            "status": "not_run",
            "exit_code": None,
            "report_copied": False,
            "elapsed_seconds": None,
        },
        "elapsed_seconds": None,
        "exit_code": None,
        "report_path": str(report_path),
    }

    if record["host_python_version"] != REQUIRED_PYTHON:
        record["build"]["status"] = "blocked_wrong_python"
        return _finish(record, 1, started, metadata_path)

    try:
        make_version = _invoke(
            command_runner,
            ["make", "--version"],
            cwd=project_root,
            capture_output=True,
        )
    except FileNotFoundError:
        make_version = None
    if make_version is not None and make_version.returncode == 0:
        record["make_version"] = make_version.stdout.splitlines()[0]

    try:
        docker_version = _invoke(
            command_runner,
            ["docker", "--version"],
            cwd=project_root,
            capture_output=True,
        )
    except FileNotFoundError:
        record["build"]["status"] = "blocked_docker_unavailable"
        return _finish(record, 127, started, metadata_path)
    if docker_version.returncode != 0:
        record["build"]["status"] = "blocked_docker_unavailable"
        record["docker_version_error"] = (docker_version.stderr or "").strip()
        return _finish(record, docker_version.returncode or 1, started, metadata_path)
    record["docker_version"] = docker_version.stdout.strip()
    if report_path.exists():
        report_path.unlink()

    build_started = time.perf_counter()
    try:
        build = _invoke(
            command_runner,
            [
                "docker",
                "build",
                "--platform=linux/amd64",
                "--pull",
                "--no-cache",
                "--tag",
                IMAGE,
                str(project_root),
            ],
            cwd=project_root,
        )
    except FileNotFoundError:
        record["build"]["status"] = "failed_docker_unavailable"
        return _finish(record, 127, started, metadata_path)
    record["build"] = {
        "status": "success" if build.returncode == 0 else "failed",
        "exit_code": build.returncode,
        "elapsed_seconds": round(time.perf_counter() - build_started, 4),
    }
    if build.returncode != 0:
        return _finish(record, build.returncode, started, metadata_path)

    try:
        probe = _invoke(
            command_runner,
            ["docker", "run", "--rm", IMAGE, "python", "-c", RUN_VERSION_PROBE],
            cwd=project_root,
            capture_output=True,
        )
    except FileNotFoundError:
        record["runtime"]["status"] = "failed_docker_unavailable"
        record["runtime"]["exit_code"] = 127
        return _finish(record, 127, started, metadata_path)
    if probe.returncode != 0:
        record["runtime"]["status"] = "failed_environment_probe"
        record["runtime"]["exit_code"] = probe.returncode
        return _finish(record, probe.returncode, started, metadata_path)
    try:
        environment = json.loads(probe.stdout)
    except json.JSONDecodeError:
        record["runtime"]["status"] = "failed_environment_probe_output"
        record["runtime"]["exit_code"] = 1
        return _finish(record, 1, started, metadata_path)
    record["container_python_version"] = environment["python"]
    installed = environment["packages"]
    expected = record["locked_runtime_dependencies"]
    record["container_dependencies"] = {name: installed.get(name) for name in expected}
    record["container_build_and_test_tools"] = sorted(
        name for name in record["forbidden_runtime_packages"] if name in installed
    )
    if (
        record["container_python_version"] != REQUIRED_PYTHON
        or record["container_dependencies"] != expected
        or record["container_build_and_test_tools"]
    ):
        record["runtime"]["status"] = "failed_environment_mismatch"
        record["runtime"]["exit_code"] = 1
        return _finish(record, 1, started, metadata_path)

    runtime_started = time.perf_counter()
    container_id: str | None = None
    result_code = 1
    try:
        created = _invoke(
            command_runner,
            ["docker", "create", IMAGE],
            cwd=project_root,
            capture_output=True,
        )
        if created.returncode != 0 or not created.stdout.strip():
            record["runtime"]["status"] = "failed_container_create"
            record["runtime"]["exit_code"] = created.returncode or 1
            result_code = int(record["runtime"]["exit_code"])
        else:
            container_id = created.stdout.strip()
            execution = _invoke(
                command_runner,
                ["docker", "start", "--attach", container_id],
                cwd=project_root,
            )
            result_code = execution.returncode
            record["runtime"]["exit_code"] = result_code
            if result_code == 0:
                record["runtime"]["status"] = "completed"
            elif result_code == 2:
                record["runtime"]["status"] = "completed_with_fail_findings"
            elif result_code == 3:
                record["runtime"]["status"] = "completed_with_review"
            else:
                record["runtime"]["status"] = "failed"

            copied = _invoke(
                command_runner,
                [
                    "docker",
                    "cp",
                    f"{container_id}:/app/{REPORT_RELATIVE_PATH.as_posix()}",
                    str(report_path),
                ],
                cwd=project_root,
            )
            record["runtime"]["report_copied"] = copied.returncode == 0 and report_path.is_file()
            if not record["runtime"]["report_copied"]:
                record["runtime"]["status"] = "failed_report_copy"
                record["runtime"]["exit_code"] = copied.returncode or 1
                result_code = int(record["runtime"]["exit_code"])
    except OSError as error:
        record["runtime"]["status"] = "failed_docker_command"
        record["runtime"]["error"] = type(error).__name__
        record["runtime"]["exit_code"] = 1
        result_code = 1
    finally:
        if container_id is not None:
            try:
                removed = _invoke(
                    command_runner,
                    ["docker", "rm", "--force", container_id],
                    cwd=project_root,
                    capture_output=True,
                )
                record["container_cleanup"] = {
                    "status": "success" if removed.returncode == 0 else "failed",
                    "exit_code": removed.returncode,
                }
                if removed.returncode != 0 and result_code == 0:
                    result_code = 1
            except OSError as error:
                record["container_cleanup"] = {
                    "status": "failed",
                    "error": type(error).__name__,
                }
                if result_code == 0:
                    result_code = 1
        record["runtime"]["elapsed_seconds"] = round(time.perf_counter() - runtime_started, 4)

    return _finish(record, result_code, started, metadata_path)


def _finish(
    record: dict[str, Any],
    exit_code: int,
    started: float,
    metadata_path: Path,
) -> int:
    record["elapsed_seconds"] = round(time.perf_counter() - started, 4)
    record["exit_code"] = exit_code
    _write_record(metadata_path, record)
    print(json.dumps(record, ensure_ascii=False, sort_keys=True))
    return exit_code


def main() -> int:
    return run_compliance()


if __name__ == "__main__":
    raise SystemExit(main())
