
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone

SCHEMA_VERSION = 1
TOOLS = ("slither", "aderyn")


def code_sha256(code):
    return hashlib.sha256((code or "").encode("utf-8")).hexdigest()


def runner_sha256(tool):
    if tool not in TOOLS:
        raise ValueError("Unknown static analysis tool: " + str(tool))

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        tool + "_runner.py")
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _valid_success_summary(tool, summary):
    if not isinstance(summary, str):
        return False
    prefixes = {
        "slither": ("Slither:", "Slither found "),
        "aderyn": ("Aderyn:", "Aderyn found "),
    }
    return summary.strip().startswith(prefixes[tool])


def _not_run(reason):
    return {
        "status": "NOT_RUN",
        "summary": "",
        "error": reason,
        "returncode": None,
        "code_sha256": None,
        "runner_sha256": None,
        "executed_at": None,
    }


def _fresh_state(code, reason):
    digest = code_sha256(code)
    tools = {}
    for tool in TOOLS:
        item = _not_run(reason)
        item["code_sha256"] = digest
        tools[tool] = item

    return {
        "schema_version": SCHEMA_VERSION,
        "code_sha256": digest,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "tools": tools,
    }


def load_status(audit_dir, code):
    digest = code_sha256(code)
    path = os.path.join(audit_dir, "static_analysis_status.json")

    if not os.path.isfile(path):
        return _fresh_state(code, "No verified execution manifest.")

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, TypeError):
        return _fresh_state(code, "Manifest is corrupt or unreadable.")

    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        return _fresh_state(code, "Unknown manifest version.")

    if data.get("code_sha256") != digest:
        return _fresh_state(code, "Code changed; old analysis results are outdated.")

    stored_tools = data.get("tools")
    if not isinstance(stored_tools, dict):
        return _fresh_state(code, "Invalid manifest structure.")

    normalized = _fresh_state(code, None)

    for tool in TOOLS:
        old = stored_tools.get(tool)
        if not isinstance(old, dict):
            normalized["tools"][tool] = _not_run("Tool data not found.")
            continue

        status = old.get("status")
        summary = old.get("summary")
        expected_runner = runner_sha256(tool)

        if old.get("code_sha256") != digest:
            normalized["tools"][tool] = _not_run("Code hash does not match.")
            continue

        if old.get("runner_sha256") != expected_runner or not expected_runner:
            normalized["tools"][tool] = _not_run(
                "Runner changed or fingerprint unavailable."
            )
            continue

        if status == "SUCCESS":
            if (
                old.get("returncode") != 0
                or not _valid_success_summary(tool, summary)
                or not old.get("executed_at")
            ):
                normalized["tools"][tool] = _not_run(
                    "Proof of success is incomplete."
                )
                continue

        elif status == "FAILED":
            if not isinstance(summary, str) or not summary.strip():
                normalized["tools"][tool] = _not_run(
                    "Failure summary unavailable."
                )
                continue
        else:
            normalized["tools"][tool] = _not_run(
                old.get("error") or "No successful execution yet."
            )
            continue

        normalized["tools"][tool] = {
            "status": status,
            "summary": summary,
            "error": old.get("error"),
            "returncode": old.get("returncode"),
            "code_sha256": digest,
            "runner_sha256": expected_runner,
            "executed_at": old.get("executed_at"),
        }

    normalized["updated_at"] = data.get("updated_at")
    return normalized


def record_result(audit_dir, code, tool, result):
    if tool not in TOOLS:
        raise ValueError("Unknown static analysis tool: " + str(tool))

    if not isinstance(result, dict):
        result = {
            "success": False,
            "summary": "Runner returned an invalid result type.",
            "error": "invalid_result_type",
            "returncode": None,
        }

    summary = result.get("summary")
    returncode = result.get("returncode")
    error = result.get("error")

    fingerprint = runner_sha256(tool)
    success = (
        result.get("success") is True
        and returncode == 0
        and _valid_success_summary(tool, summary)
        and error is None
        and fingerprint is not None
    )

    if success:
        status = "SUCCESS"
    else:
        status = "FAILED"
        if not error:
            if returncode != 0:
                error = "returncode is not 0"
            elif fingerprint is None:
                error = "runner fingerprint unavailable"
            else:
                error = "runner result does not meet success criteria"
        if not isinstance(summary, str) or not summary.strip():
            summary = "STATIC ANALYSIS FAILED: result summary unavailable."

    state = load_status(audit_dir, code)
    digest = code_sha256(code)

    state["tools"][tool] = {
        "status": status,
        "summary": summary,
        "error": error,
        "returncode": returncode,
        "code_sha256": digest,
        "runner_sha256": fingerprint,
        "executed_at": datetime.now(timezone.utc).isoformat(),
    }
    state["updated_at"] = datetime.now(timezone.utc).isoformat()

    os.makedirs(audit_dir, exist_ok=True)
    path = os.path.join(audit_dir, "static_analysis_status.json")
    fd, tmp_path = tempfile.mkstemp(prefix=".static_analysis_", dir=audit_dir)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    return load_status(audit_dir, code)


