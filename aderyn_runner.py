
import paths as _paths
import os
import re
import json
import shutil
import subprocess
import tempfile

ADERYN_BIN = _paths.ADERYN_BIN
OZ_CONTRACTS_SRC = _paths.os.path.join(_paths.FOUNDRY_DIR, "lib/openzeppelin-contracts/contracts")
TIMEOUT_SECONDS = 60

FOUNDRY_TOML_MINIMAL = """[profile.default]
src = "src"
out = "out"
libs = ["lib"]
"""


def _setup_temp_project(code: str, tmpdir: str) -> str:
    src_dir = os.path.join(tmpdir, "src")
    os.makedirs(src_dir, exist_ok=True)

    contract_path = os.path.join(src_dir, "Contract.sol")
    with open(contract_path, "w", encoding="utf-8") as f:
        f.write(code)

    oz_dst = os.path.join(tmpdir, "lib", "openzeppelin-contracts", "contracts")
    shutil.copytree(OZ_CONTRACTS_SRC, oz_dst)
    with open(os.path.join(tmpdir, "remappings.txt"), "w", encoding="utf-8") as f:
        f.write("@openzeppelin/contracts/=lib/openzeppelin-contracts/contracts/\n")

    toml_path = os.path.join(tmpdir, "foundry.toml")
    with open(toml_path, "w", encoding="utf-8") as f:
        f.write(FOUNDRY_TOML_MINIMAL)

    return contract_path


def _clean_output(raw_text: str) -> str:
    ansi_pattern = re.compile(r"\x1b\[[0-9;]*m")
    cleaned = ansi_pattern.sub("", raw_text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def run_aderyn(code: str) -> dict:
    tmpdir = tempfile.mkdtemp(prefix="hermes_aderyn_")
    output_json = os.path.join(tmpdir, "report.json")
    try:
        _setup_temp_project(code, tmpdir)

        try:
            result = subprocess.run(
                [ADERYN_BIN, ".", "--src", "src", "--skip-update-check", "-o", output_json],
                cwd=tmpdir,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "summary": "ADERYN FAILED TO RUN: timeout after "
                            f"{TIMEOUT_SECONDS} seconds — confidence lowered",
                "raw_output": "",
                "error": "timeout",
                "returncode": None,
            }
        except FileNotFoundError:
            return {
                "success": False,
                "summary": "ADERYN FAILED TO RUN: Aderyn binary not "
                            "found — confidence lowered",
                "raw_output": "",
                "error": "aderyn_not_found",
                "returncode": None,
            }

        stderr_raw = result.stderr or ""

        if result.returncode != 0:
            cleaned = _clean_output(stderr_raw)
            return {
                "success": False,
                "summary": (
                    "ADERYN FAILED TO RUN: "
                    f"exit code {result.returncode}."
                ),
                "raw_output": cleaned,
                "error": f"exit code {result.returncode}",
                "returncode": result.returncode,
            }

        if not os.path.exists(output_json):
            cleaned_stderr = _clean_output(stderr_raw)
            return {
                "success": False,
                "summary": "ADERYN FAILED TO RUN: report.json was not "
                            f"produced — confidence lowered. Detail: {cleaned_stderr[:200]}",
                "raw_output": cleaned_stderr,
                "error": "no_output_file",
                "returncode": result.returncode,
            }

        with open(output_json, "r", encoding="utf-8") as f:
            raw_json_text = f.read()

        try:
            parsed = json.loads(raw_json_text)
        except (json.JSONDecodeError, ValueError):
            parsed = None

        if parsed is None or not isinstance(parsed, dict):
            return {
                "success": False,
                "summary": "ADERYN FAILED TO RUN: output could not be "
                            "parsed — confidence lowered",
                "raw_output": _clean_output(raw_json_text),
                "error": "parse_failed",
                "returncode": result.returncode,
            }

        required_sections = ("high_issues", "low_issues")
        schema_valid = all(
            isinstance(parsed.get(key), dict)
            and isinstance(parsed[key].get("issues"), list)
            for key in required_sections
        )
        medium = parsed.get("medium_issues")
        if medium is not None:
            schema_valid = (
                schema_valid
                and isinstance(medium, dict)
                and isinstance(medium.get("issues"), list)
            )

        if not schema_valid:
            return {
                "success": False,
                "summary": "ADERYN FAILED: invalid report.json structure.",
                "raw_output": _clean_output(raw_json_text),
                "error": "invalid_json_schema",
                "returncode": result.returncode,
            }

        findings = []
        for severity_key, severity_label in [
            ("high_issues", "high"),
            ("medium_issues", "medium"),
            ("low_issues", "low"),
        ]:
            severity_obj = parsed.get(severity_key, {})
            for item in severity_obj.get("issues", []):
                title = item.get("title", "unknown")
                description = item.get("description", "").strip()
                description = re.sub(r"\s+", " ", description)
                if len(description) > 300:
                    description = description[:300] + "..."
                findings.append((severity_label, title, description))

        if not findings:
            summary = "Aderyn: no significant findings."
        else:
            lines = [f"Aderyn found {len(findings)} findings:"]
            for i, (severity, title, description) in enumerate(findings, start=1):
                lines.append(f"{i}. [{severity}] {title}: {description}")
            summary = "\n".join(lines)

        return {
            "success": True,
            "summary": summary,
            "raw_output": _clean_output(raw_json_text),
            "error": None,
            "returncode": result.returncode,
        }

    except Exception as exc:
        return {
            "success": False,
            "summary": f"ADERYN FAILED TO RUN: {exc} — confidence lowered",
            "raw_output": "",
            "error": str(exc),
            "returncode": None,
        }

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def run(code: str, audit_id: str) -> dict:
    result = run_aderyn(code)
    return result
