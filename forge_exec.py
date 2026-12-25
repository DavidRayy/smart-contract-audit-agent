import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
import glob
from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner
from code_checks import _FOREIGN_SCRIPT_PATTERN, _K1G_CN, _extract_bare_file_blocks, extract_solidity_blocks, k1g_guard_blocks, _k1c_filter_for_poc, _scan_precondition_antipatterns, _observe_wider_pattern, _detect_target_redefinition, _needs_regenerate, _has_cjk_leak
from solidity_utils import _sanitize_finding_id, _sanitize_solidity_output, _dedupe_spdx_pragma_duplicates, _find_unguarded_mock_functions, _check_missing_target_contract, check_duplicate_functions, _detect_special_components, _diagnose_compile_error, _extract_contract_name_from_code, _extract_solidity_from_draft_md, _sanitize_code_prefix, _check_poc_markdown_contamination
from forge_runner import FOUNDRY_DIR, _is_revert_in_scope, k1e_extract_compile_detail, classify_forge_output, _format_forge_status

logger = logging.getLogger(__name__)
FOUNDRY_BIN = _paths.FORGE_BIN
FUZZ_INVARIANT_RUNS = 1000


def _filter_poc_paths_by_fix_manifest(audit_id, poc_paths):
    try:
        manifest_path = os.path.join(audit_path(audit_id), "fix_files.json")
        if not os.path.exists(manifest_path):
            return poc_paths
        with open(manifest_path, "r", encoding="utf-8") as f:
            fix_names = set(json.load(f))
        filtered = [p for p in poc_paths if os.path.basename(p) in fix_names]
        return filtered if filtered else poc_paths
    except Exception:
        logger.exception(f"Failed to filter poc_paths with fix_files.json for {audit_id}")
        return poc_paths


