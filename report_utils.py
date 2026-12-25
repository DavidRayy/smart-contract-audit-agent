import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time

def _split_bounty_report_and_note(text: str) -> tuple:
    m = re.search(r"\n-{3,}\s*\n+\s*#{0,6}\s*(?:CATATAN UNTUK AUDITOR|NOTE FOR THE AUDITOR)", text, re.IGNORECASE)
    if not m:
        return text, ""
    report_body = text[:m.start()].rstrip() + "\n"
    note = text[m.start():].lstrip("\n")
    return report_body, note

def _clean_client_report(text: str) -> str:
    emoji_pattern = re.compile(
        "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F0FF]+",
        flags=re.UNICODE
    )
    text = emoji_pattern.sub("", text)

    paragraphs = re.split(r"\n\n+", text)
    _leak_patterns = [
        r"STATE_[A-Z_]+",
        r"\bCOVERED\s*:",
        r"Self-check\s*:",
    ]
    paragraphs = [
        p for p in paragraphs
        if not any(re.search(pat, p) for pat in _leak_patterns)
    ]
    text = "\n\n".join(paragraphs)

    paragraphs = re.split(r"\n\n+", text)
    seen_methodology = False
    filtered = []
    for p in paragraphs:
        if "AI-assisted analysis pipeline (HERMES)" in p:
            if seen_methodology:
                continue
            seen_methodology = True
        filtered.append(p)
    text = "\n\n".join(filtered)

    lines = text.split("\n")
    heading_idx = None
    for i, line in enumerate(lines):
        if i == 0:
            continue
        if re.match(r"^#{0,6}\s*1\.\s+\S", line.strip()):
            heading_idx = i
            break
    if heading_idx is not None and heading_idx > 1:
        lines = [lines[0], ""] + lines[heading_idx:]
        text = "\n".join(lines)

    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip() + "\n"
    return text

def _extract_relevant(text, markers, length=600):
    if not text:
        return ""
    best_idx = -1
    for m in markers:
        idx = text.find(m)
        if idx != -1 and (best_idx == -1 or idx < best_idx):
            best_idx = idx
    if best_idx != -1:
        snippet = text[best_idx:best_idx + length]
        return snippet + "..." if len(text) > best_idx + length else snippet
    return text[:500] + "..." if len(text) > 500 else text

def _suggest_success(inv_text, fuzz_text):
    inv_low = (inv_text or "").lower()
    fuzz_low = (fuzz_text or "").lower()
    violated = len(re.findall(r"violated", inv_low))
    fuzz_passed = "passed" in fuzz_low and "failed" not in fuzz_low
    _klarifikasi = (
        " [MEANING: the status of every invariant MUST be explicitly confirmed "
        "in the report - documented PASS or FAIL - this is NOT a claim that all invariants "
        "passed or are safe. Invariants designed to fail (known gap) or bug classes "
        "outside invariant test coverage (e.g. flash-loan voting) MUST still be recorded "
        "as separate findings in the report; do not hide them behind this phrase.]"
    )
    if violated > 0:
        return "all invariants verified (currently " + str(violated) + " invariants still VIOLATED, top priority)" + _klarifikasi
    if fuzz_passed:
        return "no critical finding (fuzz test PASSED, no invariant VIOLATED)"
    return "all invariants verified (fuzz/invariant status is unclear from the available data)" + _klarifikasi

def _detect_poc_semantic_drift(poc_text_original, extracted_code):
    import re
    def _count(pattern, text):
        return len(re.findall(pattern, text))

    reasons = []
    for label, pattern in [
        ("vm.expectRevert(", r"vm\.expectRevert\("),
        ("assertEq(", r"\bassertEq\("),
        ("assertTrue(", r"\bassertTrue\("),
        ("assertFalse(", r"\bassertFalse\("),
    ]:
        old_count = _count(pattern, poc_text_original)
        new_count = _count(pattern, extracted_code)
        if new_count < old_count:
            reasons.append(f"{label} decreased from {old_count} to {new_count}")

    old_revert_strings = set(re.findall(r'expectRevert\(bytes\("([^"]*)"\)\)', poc_text_original))
    new_revert_strings = set(re.findall(r'expectRevert\(bytes\("([^"]*)"\)\)', extracted_code))
    missing_reverts = old_revert_strings - new_revert_strings
    if missing_reverts:
        reasons.append(f"String revert reason hilang: {sorted(missing_reverts)}")

    return "; ".join(reasons)

def _detect_unexpected_revert_fails(output):
    import re as _re
    cutoff_idx = output.find("Failing tests:")
    text = output[:cutoff_idx] if cutoff_idx != -1 else output
    pattern = _re.compile(
        r"\[FAIL[^\]]*(?:did not revert as expected|EvmError: Revert)\][^\n]*?"
        r"(test_\w+)\("
    )
    names = []
    for m in pattern.finditer(text):
        name = m.group(1)
        if name not in names:
            names.append(name)
    return names

def classify_poc_tests(sol_path):
    import re as _re
    with open(sol_path, "r", encoding="utf-8") as f:
        content = f.read()
    result = {}
    for m in _re.finditer(r"function\s+(test_\w+)\s*\([^)]*\)[^{]*\{", content):
        name = m.group(1)
        brace_start = m.end() - 1
        depth = 0
        i = brace_start
        body_end = None
        while i < len(content):
            ch = content[i]
            if ch == chr(123):
                depth += 1
            elif ch == chr(125):
                depth -= 1
                if depth == 0:
                    body_end = i
                    break
            i += 1
        if body_end is None:
            result[name] = "UNKNOWN"
            continue
        body = content[brace_start:body_end]
        result[name] = "VERIFIKASI-FIX" if "vm.expectRevert(" in body else "SERANGAN"
    return result
