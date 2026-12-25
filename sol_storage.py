import paths as _paths
import logging, os, json, shutil, re
import glob
from datetime import datetime
from audit_storage import audit_path
from forge_exec import _filter_poc_paths_by_fix_manifest
from code_checks import extract_solidity_blocks
from solidity_utils import _sanitize_solidity_output
from hermes_integrity import _extract_function_body

logger = logging.getLogger(__name__)

_K1B_REPLACED = {}


def _k1b_archive(audit_id, name, stage_out):
    try:
        fp = os.path.join(audit_path(audit_id), name)
        if os.path.isfile(fp):
            vd = os.path.join(audit_path(audit_id), "versions")
            os.makedirs(vd, exist_ok=True)
            shutil.copy2(fp, os.path.join(vd, name + "." + datetime.now().strftime("%Y%m%d_%H%M%S_%f")))
            _K1B_REPLACED.setdefault((audit_id, stage_out), []).append(name)
    except Exception:
        logger.exception("K1-B: failed to quarantine " + str(name))


def _k1b_record(audit_id, stage_out, names):
    try:
        import hashlib
        d = audit_path(audit_id)
        files = []
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                with open(p, "rb") as bf:
                    b = bf.read()
                files.append({"name": n, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()})
        hp = os.path.join(d, stage_out + "_attempts.json")
        hist = []
        if os.path.exists(hp):
            try:
                with open(hp, "r", encoding="utf-8") as hf:
                    hist = json.load(hf)
            except Exception:
                hist = []
        if not isinstance(hist, list):
            hist = []
        hist.append({
            "attempt": len(hist) + 1,
            "time": datetime.now().isoformat(),
            "files": files,
            "replaced": _K1B_REPLACED.pop((audit_id, stage_out), []),
        })
        with open(hp, "w", encoding="utf-8") as hf:
            json.dump(hist, hf, indent=2, ensure_ascii=False)
    except Exception:
        logger.exception("K1-B: failed to write attempt history")


def save_sol_file(audit_id, stage_out, text):
    try:
        blocks = extract_solidity_blocks(text)
        if not blocks:
            return None, False
        named_blocks = [(fn, code) for fn, code in blocks if fn]
        unnamed_blocks = [code for fn, code in blocks if not fn]
        saved_paths = []
        all_saved_names = []
        any_fixed = False
        for filename, code in named_blocks:
            code, _fx = _sanitize_solidity_output(code)
            if _fx:
                any_fixed = True
            safe_name = os.path.basename(filename)
            file_path = os.path.join(audit_path(audit_id), safe_name)
            try:
                meta_path = os.path.join(audit_path(audit_id), ".source_stage.json")
                source_map = {}
                if os.path.exists(meta_path):
                    with open(meta_path, "r", encoding="utf-8") as mf:
                        source_map = json.load(mf)
                prev_stage = source_map.get(safe_name)
                if prev_stage and prev_stage != stage_out and os.path.exists(file_path):
                    logger.warning(
                        f"CROSS-STAGE OVERWRITE: {safe_name} for audit {audit_id} "
                        f"was written by stage '{prev_stage}', now overwritten "
                        f"by stage '{stage_out}'."
                    )
                source_map[safe_name] = stage_out
                with open(meta_path, "w", encoding="utf-8") as mf:
                    json.dump(source_map, mf)
            except Exception:
                logger.exception(f"Failed to check/write source_stage metadata for {audit_id}/{safe_name}")
            _k1b_archive(audit_id, safe_name, stage_out)
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(code)
            saved_paths.append(file_path)
            all_saved_names.append(safe_name)
        main_path = None
        def _is_valid_file_block(code):
            return bool(re.search(r'\bpragma\s+solidity\b', code)) and bool(
                re.search(r'\b(contract|interface|library)\s+\w+', code)
            )
        if unnamed_blocks:
            _sanitized = [_sanitize_solidity_output(c) for c in unnamed_blocks]
            unnamed_blocks = [c for c, _fx in _sanitized]
            if any(_fx for _c, _fx in _sanitized):
                any_fixed = True
            valid_blocks = [c for c in unnamed_blocks if _is_valid_file_block(c)]
            if len(valid_blocks) == 0:
                logger.warning(
                    f"ALL UNNAMED BLOCKS INVALID (not complete .sol files) for "
                    f"audit {audit_id} stage {stage_out} -- no {stage_out}.sol "
                    f"written, {len(unnamed_blocks)} snippet blocks discarded."
                )
            elif len(valid_blocks) == 1:
                main_path = os.path.join(audit_path(audit_id), f"{stage_out}.sol")
                _k1b_archive(audit_id, f"{stage_out}.sol", stage_out)
                with open(main_path, "w", encoding="utf-8") as f:
                    f.write(valid_blocks[0])
                all_saved_names.append(f"{stage_out}.sol")
            else:
                for idx, cand in enumerate(valid_blocks, start=1):
                    cand_path = os.path.join(audit_path(audit_id), f"{stage_out}_CANDIDATE_{idx}.sol")
                    with open(cand_path, "w", encoding="utf-8") as f:
                        f.write(cand)
                    all_saved_names.append(f"{stage_out}_CANDIDATE_{idx}.sol")
                logger.warning(
                    f"AMBIGUOUS UNNAMED BLOCKS: {len(valid_blocks)} valid code blocks without a "
                    f"'// FILE:' marker for audit {audit_id} stage {stage_out}. NOT "
                    f"auto-merged or auto-picked. Saved as "
                    f"{stage_out}_CANDIDATE_1.sol .. _{len(valid_blocks)}.sol -- "
                    f"MANUAL review is REQUIRED."
                )
        _k1b_record(audit_id, stage_out, all_saved_names)
        try:
            manifest_path = os.path.join(audit_path(audit_id), f"{stage_out}_files.json")
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(all_saved_names, f)
        except Exception:
            logger.exception(f"Failed to write manifest for {audit_id}/{stage_out}")
        if main_path:
            return main_path, any_fixed
        elif saved_paths:
            return saved_paths[0], any_fixed
        return None, False
    except Exception:
        logger.exception(f"Failed to extract .sol for {audit_id}/{stage_out}")
        return None, False


