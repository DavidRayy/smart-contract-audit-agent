
import paths as _paths
import os
import re
import json
import shutil
import subprocess
import tempfile

_TOOLS_BIN_DIR = os.path.dirname(_paths.SLITHER_BIN)

SLITHER_BIN = _paths.SLITHER_BIN
OZ_CONTRACTS_DIR = _paths.os.path.join(_paths.FOUNDRY_DIR, "lib/openzeppelin-contracts/contracts/")
OZ_REMAP = "@openzeppelin/contracts/=" + OZ_CONTRACTS_DIR
TIMEOUT_SECONDS = 60


def _write_temp_contract(code: str, tmpdir: str) -> str:
    filepath = os.path.join(tmpdir, "Contract.sol")
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(code)
    return filepath


def _clean_output(raw_text: str) -> str:
    ansi_pattern = re.compile(r"\x1b\[[0-9;]*m")
    cleaned = ansi_pattern.sub("", raw_text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def run_slither(code: str) -> dict:
    tmpdir = tempfile.mkdtemp(prefix="hermes_slither_")
    try:
        contract_path = _write_temp_contract(code, tmpdir)

        try:
            _env = os.environ.copy()
            _env["PATH"] = _TOOLS_BIN_DIR + os.pathsep + _env.get("PATH", "")
            result = subprocess.run(
                [SLITHER_BIN, contract_path, "--solc-remaps", OZ_REMAP, "--fail-none", "--json", "-"],
                cwd=tmpdir,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
                env=_env,
            )
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "summary": "STATIC ANALYSIS FAILED TO RUN: timeout after "
                            f"{TIMEOUT_SECONDS} seconds — confidence lowered",
                "raw_output": "",
                "error": "timeout",
                "returncode": None,
            }
        except FileNotFoundError:
            return {
                "success": False,
                "summary": "STATIC ANALYSIS FAILED TO RUN: Slither binary not "
                            "found — confidence lowered",
                "raw_output": "",
                "error": "slither_not_found",
                "returncode": None,
            }

        stdout_raw = result.stdout or ""
        stderr_raw = result.stderr or ""

        parsed = None
        try:
            parsed = json.loads(stdout_raw)
        except (json.JSONDecodeError, ValueError):
            parsed = None

        if parsed is not None and isinstance(parsed, dict):
            success_flag = parsed.get("success", False)

            if result.returncode != 0 or success_flag is not True:
                reason = (
                    f"exit code {result.returncode}"
                    if result.returncode != 0
                    else "JSON success is not true"
                )
                return {
                    "success": False,
                    "summary": (
                        "STATIC ANALYSIS FAILED TO RUN: "
                        f"Slither did not confirm success ({reason})."
                    ),
                    "raw_output": _clean_output(stdout_raw + "\n" + stderr_raw),
                    "error": reason,
                    "returncode": result.returncode,
                }

            results_obj = parsed.get("results")
            if (
                not isinstance(results_obj, dict)
                or not isinstance(results_obj.get("detectors"), list)
            ):
                return {
                    "success": False,
                    "summary": "STATIC ANALYSIS FAILED: invalid Slither JSON structure.",
                    "raw_output": _clean_output(stdout_raw + "\n" + stderr_raw),
                    "error": "invalid_json_schema",
                    "returncode": result.returncode,
                }
            detectors = results_obj["detectors"]

            if not detectors:
                summary = "Slither: no significant findings."
            else:
                lines = [f"Slither found {len(detectors)} findings:"]
                for i, det in enumerate(detectors, start=1):
                    check = det.get("check", "unknown")
                    impact = det.get("impact", "unknown")
                    confidence = det.get("confidence", "unknown")
                    description = det.get("description", "").strip()
                    description = re.sub(r"\s+", " ", description)
                    if len(description) > 300:
                        description = description[:300] + "..."
                    lines.append(
                        f"{i}. [{impact}/{confidence}] {check}: {description}"
                    )
                summary = "\n".join(lines)

            return {
                "success": True,
                "summary": summary,
                "raw_output": _clean_output(stdout_raw),
                "error": None,
                "returncode": result.returncode,
            }

        cleaned_stderr = _clean_output(stderr_raw)
        if cleaned_stderr:
            return {
                "success": False,
                "summary": "STATIC ANALYSIS FAILED TO RUN: Slither output could not "
                            "be parsed — confidence lowered. "
                            f"Detail: {cleaned_stderr[:200]}",
                "raw_output": cleaned_stderr,
                "error": "parse_failed",
                "returncode": result.returncode,
            }

        return {
            "success": False,
            "summary": "STATIC ANALYSIS FAILED TO RUN: unknown reason — "
                        "confidence lowered",
            "raw_output": _clean_output(stdout_raw + stderr_raw),
            "error": "unknown",
            "returncode": result.returncode,
        }

    except Exception as exc:
        return {
            "success": False,
            "summary": f"STATIC ANALYSIS FAILED TO RUN: {exc} — confidence lowered",
            "raw_output": "",
            "error": str(exc),
            "returncode": None,
        }

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

def run(code: str, audit_id: str) -> dict:
    result = run_slither(code)
    return result