def _prepare_foundry_target(audit_id, mode=None):
    code = load_stage(audit_id, "code")
    if not code:
        fix_history = load_stage(audit_id, "fix")
        raw_pending = load_stage(audit_id, "code_raw_pending")
        if fix_history or raw_pending:
            return False, (
                "The 'code' stage is empty, but FIX has already been run for "
                f"{audit_id}. Code extraction may have failed, or a .sol file "
                "was edited by hand on disk without syncing.\n\n"
                f"Run /sync_code {audit_id} to fill the 'code' stage from "
                "the latest .sol file in foundry_runner/src/, then repeat /run_poc."
            )
        return False, "The 'code' stage is empty - send a contract via /new before running the PoC."

    try:
        _now_ts = time.time()
        for _bak_fp in glob.glob(os.path.join(audit_path(audit_id), "*.bak_gateclean_*")):
            if _now_ts - os.path.getmtime(_bak_fp) > 259200:
                os.remove(_bak_fp)
    except Exception:
        logger.exception("GATE CLEANUP: failed to auto-delete old backups")

    src_dir = os.path.join(FOUNDRY_DIR, "src")
    test_dir = os.path.join(FOUNDRY_DIR, "test")
    script_dir = os.path.join(FOUNDRY_DIR, "script")
    os.makedirs(src_dir, exist_ok=True)
    os.makedirs(test_dir, exist_ok=True)

    try:
        subprocess.run(
            [FOUNDRY_BIN, "clean"], cwd=FOUNDRY_DIR, capture_output=True,
            text=True, timeout=60
        )
    except Exception:
        logger.exception("FORGE CLEAN: failed to run forge clean before preparing the target")


    for f in os.listdir(src_dir):
        if f.endswith(".sol"):
            os.remove(os.path.join(src_dir, f))
    for f in os.listdir(test_dir):
        if f.endswith(".sol"):
            os.remove(os.path.join(test_dir, f))
    os.makedirs(script_dir, exist_ok=True)
    for f in os.listdir(script_dir):
        if f.endswith(".sol"):
            os.remove(os.path.join(script_dir, f))

    try:
        import hashlib as _hashlib
        _cm_path = os.path.join(audit_path(audit_id), "code.md")
        if os.path.exists(_cm_path):
            with open(_cm_path, "rb") as _f:
                _cm_hash = _hashlib.sha256(_f.read()).hexdigest()
            _base_path = os.path.join(audit_path(audit_id), ".integrity_baseline.json")
            _base = {}
            if os.path.exists(_base_path):
                try:
                    with open(_base_path, "r", encoding="utf-8") as _f:
                        _base = json.load(_f)
                except Exception:
                    _base = {}
            _prev = _base.get("code.md")
            if _prev is None:
                logger.info(
                    f"INTEGRITY: code.md baseline created for {audit_id} "
                    f"(sha256 {_cm_hash[:12]})"
                )
            elif _prev != _cm_hash:
                logger.warning(
                    f"INTEGRITY WARNING: code.md for {audit_id} CHANGED "
                    f"(from {_prev[:12]} to {_cm_hash[:12]}). code.md is the "
                    f"source of truth for the contract - changes made outside /audit_fix + "
                    f"/approve_fix will spread to src/*.sol through this function. "
                    f"VERIFY this change "
                    f"before continuing."
                )
            _base["code.md"] = _cm_hash
            with open(_base_path, "w", encoding="utf-8") as _f:
                json.dump(_base, _f)
    except Exception:
        logger.exception("INTEGRITY: code.md sentinel failed to run")

    poc_paths = []

    def _strip_comments_preserve_len(text):
        out = []
        i, n = 0, len(text)
        while i < n:
            if text[i:i+2] == "//":
                j = text.find("\n", i)
                if j == -1:
                    j = n
                out.append(" " * (j - i))
                i = j
            elif text[i:i+2] == "/*":
                j = text.find("*/", i + 2)
                if j == -1:
                    j = n
                else:
                    j += 2
                out.append(" " * (j - i))
                i = j
            else:
                out.append(text[i])
                i += 1
        return "".join(out)

    _cleaned_code = _strip_comments_preserve_len(code)
    contract_matches = re.findall(r'\bcontract\s+(\w+)', _cleaned_code)
    contract_match = re.search(r'\bcontract\s+(\w+)', _cleaned_code)

    if contract_match:
        if len(contract_matches) > 1:
            decl_pattern = re.compile(r'\b(?:abstract\s+)?contract\s+\w+[^{]*\{')
            segments = []
            for m in decl_pattern.finditer(_cleaned_code):
                name_m = re.search(r'contract\s+(\w+)', m.group(0))
                if not name_m:
                    continue
                cname = name_m.group(1)
                open_pos = m.end() - 1
                depth = 0
                close_pos = None
                for idx in range(open_pos, len(_cleaned_code)):
                    ch = _cleaned_code[idx]
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            close_pos = idx
                            break
                if close_pos is None:
                    continue
                start_pos = m.start()
                body_original = code[start_pos:close_pos + 1]
                segments.append((cname, body_original))

            header_match = re.search(r'(// SPDX-License-Identifier:[^\n]*\n)\s*(pragma solidity[^\n]*;)', code)
            if header_match:
                header = header_match.group(1) + header_match.group(2) + "\n"
            else:
                header = "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.19;\n"

            _k1s_keep = []
            for _k1s_m in re.finditer(r'^[ \t]*import\s[^;]*?["\']([^"\']+)["\'][^;]*;[ \t]*$', code, re.MULTILINE):
                if not _k1s_m.group(1).startswith('.'):
                    _k1s_keep.append(_k1s_m.group(0).strip())
            if _k1s_keep:
                header = header + chr(10).join(_k1s_keep) + chr(10)
            all_names = [seg_name for seg_name, _ in segments]
            if segments:
                for cname, body in segments:
                    other_refs = [
                        other for other in all_names
                        if other != cname and re.search(r'\b' + re.escape(other) + r'\b', body)
                    ]
                    import_lines = "".join(
                        f'import {{{other}}} from "./{other}.sol";\n' for other in other_refs
                    )
                    file_content = header + ("\n" + import_lines if import_lines else "") + "\n" + body + "\n"
                    target_path = os.path.join(src_dir, f"{cname}.sol")
                    with open(target_path, "w", encoding="utf-8") as f:
                        f.write(file_content)
                target_contract_name = all_names[-1]
            else:
                target_contract_name = contract_matches[-1]
                target_path = os.path.join(src_dir, f"{target_contract_name}.sol")
                with open(target_path, "w", encoding="utf-8") as f:
                    f.write(code)
        else:
            target_contract_name = contract_match.group(1)
            target_filename = f"{target_contract_name}.sol"
            target_path = os.path.join(src_dir, target_filename)
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(code)
        poc_paths = sorted(set(
            glob.glob(os.path.join(audit_path(audit_id), "verify_poc*.sol"))
            + glob.glob(os.path.join(audit_path(audit_id), "*.t.sol"))
        ))
    else:
        for sol_file in glob.glob(os.path.join(audit_path(audit_id), "*.sol")):
            fname = os.path.basename(sol_file)
            if ".t." in fname or fname == "fix.sol" or fname.startswith("verify_poc") or fname.startswith("invariant_test") or fname.startswith("Mock") or "Handler" in fname or "Invariant" in fname:
                continue
            shutil.copy(sol_file, os.path.join(src_dir, fname))
        poc_paths = sorted(glob.glob(os.path.join(audit_path(audit_id), "verify_poc*.sol")))
    poc_paths = _filter_poc_paths_by_fix_manifest(audit_id, poc_paths)
    extra_test_files = []
    for pattern in ["*Handler.sol", "*Invariants.t.sol", "*Invariants.sol", "Mock*.sol"]:
        extra_test_files += glob.glob(os.path.join(audit_path(audit_id), pattern))
    extra_test_files = sorted(set(extra_test_files) - set(poc_paths))
    poc_paths = poc_paths + extra_test_files
    _k1c_dropped = []
    if mode == "poc":
        poc_paths, _k1c_dropped = _k1c_filter_for_poc(poc_paths)
        if _k1c_dropped:
            logger.warning(f"K1-C: /run_poc excluded invariant files {_k1c_dropped} for {audit_id}")
    if not poc_paths:
        for stage in ["invariant_test", "fix"]:
            manifest_path = os.path.join(audit_path(audit_id), f"{stage}_files.json")
            if os.path.exists(manifest_path):
                try:
                    with open(manifest_path, "r", encoding="utf-8") as f:
                        names = json.load(f)
                    candidate = [os.path.join(audit_path(audit_id), n) for n in names
                                 if os.path.exists(os.path.join(audit_path(audit_id), n))]
                    if candidate:
                        poc_paths = candidate
                        break
                except Exception:
                    logger.exception(f"Failed to read manifest {manifest_path}")
            p2 = os.path.join(audit_path(audit_id), f"{stage}.sol")
            if os.path.exists(p2):
                poc_paths = [p2]
                break
    if not poc_paths:
        return False, ("No runnable test/PoC (.sol) file yet. "
                        "Run VERIFY-EXTERNAL, INVARIANT-TEST, or FIX first "
                        "until it produces a Solidity code block.")
    copied_names = []
    for poc_path in poc_paths:
        with open(poc_path, "r", encoding="utf-8") as f:
            poc_code = f.read()
        original_name = os.path.basename(poc_path)
        if original_name.endswith(".t.sol") or "test" in original_name.lower() or "invariant" in original_name.lower() or "poc" in original_name.lower() or "verify" in original_name.lower():
            dest_path = os.path.join(test_dir, original_name)
        else:
            dest_path = os.path.join(test_dir, original_name)
        with open(dest_path, "w", encoding="utf-8") as f:
            f.write(poc_code)
        copied_names.append(original_name)
    real_test_found = False
    for fname in os.listdir(test_dir):
        if not fname.endswith(".sol"):
            continue
        try:
            with open(os.path.join(test_dir, fname), "r", encoding="utf-8", errors="ignore") as f:
                if re.search(r"contract\s+\w+\s+is\s+.*Test", f.read()):
                    real_test_found = True
                    break
        except Exception:
            pass
    if not real_test_found:
        return False, (
            "Support files (Handler/Mock) were copied, BUT no real test file "
            "(a contract that 'is Test') was found in foundry_runner/test/. "
            "The test file name may not match the expected pattern, or the "
            "test has not been generated yet. Check the audit folder and "
            "foundry_runner/test/ by hand before continuing."
        )
    _mock_warnings = _find_unguarded_mock_functions(test_dir)
    _k1c_info = ", ".join(copied_names)
    if _k1c_dropped:
        _k1c_info += " (excluded from run_poc: " + ", ".join(_k1c_dropped) + ")"
    return True, _k1c_info, _mock_warnings


