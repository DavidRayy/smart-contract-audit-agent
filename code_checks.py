import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

def _extract_bare_file_blocks(text):
    marker_pattern = re.compile(r"^//\s*FILE:\s*(\S+\.sol)\s*$", re.MULTILINE)
    marker_matches = list(marker_pattern.finditer(text))
    if not marker_matches:
        return []
    result = []
    for i, m in enumerate(marker_matches):
        filename = m.group(1)
        start = m.end()
        end = marker_matches[i + 1].start() if i + 1 < len(marker_matches) else len(text)
        code = text[start:end].strip()
        if not code:
            continue
        noise_match = re.search(r"\n\s*(#{1,6}\s|\*\*|SELF-CHECK|\u2705|\u274c)", code)
        if noise_match:
            code = code[:noise_match.start()].strip()
        if code:
            result.append((filename, code))
    return result

def extract_solidity_blocks(text):
    pattern = r"```(?:solidity|sol)\s*\n(.*?)\n```"
    matches = re.findall(pattern, text, re.DOTALL)
    result = []
    for m in matches:
        code = m.strip()
        if not code:
            continue
        lines = code.split("\n", 1)
        first_line = lines[0].strip()
        file_match = re.match(r"//\s*FILE:\s*(\S+\.sol)\s*$", first_line)
        if file_match:
            filename = file_match.group(1)
            remaining = lines[1] if len(lines) > 1 else ""
            result.append((filename, remaining.strip()))
        else:
            result.append((None, code))
    if not result:
        result = _extract_bare_file_blocks(text)
    return result

_K1G_CN = re.compile(r"^\s*(?:abstract\s+)?contract\s+(\w+)", re.M)

def k1g_guard_blocks(blocks, audit_dir, err_text, protected=("verify_poc*.sol",)):
    import fnmatch
    rej, seen, existing = [], {}, {}
    for fn in sorted(os.listdir(audit_dir)):
        if fn.endswith(".sol") and not any(fnmatch.fnmatch(fn, p) for p in protected):
            try:
                with open(os.path.join(audit_dir, fn), encoding="utf-8") as f:
                    for c in _K1G_CN.findall(f.read()):
                        existing.setdefault(c, fn)
            except Exception:
                continue
    for fname, code in blocks:
        if not fname:
            rej.append((fname, "nama kosong"))
            continue
        name = os.path.basename(str(fname))
        if not name.endswith(".sol"):
            rej.append((name, "not a .sol file"))
            continue
        if any(fnmatch.fnmatch(name, p) for p in protected) and name not in (err_text or ""):
            rej.append((name, "protected PoC, not named in the error"))
            continue
        final = name
        if not os.path.exists(os.path.join(audit_dir, name)):
            for c in _K1G_CN.findall(code or ""):
                if c in existing and existing[c] != name:
                    final = existing[c]
                    break
        seen.pop(final, None)
        seen[final] = code
    acc = list(seen.items())
    if not acc:
        fb = [(os.path.basename(str(f)), c) for f, c in blocks if f]
        return fb, rej, True
    return acc, rej, False