def tool_summary(state, tool):
    item = state["tools"][tool]
    status = item["status"]

    if status == "SUCCESS":
        return (
            f"VERIFIED STATUS: SUCCESS. "
            f"Code SHA256: {state['code_sha256'][:16]}.\n"
            + item["summary"]
        )

    if status == "FAILED":
        return (
            f"VERIFIED STATUS: FAILED. Analysis is not available as a successful result.\n"
            f"Error: {item.get('error') or 'unknown'}.\n"
            + item["summary"]
        )

    return (
        "VERIFIED STATUS: NOT_RUN. "
        "No verified execution result for the current code. "
        f"Reason: {item.get('error') or 'not run yet'}."
    )


def overall_status(state):
    slither = state["tools"]["slither"]["status"]
    aderyn = state["tools"]["aderyn"]["status"]

    if slither == "SUCCESS" and aderyn == "SUCCESS":
        result = "ALREADY RUN AND VERIFIED"
    else:
        result = "INCOMPLETE / NOT VERIFIED"

    return (
        f"{result}. Slither={slither}; Aderyn={aderyn}; "
        f"Code SHA256={state['code_sha256'][:16]}."
    )


def both_success(state):
    return all(state["tools"][tool]["status"] == "SUCCESS" for tool in TOOLS)


def header_status(state):
    if both_success(state):
        return (
            "STATIC ANALYSIS (Slither/Aderyn): "
            "ALREADY RUN AND VERIFIED."
        )

    statuses = "; ".join(
        f"{tool.capitalize()}={state['tools'][tool]['status']}"
        for tool in TOOLS
    )
    return (
        "STATIC ANALYSIS (Slither/Aderyn): "
        f"INCOMPLETE / NOT VERIFIED ({statuses})."
    )


ORIGINAL_MARKER = "> [ORIGINAL TEXT, NOT VERIFIED]: "


_CLAUSE_END = re.compile(r"\.(?:\*\*)?(?=\s|$)|;|\||\)")
_NAME = re.compile(r"\bSTATIC\s+ANALYSIS\b|\b(?:SLITHER|ADERYN)\b", re.IGNORECASE)
_STATUS = re.compile(
    r"\b(?:SUDAH|TELAH|BELUM|DIJALANKAN|BERHASIL|SUKSES|GAGAL|"
    r"FAILED|SUCCESS|SUCCEEDED|VERIFIED|INCOMPLETE|PASSED|COMPLETED|EXECUTED|RUN)\b",
    re.IGNORECASE,
)


_BOUND = re.compile(
    r"\.(?:\*\*)?(?=\s|$)|;|\||\)|"
    r",\s+(?:namun|tetapi|tapi|sedangkan|but|however|while)\b",
    re.IGNORECASE,
)


def _clause_stop(body, start):
    pos = start
    while True:
        e = _BOUND.search(body, pos)
        if not e:
            return len(body)
        if e.group() == ")" and (
            body.count("(", start, e.start()) > body.count(")", start, e.start())
        ):
            pos = e.end()
            continue
        return e.start()


def _sync_line(body, core):
    result, notes, pos = "", [], 0
    while True:
        m = _NAME.search(body, pos)
        if not m:
            result += body[pos:]
            break
        stop = _clause_stop(body, m.start())
        clause = body[m.start():stop]
        if _STATUS.search(clause):
            result += body[pos:m.start()] + core
            if stop >= len(body):
                result += "."
            note = clause.strip().rstrip("*").strip()
            if note and note != core:
                notes.append(note)
            pos = stop
        else:
            result += body[pos:m.end()]
            pos = m.end()
    if result.count("**") % 2 != body.count("**") % 2:
        result += "**"
    return result, notes


_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")


def _fence_code_mask(bodies):
    mask, fence = [], None
    for b in bodies:
        if fence is None:
            m = _FENCE_OPEN.match(b)
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                fence = (m.group(1)[0], len(m.group(1)))
            mask.append(m is not None and fence is not None)
        else:
            mask.append(True)
            m = _FENCE_CLOSE.match(b)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1]:
                fence = None
    return mask


def sync_report_text(text, state):
    if not isinstance(text, str):
        return text
    canonical = header_status(state)
    core = canonical.rstrip(".")
    out = []
    raws = text.splitlines(keepends=True)
    bodies = [r.rstrip("\r\n") for r in raws]
    mask = _fence_code_mask(bodies)
    for raw, body, in_code in zip(raws, bodies, mask):
        eol = raw[len(body):]
        s = body.lstrip()
        if in_code or s.startswith(ORIGINAL_MARKER) or s.startswith("|"):
            out.append(raw)
            continue
        if core in body:
            out.append(raw)
            continue
        new, notes = _sync_line(body, core)
        out.append(new + eol)
        for n in notes:
            out.append(ORIGINAL_MARKER + n + (eol or "\n"))
    return "".join(out)