def run_forge_test(audit_id, fuzz=False, match_contract=None, mode=None):
    ok, info, _unused_prep_warnings = _prepare_foundry_target(audit_id, mode=mode)
    if not ok:
        return {"ok": False, "error": info}

    cmd = [FOUNDRY_BIN, "test"]
    if match_contract:
        cmd += ["--match-contract", match_contract]
    _extra_env = None
    if fuzz:
        _extra_env = os.environ.copy()
        _extra_env["FOUNDRY_INVARIANT_RUNS"] = str(FUZZ_INVARIANT_RUNS)
    cmd += ["--force"]
    cmd += ["-vv"]

    try:
        result = subprocess.run(
            cmd, cwd=FOUNDRY_DIR, capture_output=True, text=True, timeout=900,
            env=_extra_env
        )
        output = (result.stdout or "") + "\n" + (result.stderr or "")
        category, fail_detail = classify_forge_output(output, audit_id)
        passed = (result.returncode == 0) and (category == "PASSED")
        return {
            "ok": passed,
            "output": output[-20000:],
            "source_used": info,
            "category": category,
            "fail_detail": fail_detail,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Timeout 900s - possibly an infinite loop or a test that is too heavy."}
    except Exception as e:
        logger.exception(f"Failed to run forge test for {audit_id}")
        return {"ok": False, "error": f"Internal error: {e}"}
