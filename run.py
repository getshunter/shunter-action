"""GitHub Action wrapper: argument arrays only; preserve the native runner exit code."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid


def arguments(env):
    runner = Path(env["SHUNTER_HOME"]) / "bin" / ("shunt.exe" if os.name == "nt" else "shunt")
    result = [str(runner), env["SHUNTER_FILE"], "--html-log", env["SHUNTER_HTML_REPORT"], "--ci", "github", "--ci-defer-summary"]
    if env.get("SHUNTER_FLOW"):
        result += ["--flow", env["SHUNTER_FLOW"]]
    for line in env.get("SHUNTER_VARIABLES", "").splitlines():
        if line.strip():
            if "=" not in line or not line.split("=", 1)[0].strip():
                raise ValueError("Flow variables must contain one name=value pair per line")
            result += ["--var", line]
    return result


def artifact_name(env):
    name = env.get("SHUNTER_ARTIFACT_NAME") or "Shunter-" + env.get("GITHUB_JOB", "report") + "-" + uuid.uuid4().hex[:8]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", name):
        raise ValueError("Artifact names must be a simple filename using letters, digits, dots, underscores or hyphens")
    return name if name.endswith(".html") else name + ".html"


def _artifact_stem(env):
    raw = (env.get("SHUNTER_ARTIFACT_NAME") or "").strip()
    if not raw:
        return ""
    name = artifact_name(env)
    return name[:-5] if name.endswith(".html") else name


def project_artifacts_name(env):
    stem = _artifact_stem(env)
    if stem:
        return "Artifacts-" + stem
    run_number = env.get("GITHUB_RUN_NUMBER", "0")
    run_attempt = env.get("GITHUB_RUN_ATTEMPT", "1")
    return f"Artifacts-{run_number}-{run_attempt}-{uuid.uuid4().hex[:8]}"


def test_report_name(env):
    explicit = (env.get("SHUNTER_TEST_REPORT_NAME") or "").strip()
    if explicit:
        if "\n" in explicit or "\r" in explicit:
            raise ValueError("Test report name must be a single line")
        return explicit
    stem = _artifact_stem(env)
    if stem:
        return f"Test results ({stem})"
    return "Test results"


def run_action(env):
    args = arguments(env)
    name = artifact_name(env)
    artifacts_name = project_artifacts_name(env)
    check_name = test_report_name(env)
    # Isolate native outputs so stale report files cannot be uploaded after a
    # pre-execution error. Forward only outputs produced by this invocation.
    staging = Path(tempfile.mkdtemp(prefix="shunter-artifact-", dir=env["RUNNER_TEMP"]))
    outputs = staging / "native-outputs.txt"
    result = subprocess.run(args, env=dict(env, GITHUB_OUTPUT=str(outputs)))
    native = outputs.read_text(encoding="utf-8") if outputs.exists() else ""
    has_artifacts = False
    has_junit = False
    for line in native.splitlines():
        if line.startswith("flow_html="):
            report = Path(line.split("=", 1)[1])
            if report.is_file():
                upload = staging / name
                shutil.copyfile(report, upload)
                native += "flow_upload=" + str(upload) + "\n"
        elif line.startswith("flow_artifacts=") and line.split("=", 1)[1].strip():
            has_artifacts = True
        elif line.startswith("flow_junit_paths=") and line.split("=", 1)[1].strip():
            has_junit = True
    if has_artifacts:
        native += "flow_artifacts_name=" + artifacts_name + "\n"
    if has_junit:
        native += "flow_test_report_name=" + check_name + "\n"
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(native)
    return result.returncode


if __name__ == "__main__":
    try:
        sys.exit(run_action(os.environ))
    except (OSError, ValueError, KeyError) as error:
        print("Shunter action: " + str(error), file=sys.stderr)
        sys.exit(1)
