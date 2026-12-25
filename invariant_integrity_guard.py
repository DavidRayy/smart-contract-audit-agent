import re

def _mask_code(s: str) -> str:
    result = list(s)
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == '/' and i + 1 < n and s[i+1] == '/':
            j = i
            while j < n and s[j] != '\n':
                result[j] = ' '
                j += 1
            i = j
        elif c == '/' and i + 1 < n and s[i+1] == '*':
            j = i
            while j < n - 1 and not (s[j] == '*' and s[j+1] == '/'):
                if s[j] != '\n':
                    result[j] = ' '
                j += 1
            if j < n - 1:
                result[j] = ' '
                result[j+1] = ' '
                j += 2
            i = j
        elif c == '"':
            result[i] = ' '
            j = i + 1
            while j < n and s[j] != '"':
                if s[j] == '\\' and j + 1 < n:
                    if s[j] != '\n': result[j] = ' '
                    j += 1
                    if j < n and s[j] != '\n': result[j] = ' '
                    j += 1
                    continue
                if s[j] != '\n':
                    result[j] = ' '
                j += 1
            if j < n:
                result[j] = ' '
                j += 1
            i = j
        else:
            i += 1
    return ''.join(result)

def extract_fn_names(sol_code: str) -> set:
    return set(re.findall(r'function\s+(test\w+|invariant_\w+|handler_\w+)\s*\(', sol_code))

def extract_fn_block(sol_code: str, fn_name: str) -> str:
    pattern = rf'(\n?\s*(?:///[^\n]*\n\s*)*function\s+{re.escape(fn_name)}\s*\([^)]*\)[^{{]*\{{)'
    m = re.search(pattern, sol_code)
    if not m:
        return ""
    start = m.start()
    masked = _mask_code(sol_code)
    depth = 0
    i = m.end() - 1
    for j in range(i, len(sol_code)):
        ch = masked[j]
        if ch == '{': depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return sol_code[start:j+1]
    return ""

def _find_first_contract_closing_brace(sol_code: str) -> int:
    masked = _mask_code(sol_code)
    m = re.search(r'\bcontract\s+\w+[^{]*\{', masked)
    if not m:
        return sol_code.rstrip().rfind("}")
    depth = 0
    start = m.end() - 1
    for j in range(start, len(sol_code)):
        ch = masked[j]
        if ch == '{': depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return j
    return sol_code.rstrip().rfind("}")

def merge_missing_functions(old_content: str, new_content: str):
    old_fns = extract_fn_names(old_content)
    new_fns = extract_fn_names(new_content)
    missing_all = sorted(old_fns - new_fns)
    if not missing_all:
        return new_content, [], []
    renamed = check_renamed_drift(old_content, new_content, missing_all)
    renamed_old_names = {r["old_name"] for r in renamed}
    missing = [fn for fn in missing_all if fn not in renamed_old_names]
    if not missing:
        return new_content, [], renamed
    insert_blocks = "\n".join(extract_fn_block(old_content, fn) for fn in missing)
    insert_at = _find_first_contract_closing_brace(new_content)
    merged = new_content[:insert_at] + insert_blocks + "\n" + new_content[insert_at:]
    return merged, missing, renamed

def check_reads_contract_state(fn_body: str, contract_var: str = "dao") -> bool:
    return bool(re.search(rf'\b{contract_var}\b', fn_body))

def check_semantic_drift(old_content: str, new_content: str):
    old_fns = extract_fn_names(old_content)
    new_fns = extract_fn_names(new_content)
    common = old_fns & new_fns
    suspicious = []
    for fn in common:
        old_body = extract_fn_block(old_content, fn)
        new_body = extract_fn_block(new_content, fn)
        reads_old = check_reads_contract_state(old_body)
        reads_new = check_reads_contract_state(new_body)
        old_calls = set(re.findall(r'\b(\w+)\s*\(', old_body))
        new_calls = set(re.findall(r'\b(\w+)\s*\(', new_body))
        dropped_calls = old_calls - new_calls
        if reads_old and not reads_new:
            suspicious.append({
                "function": fn,
                "issue": "no_longer_reads_contract_state",
                "dropped_calls": sorted(dropped_calls),
            })
        elif len(dropped_calls) >= 3:
            suspicious.append({
                "function": fn,
                "issue": "significant_logic_reduction",
                "dropped_calls": sorted(dropped_calls),
            })
    return suspicious

def check_expected_vs_actual(sol_code: str, forge_output: str):
    mismatches = []
    fn_blocks = re.finditer(
        r'((?:///[^\n]*\n\s*)*)function\s+(invariant_\w+|test\w+)\s*\(',
        sol_code
    )
    for m in fn_blocks:
        docstring, fn_name = m.group(1), m.group(2)
        expects_fail = bool(re.search(r'EXPECTED:?\s*FAIL', docstring, re.IGNORECASE))
        expects_pass = bool(re.search(r'EXPECTED:?\s*PASS', docstring, re.IGNORECASE))
        if not (expects_fail or expects_pass):
            continue
        fn_passed = f"[PASS] {fn_name}" in forge_output
        fn_failed = ("[FAIL" in forge_output) and (fn_name in forge_output)
        if expects_fail and fn_passed:
            mismatches.append({"function": fn_name, "expected": "FAIL", "actual": "PASS",
                                "note": "The bug may have been fixed WITHOUT being recorded, or the invariant became too loose or wrong"})
        elif expects_pass and fn_failed:
            mismatches.append({"function": fn_name, "expected": "PASS", "actual": "FAIL",
                                "note": "Possible new regression from the last fix"})
    return mismatches

def _split_camel(s: str) -> str:
    s = re.sub(r'(?<!^)(?=[A-Z])', ' ', s)
    return s.lower()

_STOPWORDS = {
    "single", "check", "valid", "invariant", "test", "should", "must",
    "never", "always", "state", "value", "amount", "correct", "proper",
}

def _topic_words(fn_name: str) -> set:
    topic = re.sub(r'^(invariant_|handler_|test_)', '', fn_name)
    topic = _split_camel(topic)
    words = set(re.findall(r'[a-z]{4,}', topic))
    return words - _STOPWORDS

def check_renamed_drift(old_content: str, new_content: str, missing: list):
    new_fns = extract_fn_names(new_content)
    old_fns = extract_fn_names(old_content)
    added_fns = sorted(new_fns - old_fns)
    suspicious_renames = []
    for old_fn in missing:
        old_words = _topic_words(old_fn)
        for new_fn in added_fns:
            new_words = _topic_words(new_fn)
            overlap = old_words & new_words
            shorter_len = min(len(old_words), len(new_words)) or 1
            if overlap and (len(overlap) / shorter_len) >= 0.5:
                old_body = extract_fn_block(old_content, old_fn)
                new_body = extract_fn_block(new_content, new_fn)
                reads_old = check_reads_contract_state(old_body)
                reads_new = check_reads_contract_state(new_body)
                if reads_old and not reads_new:
                    suspicious_renames.append({
                        "old_name": old_fn, "new_name": new_fn,
                        "issue": "possible_rename_with_logic_loss",
                        "note": "Different name but similar topic; the new version no longer reads contract state"
                    })
    return suspicious_renames
