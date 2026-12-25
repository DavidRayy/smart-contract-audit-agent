import paths as _paths
import json
import os
from datetime import datetime

from audit_storage import audit_path
from report_utils import classify_poc_tests


def _log_perf(audit_id, mode, duration, status, error_reason=None):
    try:
        fp = os.path.join(audit_path(audit_id), "perf_log.json")
        entry = {
            "ts": datetime.now().isoformat(),
            "mode": mode,
            "duration_sec": round(duration, 2),
            "status": status,
        }
        if error_reason:
            entry["error_reason"] = error_reason
        with open(fp, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _find_poc_sol_path():
    import glob
    matches = glob.glob(_paths.os.path.join(_paths.FOUNDRY_DIR, "test/*verify_poc*.sol"))
    return matches[0] if matches else None


def _find_poc_sol_paths_for_run_poc():
    import re as _re
    import glob as _glob
    test_dir = _paths.os.path.join(_paths.FOUNDRY_DIR, "test/")
    result = []
    for fpath in sorted(_glob.glob(test_dir + "*.sol")):
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                content_f = f.read()
        except Exception:
            continue
        has_invariant_fn = bool(_re.search(r"function\s+invariant_\w+\s*\(", content_f))
        if has_invariant_fn:
            continue
        if _re.search(r"contract\s+\w+\s+is\s+[\w\s,]*\bTest\b", content_f):
            result.append(fpath)
    return result


def _extract_contract_names_for_run_poc():
    import re as _re
    names = []
    for fpath in _find_poc_sol_paths_for_run_poc():
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                content_f = f.read()
        except Exception:
            continue
        m = _re.search(r"contract\s+(\w+)\s+is\s+[\w\s,]*\bTest\b", content_f)
        if m:
            names.append(m.group(1))
    if not names:
        return None
    return "|".join(sorted(set(names)))


def _format_test_checklist_detailed(output):
    import re as _re
    _cutoff_idx = output.find("Failing tests:")
    _scan_output = output[:_cutoff_idx] if _cutoff_idx != -1 else output
    items = _re.findall(r"\[(PASS|FAIL[^\]]*)\]\s+(test_\w+)\(", _scan_output)
    if not items:
        return ""
    classifications = {}
    for sol_path in _find_poc_sol_paths_for_run_poc():
        try:
            classifications.update(classify_poc_tests(sol_path))
        except Exception:
            pass
    entries = []
    for status, name in items:
        icon_emoji = "\u2705" if status == "PASS" else "\u274c"
        short_name = name.replace("test_", "")
        kind = classifications.get(name, "UNKNOWN")
        if kind == "VERIFIKASI-FIX":
            jenis_label = "FIX-VERIFICATION (has expectRevert)"
            if status == "PASS":
                hasil_line = "PASSED \u2014 the fix works, the exploit was blocked."
                catatan = "(If FAILED: the expected revert did not happen or the exploit is not blocked yet)"
            else:
                hasil_line = "FAILED \u2014 the expected revert did not happen, or the exploit is not fully blocked."
                catatan = "(If PASSED: the fix works)"
        elif kind == "SERANGAN":
            jenis_label = "ATTACK (no expectRevert)"
            if status == "PASS":
                hasil_line = "PASSED \u2014 this bug/pattern is CONFIRMED real."
                catatan = "(If FAILED: the exploit did not run as expected)"
            else:
                hasil_line = "FAILED \u2014 the exploit did not follow the expected scenario."
                catatan = "(If PASSED: the bug/pattern is CONFIRMED real)"
        else:
            jenis_label = "not detected automatically"
            hasil_line = status
            catatan = "(check the test function by hand)"
        line1 = icon_emoji + " " + short_name
        line2 = "   Type: " + jenis_label
        line3 = "   Result: " + hasil_line
        line4 = "   " + catatan
        entries.append(chr(10).join([line1, line2, line3, line4]))
    return (chr(10) + chr(10)).join(entries)
