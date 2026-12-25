import re
import os
import shutil
from datetime import datetime


def _scan_poc_target_integrity(sol_code, target_contract="TreasuryDAO"):
    warnings = []
    inline_pattern = r"contract\s+" + re.escape(target_contract) + r"\s*\{"
    if re.search(inline_pattern, sol_code):
        warnings.append(
            "Contract '%s' is INLINE. It MUST be imported from src/." % target_contract
        )
    import_patterns = [
        r'import\s+.*' + re.escape(target_contract) + r'.*from\s+"\.\./src/',
        r'import\s+.*' + re.escape(target_contract) + r'.*from\s+"\./src/',
    ]
    has_import = any(re.search(p, sol_code) for p in import_patterns)
    if not has_import:
        warnings.append(
            "Missing import '%s'. REQUIRED: import from src/." % target_contract
        )
    return warnings


def _has_trailing_garbage_after_last_brace(code):
    lines = code.split("\n")
    last_toplevel_brace_idx = None
    for i, line in enumerate(lines):
        if line.rstrip() == "}":
            last_toplevel_brace_idx = i
    if last_toplevel_brace_idx is None:
        return False
    trailing = lines[last_toplevel_brace_idx + 1:]
    trailing_nonempty = [l for l in trailing if l.strip() != ""]
    return len(trailing_nonempty) > 0


def _sync_fix_to_src(audit_id, code, audit_path_func):
    match = re.search(r"contract\s+([A-Za-z0-9_]+)", code)
    if not match:
        return None, "No contract name found in the code - sync to src/ cancelled."
    if _has_trailing_garbage_after_last_brace(code):
        return None, (
            "\u26a0\ufe0f BLOCKED: suspicious content detected AFTER the closing "
            "brace of the last contract (possibly a trailing snippet or old code fragment "
            "got merged in). Sync to src/ CANCELLED to prevent a dirty file. "
            "Run /audit_fix again to regenerate clean fix code."
        )
    name = match.group(1)
    audit_dir = audit_path_func(audit_id)
    src_dir = os.path.join(audit_dir, "src")
    src_file = os.path.join(src_dir, "%s.sol" % name)
    os.makedirs(src_dir, exist_ok=True)
    if os.path.exists(src_file):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy(src_file, "%s.bak_%s" % (src_file, ts))
    with open(src_file, "w", encoding="utf-8") as f:
        f.write(code)
    foundry = os.path.join(audit_dir, "foundry.toml")
    if not os.path.exists(foundry):
        with open(foundry, "w", encoding="utf-8") as f:
            f.write("[profile.default]\nsrc = \"src\"\ntest = \"test\"\nlibs = [\"lib\"]\n")
    return src_file, None


def _strip_strings_and_comments(code):
    code = re.sub(r"/\*.*?\*/", " ", code, flags=re.DOTALL)
    code = re.sub(r"//[^\n]*", "", code)
    code = re.sub(r'"(?:[^"\\]|\\.)*"', '""', code)
    return code


def _extract_function_body(code, func_name):
    stripped = _strip_strings_and_comments(code)
    pattern = re.compile(r"\bfunction\s+" + re.escape(func_name) + r"\s*\(")
    match = pattern.search(stripped)
    if not match:
        return None
    open_brace_idx = stripped.find("{", match.end())
    if open_brace_idx == -1:
        return None
    depth = 0
    i = open_brace_idx
    body_start = open_brace_idx + 1
    while i < len(stripped):
        if stripped[i] == "{":
            depth += 1
        elif stripped[i] == "}":
            depth -= 1
            if depth == 0:
                body = stripped[body_start:i]
                return " ".join(body.split())
        i += 1
    return None


def _find_duplicate_contract_names(sol_files_map):
    name_to_files = {}
    pattern = re.compile(r"\bcontract\s+([A-Za-z0-9_]+)")
    for path_key, code in sol_files_map.items():
        stripped = _strip_strings_and_comments(code)
        for match in pattern.finditer(stripped):
            name = match.group(1)
            name_to_files.setdefault(name, [])
            if path_key not in name_to_files[name]:
                name_to_files[name].append(path_key)
    return {name: paths for name, paths in name_to_files.items() if len(paths) > 1}


if __name__ == "__main__":
    print("hermes_integrity.py loaded OK")
