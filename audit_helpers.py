import paths as _paths
import glob
import os
import re

from audit_storage import load_stage


def _k1a2_extra_files(audit_dir, err_text, patterns, max_files=3, max_chars=30000):
    import fnmatch
    import re as _re
    out = []
    seen = set()
    total = 0
    for m in _re.finditer(r"(?:test|src)/([\w.\-]+\.sol)", str(err_text or "")):
        name = os.path.basename(m.group(1))
        if name in seen:
            continue
        seen.add(name)
        if any(fnmatch.fnmatch(name, p) for p in patterns):
            continue
        fp = os.path.join(audit_dir, name)
        if not os.path.isfile(fp):
            continue
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
        except Exception:
            continue
        if total + len(content) > max_chars:
            continue
        total += len(content)
        out.append((name, content))
        if len(out) >= max_files:
            break
    return out


def _rule_total_supply(audit_id):
    code = load_stage(audit_id, "code") or ""
    m = re.search(r"MAX_SUPPLY\s*=\s*([0-9_]+)\s*\*\s*10\s*\*\*\s*([0-9]+)", code)
    if not m:
        return None
    if int(m.group(2)) != 18:
        return None
    return (str(int(m.group(1).replace("_", ""))), "code.md MAX_SUPPLY")


def _multisig_context_hint(session):
    try:
        raw = load_stage(session.audit_id, "multisig_config")
        if not isinstance(raw, str):
            return ""
        txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw).strip()
        if not txt:
            return ""
        cut = ""
        if len(txt) > 600:
            txt = txt[:600]
            cut = " [terpotong]"
        note = ""
        if txt.lower().startswith("unknown"):
            note = " (previously answered as unknown; that is not an answer to this question)"
        return ("Context: your previous answer for MULTISIG_CONFIG: "
                + txt + cut + note + "\nNot automatic; answer again below if needed.\n\n")
    except Exception:
        return ""


def _format_invariant_checklist(output):
    import re as _re
    _cutoff_idx = output.find("Failing tests:")
    _scan_output = output[:_cutoff_idx] if _cutoff_idx != -1 else output
    anchor_re = _re.compile(r"(invariant_\w+)\(\)\s*\(runs:\s*(\d+),\s*calls:\s*(\d+),\s*reverts:\s*(\d+)\)")
    matches = list(anchor_re.finditer(_scan_output))
    if not matches:
        return ""
    entries = []
    prev_end = 0
    for m in matches:
        name, runs, calls, reverts = m.group(1), m.group(2), m.group(3), m.group(4)
        segment = _scan_output[prev_end:m.start()]
        prev_end = m.end()
        status = "FAIL" if "[FAIL" in segment else "PASS"
        icon_emoji = "\u2705" if status == "PASS" else "\u274c"
        short_name = name.replace("invariant_", "")
        if status == "PASS":
            hasil_line = "PASSED \u2014 this rule was NEVER broken across all random transaction combinations tried."
        else:
            hasil_line = "FAILED \u2014 the fuzzer FOUND a transaction combination that breaks this rule."
        line1 = icon_emoji + " " + short_name
        line2 = "   Stats: " + runs + " runs, " + calls + " calls, " + reverts + " reverts"
        line3 = "   Result: " + hasil_line
        entries.append(chr(10).join([line1, line2, line3]))
    return (chr(10) + chr(10)).join(entries)


def _extract_contract_name(keywords):
    import re, glob
    test_dir = _paths.os.path.join(_paths.FOUNDRY_DIR, "test/")
    for kw in keywords:
        matches = glob.glob(f"{test_dir}*{kw}*.sol")
        for fpath in matches:
            try:
                with open(fpath) as f:
                    content = f.read()
                m_inv = re.search(r"contract\s+(\w+)\s+is\s+[\w\s,]*\bStdInvariant\b[\w\s,]*\bTest\b", content)
                if m_inv:
                    return m_inv.group(1)
                m = re.search(r"contract\s+(\w+)\s+is\s+[\w\s,]*\bTest\b", content)
                if m:
                    return m.group(1)
            except Exception:
                pass
    return None