def _detect_poc_mismatch(audit_id, clean_code, old_code=None):
    try:
        poc_paths = sorted(set(
            glob.glob(os.path.join(audit_path(audit_id), "verify_poc*.sol"))
            + glob.glob(os.path.join(audit_path(audit_id), "*.t.sol"))
        ))
        poc_paths = _filter_poc_paths_by_fix_manifest(audit_id, poc_paths)
        if not poc_paths:
            return "", {}
        new_func_names = set(re.findall(r'\bfunction\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(', clean_code))
        skip_calls = {
            "prank", "startPrank", "stopPrank", "expectRevert", "warp", "roll",
            "deal", "assume", "expectEmit", "mockCall", "label", "recordLogs",
            "getRecordedLogs", "assertEq", "assertTrue", "assertFalse", "assertLe",
            "assertGe", "assertLt", "assertGt", "encodePacked", "keccak256",
            "mint", "approve", "balanceOf",
        }
        mismatches = {}
        for poc_path in poc_paths:
            try:
                with open(poc_path, "r", encoding="utf-8") as f:
                    poc_text = f.read()
            except Exception:
                continue
            called = set(re.findall(r'\.\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\(', poc_text))
            called -= skip_calls
            missing = {m for m in (called - new_func_names) if len(m) > 2}
            if missing:
                mismatches[os.path.basename(poc_path)] = missing
        body_changed = {}
        if old_code:
            for poc_path in poc_paths:
                try:
                    with open(poc_path, "r", encoding="utf-8") as f:
                        poc_text = f.read()
                except Exception:
                    continue
                called = set(re.findall(r'\.\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\(', poc_text))
                called -= skip_calls
                still_present = {m for m in (called & new_func_names) if len(m) > 2}
                changed_here = set()
                for fname in still_present:
                    body_old = _extract_function_body(old_code, fname)
                    body_new = _extract_function_body(clean_code, fname)
                    if body_old is not None and body_new is not None and body_old != body_new:
                        changed_here.add(fname)
                if changed_here:
                    body_changed[os.path.basename(poc_path)] = changed_here
        if not mismatches and not body_changed:
            return "", {}
        combined_mismatch = {}
        for _f, _names in mismatches.items():
            combined_mismatch.setdefault(_f, set()).update(_names)
        for _f, _names in body_changed.items():
            combined_mismatch.setdefault(_f, set()).update(_names)
        lines = ["\u26a0\ufe0f Possible MISMATCH detected between the old PoC and the fixed code:\n"]
        for poc_file, missing in mismatches.items():
            names_str = ", ".join(sorted(missing)[:8])
            lines.append(f"- {poc_file} calls functions that no longer exist in the new code: {names_str}")
        for poc_file, changed in body_changed.items():
            names_str = ", ".join(sorted(changed)[:8])
            lines.append(
                f"- {poc_file} calls functions whose NAME still exists but whose BODY "
                f"changed: {names_str} (old PoC assertions may no longer "
                f"match the new logic - a manual check is REQUIRED, do not rely only on "
                f"a successful compile)."
            )
        lines.append(
            "\nPossible cause: functions were removed or renamed during the fix (redesign). "
            "The old PoC may need a manual update before /run_poc can compile. "
            "(Simple pattern-matching detection, false positives are possible - check by hand first.)"
        )
        try:
            with open(_paths.os.path.join(_paths.DATA_DIR, "fix_pattern_log.jsonl"), "a", encoding="utf-8") as _lf:
                _lf.write(json.dumps({
                    "stage": "tahap4_detect_poc_mismatch",
                    "audit_id": audit_id,
                    "timestamp": datetime.now().isoformat(),
                    "mismatches": {k: sorted(v) for k, v in mismatches.items()},
                    "body_changed": {k: sorted(v) for k, v in body_changed.items()},
                }) + "\n")
        except Exception:
            logger.exception("Failed to write fix_pattern_log.jsonl (tahap4)")
        return "\n".join(lines) + "\n", combined_mismatch
    except Exception:
        logger.exception(f"Failed to detect PoC mismatch for {audit_id}")
        return "", {}