def _k1c_filter_for_poc(poc_paths):
    import re as _re
    def _rd(p):
        try:
            with open(p, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        except Exception:
            return ""
    inv = {p for p in poc_paths if _re.search(r"function\s+invariant_\w+\s*\(", _rd(p))}
    if not inv:
        return poc_paths, []
    kept = [p for p in poc_paths if p not in inv]
    if not any(_re.search(r"function\s+test_\w+\s*\(", _rd(p)) for p in kept):
        return poc_paths, []
    by_base = {os.path.basename(p): p for p in inv}
    changed = True
    while changed:
        changed = False
        for p in list(kept):
            for imp in _re.findall(r"import\s+(?:[^\"';]*?\sfrom\s+)?[\"']([^\"']+)[\"']", _rd(p)):
                b = os.path.basename(imp)
                if b in by_base:
                    kept.append(by_base.pop(b))
                    changed = True
    dropped = [os.path.basename(p) for p in poc_paths if p not in kept]
    return kept, dropped

def _scan_precondition_antipatterns(sol_code):
    import re
    warnings = []
    func_pattern = re.compile(r"function\s+(\w+)\s*\([^)]*\)[^{]*\{")
    matches = list(func_pattern.finditer(sol_code))
    setup_body = ""
    for i, m in enumerate(matches):
        if m.group(1) == "setUp":
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(sol_code)
            setup_body = sol_code[start:end]
            break
    assert_pattern = re.compile(r"assert(Ge|Eq|Gt|Le|Lt)\s*\([^;]*\.balanceOf\(\s*([\w.\[\]]+)\s*\)[^;]*;")
    for i, m in enumerate(matches):
        fname = m.group(1)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(sol_code)
        body = sol_code[start:end]
        for am in assert_pattern.finditer(body):
            addr = am.group(2)
            has_mint = re.search(r"\.mint\(\s*" + re.escape(addr), body) or re.search(r"deal\(\s*[^,]+,\s*" + re.escape(addr), body)
            has_mint_setup = re.search(r"\.mint\(\s*" + re.escape(addr), setup_body) or re.search(r"deal\(\s*[^,]+,\s*" + re.escape(addr), setup_body)
            if not has_mint and not has_mint_setup:
                warnings.append(f"Function {fname}: assert balanceOf({addr}) without mint/deal for that address in this function or setUp().")
    return warnings

_FOREIGN_SCRIPT_PATTERN = re.compile(
    r"[\u4e00-\u9fff"
    r"\u3040-\u30ff"
    r"\uac00-\ud7a3"
    r"\u0400-\u04ff"
    r"\u0600-\u06ff]"
)

def _needs_regenerate(text: str) -> bool:
    reasons = []
    if _FOREIGN_SCRIPT_PATTERN.search(text):
        reasons.append("CJK")
    first_line = text.strip().split("\n", 1)[0].strip()
    if not re.match(r"^#{0,3}\s*(?:LAPORAN AUDIT|AUDIT REPORT)", first_line, flags=re.IGNORECASE):
        reasons.append(f"judul_salah(first_line={first_line[:80]!r})")
    if reasons:
        logger.warning(f"_needs_regenerate TRUE, alasan: {', '.join(reasons)}")
        return True
    return False

def _has_cjk_leak(text: str) -> bool:
    if _FOREIGN_SCRIPT_PATTERN.search(text):
        logger.warning("_has_cjk_leak TRUE, CJK characters detected in BOUNTY-SUBMIT")
        return True
    return False

def _observe_wider_pattern(session):
    if session.mode != "FIX":
        return ""
    root_cause_text = session.values.get("ROOT_CAUSE", "") or ""
    current_code = session.values.get("CURRENT_CODE", "") or ""
    preferensi = (session.values.get("PREFERENSI_FIX", "") or "").lower()
    if not root_cause_text or not current_code:
        return ""

    op_keywords = [
        ".transfer(", ".call{value:", ".call.value(", "safeTransfer(",
        "safeTransferFrom(", ".transferFrom(", "payable(", "IERC20(",
        ".send(",
    ]
    root_cause_lower = root_cause_text.lower()
    relevant_keywords = [kw for kw in op_keywords if kw.lower() in root_cause_lower]
    if not relevant_keywords:
        return ""

    current_func_names = set(re.findall(r'\bfunction\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(', root_cause_text))

    func_defs = list(re.finditer(r'function\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\([^)]*\)[^{]*\{', current_code))
    candidates = []
    for i, m in enumerate(func_defs):
        fname = m.group(1)
        if fname in current_func_names:
            continue
        start = m.end()
        end = func_defs[i + 1].start() if i + 1 < len(func_defs) else len(current_code)
        body = current_code[start:end]
        matched_kw = [kw for kw in relevant_keywords if kw.lower() in body.lower()]
        if matched_kw:
            candidates.append((fname, matched_kw))

    if not candidates:
        return ""

    names_str = ", ".join(f"{n}() (pattern: {', '.join(kws[:2])})" for n, kws in candidates[:5])
    header = ("\U0001F50D Automatic observation (simple pattern matching, not deep "
              "analysis, false positives are possible):\n\n")
    body_line = (f"Other functions with a similar operation pattern (token/ETH transfer out of "
                 f"the contract) detected:\n- " + "\n- ".join(
                     f"{n}() (pattern: {', '.join(kws[:2])})" for n, kws in candidates[:5]) + "\n\n")

    if "redesign" in preferensi:
        saran = ("If the redesign removes or changes existing protections, also check "
                 "whether the functions above need similar protection.")
    elif "minimal" in preferensi:
        saran = ("Check whether this minimal-change fix (e.g. a new require/filter) is also "
                 "relevant to the functions above, or whether their scope really differs.")
    else:
        saran = "Consider whether the functions above need a similar protection or fix."

    try:
        with open(_paths.os.path.join(_paths.DATA_DIR, "fix_pattern_log.jsonl"), "a", encoding="utf-8") as _lf:
            _lf.write(json.dumps({
                "stage": "tahap2_observe_wider_pattern",
                "audit_id": getattr(session, "audit_id", None),
                "timestamp": datetime.now().isoformat(),
                "candidates": [n for n, kws in candidates[:5]],
            }) + "\n")
    except Exception:
        logger.exception("Failed to write fix_pattern_log.jsonl (tahap2)")
    return header + body_line + saran + "\n\nContinuing to generate the fix...\n"

def _detect_target_redefinition(extracted_code, clean_code):
    def _norm(s):
        return re.sub(r"\s+", " ", s).strip()

    target_match = re.search(r"\bcontract\s+(\w+)\b(?!\s+is\s+Test)", clean_code)
    if not target_match:
        return ""
    target_name = target_match.group(1)

    pattern = re.compile(
        r"\bcontract\s+" + re.escape(target_name) + r"\b[^{]*\{", re.MULTILINE
    )
    draft_matches = list(pattern.finditer(extracted_code))
    if not draft_matches:
        return ""

    clean_matches = list(pattern.finditer(clean_code))
    if not clean_matches:
        return ""

    def _extract_body(text, start_idx):
        depth = 0
        i = text.index("{", start_idx)
        start = i
        for j in range(i, len(text)):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    return text[start:j + 1]
        return text[start:]

    draft_body = _norm(_extract_body(extracted_code, draft_matches[0].start()))
    clean_body = _norm(_extract_body(clean_code, clean_matches[0].start()))

    if draft_body != clean_body:
        return (
            f"The draft redefines contract {target_name} but its CONTENT is NOT "
            f"IDENTICAL to the LATEST FIXED CODE section. This violates Rule 9 of "
            f"POC_STATIC_CHECKLIST - the AI must copy it exactly, not rewrite it."
        )
    return ""
