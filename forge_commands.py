import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
import glob
from datetime import datetime
from ai_client import CF_ACCOUNT_ID, OPENROUTER_MODEL_PRIMARY, call_hermes_api
from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner
from audit_helpers import _k1a2_extra_files, _rule_total_supply, _multisig_context_hint, _format_invariant_checklist, _extract_contract_name
from run_helpers import _log_perf, _find_poc_sol_path, _find_poc_sol_paths_for_run_poc, _extract_contract_names_for_run_poc, _format_test_checklist_detailed
from forge_exec import FOUNDRY_BIN, FUZZ_INVARIANT_RUNS, _filter_poc_paths_by_fix_manifest, _prepare_foundry_target, run_forge_test
from poc_lessons import POC_LESSONS_PATH, POC_LESSONS_MAX, POC_LESSONS_INJECT_N, _load_poc_lessons, _record_poc_lesson, _build_poc_lessons_prompt_snippet
from code_checks import _FOREIGN_SCRIPT_PATTERN, _K1G_CN, _extract_bare_file_blocks, extract_solidity_blocks, k1g_guard_blocks, _k1c_filter_for_poc, _scan_precondition_antipatterns, _observe_wider_pattern, _detect_target_redefinition, _needs_regenerate, _has_cjk_leak
from report_utils import _split_bounty_report_and_note, _clean_client_report, _extract_relevant, _suggest_success, _detect_poc_semantic_drift, _detect_unexpected_revert_fails, classify_poc_tests
from solidity_utils import _sanitize_finding_id, _sanitize_solidity_output, _dedupe_spdx_pragma_duplicates, _find_unguarded_mock_functions, _check_missing_target_contract, check_duplicate_functions, _detect_special_components, _diagnose_compile_error, _extract_contract_name_from_code, _extract_solidity_from_draft_md, _sanitize_code_prefix, _check_poc_markdown_contamination
from forge_runner import FOUNDRY_DIR, _is_revert_in_scope, k1e_extract_compile_detail, classify_forge_output, _format_forge_status
from bot_state import pending_code, pending_sessions, pending_batch_confirm, pending_poc_negatif, pending_poc_retry_approval, pending_chat, pending_freeform_answer, pending_external, pending_verify_code, pending_delete_confirm, pending_manual
from auth import ADMIN_CHAT_IDS, is_authorized
from poc_retry import _generate_poc_retry_draft
import logging

logger = logging.getLogger(__name__)


async def run_poc(update, context):
    if not context.args:
        await update.message.reply_text("Format: /run_poc <audit_id>")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    await update.message.reply_text(f"Running forge test for {aid}... (can take up to 3 minutes)")
    
    sol_path = f"{_paths.FOUNDRY_DIR}/src/{aid.split('-')[-1]}.sol"
    import glob
    sol_files = glob.glob(f"{_paths.FOUNDRY_DIR}/src/*.sol")
    if sol_files:
        sol_path = sol_files[0]
        dup_warnings = check_duplicate_functions(sol_path)
        if dup_warnings:
            warning_lines = "\n".join(
                f"⚠️ {sig} — didefinisikan di baris {l1} dan {l2}" for sig, l1, l2 in dup_warnings
            )
            await update.message.reply_text(
                f"⚠️ Possible duplicate functions detected before compiling:\n{warning_lines}\n\n"
                f"This is automatic text-pattern detection (not a full parser), so check manually. "
                f"Compilation will still run below.",
                parse_mode="HTML"
            )
    
    _poc_contract = _extract_contract_names_for_run_poc(); res = run_forge_test(aid, fuzz=False, match_contract=_poc_contract, mode="poc")
    if "error" in res:
        await update.message.reply_text(f"❌ Failed: {res['error']}")
        return
    status, status_note = _format_forge_status(res)
    result_md = (
        f"# PoC Execution Result - {aid}\n\n"
        f"Status: {status}\n"
        f"Source: {res['source_used']}\n"
        f"Timestamp: {datetime.now().isoformat()}\n\n"
        f"## Output\n```\n{res['output']}\n```\n"
    )
    save_stage(aid, "poc_result", result_md)
    escaped_output = (res['output'][-2500:]
                       .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    escaped_status_note = status_note.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    _checklist = _format_test_checklist_detailed(res['output'])
    escaped_checklist = _checklist.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    checklist_block_md = ""
    if _checklist:
        checklist_block_md = (chr(10) + "## Ringkasan test" + chr(10) + _checklist + chr(10) + chr(10) + LEGEND_POC_MD + chr(10))
    poc_report_md = (
        "# PoC Result - " + aid + chr(10) + chr(10) +
        "Status: " + status + chr(10) +
        status_note + chr(10) +
        checklist_block_md + chr(10) +
        "## Output Lengkap forge test" + chr(10) + "```" + chr(10) + res['output'] + chr(10) + "```" + chr(10)
    )
    poc_report_path = f"/tmp/{aid}_poc_result_{int(time.time())}.md"
    with open(poc_report_path, "w", encoding="utf-8") as _poc_f:
        _poc_f.write(poc_report_md)
    with open(poc_report_path, "rb") as _poc_doc:
        await update.message.reply_document(
            document=_poc_doc,
            filename=f"{aid}_poc_result.md",
            caption=f"{status} - PoC result for {aid} (also saved in stage 'poc_result')."
        )
    _retry_names = _detect_unexpected_revert_fails(res['output'])
    if _retry_names:
        _sol_path_retry = _find_poc_sol_path()
        if _sol_path_retry:
            _retry_key_ok = []
            for _n in _retry_names:
                _cnt = load_stage(aid, "poc_retry_" + _n)
                _cnt_val = int(_cnt) if _cnt and _cnt.isdigit() else 0
                if _cnt_val < 2:
                    _retry_key_ok.append(_n)
            if _retry_key_ok:
                await update.message.reply_text(
                    "🔁 Detected " + str(len(_retry_key_ok)) + " FAILED tests of type "
                    "'unexpected revert' (kemungkinan PoC salah desain). "
                    "Menyusun draft perbaikan otomatis..."
                )
                try:
                    _draft_text = await _generate_poc_retry_draft(
                        aid, _retry_key_ok, _sol_path_retry, res['output']
                    )
                    _draft_path = os.path.join(audit_path(aid), "poc_retry_draft.md")
                    with open(_draft_path, "w", encoding="utf-8") as _df:
                        _df.write(_draft_text)
                    chat_id_retry = update.effective_chat.id
                    pending_poc_retry_approval[chat_id_retry] = {
                        "aid": aid, "draft_path": _draft_path,
                        "failed_tests": _retry_key_ok, "sol_path": _sol_path_retry,
                    }
                    with open(_draft_path, "rb") as _doc_retry:
                        await update.message.reply_document(
                            document=_doc_retry,
                            filename="poc_retry_draft.md",
                            caption="📄 PoC fix draft for: " + ", ".join(_retry_key_ok) + "\n\n"
                                    "Reply 'yes' / 'continue' to apply + rerun /run_poc, "
                                    "or 'no' to cancel (handle manually)."
                        )
                except Exception:
                    logger.exception("Failed to generate PoC retry draft for " + aid)
                    await update.message.reply_text(
                        "⚠️ Failed to prepare the automatic fix draft. Handle manually."
                    )
            else:
                _skipped_names = [n for n in _retry_names if n not in _retry_key_ok]
                if _skipped_names:
                    await update.message.reply_text(
                        "⚠️ These tests reached the limit of 2 automatic fix "
                        "attempts and will not be retried - handle manually: "
                        + ", ".join(_skipped_names)
                    )


async def run_fuzz(update, context):
    if not context.args:
        await update.message.reply_text("Format: /run_fuzz <audit_id>")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    await update.message.reply_text(f"Running invariant test verification ({FUZZ_INVARIANT_RUNS} runs, post-fix) for {aid}... (can take up to 5 minutes)")
    _prep_ok, _prep_info, _prep_warnings = _prepare_foundry_target(aid)
    if not _prep_ok:
        await update.message.reply_text(f"❌ Failed: {_prep_info}")
        return
    if _prep_warnings:
        _warn_lines = chr(10).join(f"- {cn}.{fn}()" for cn, fn in _prep_warnings)
        await update.message.reply_text(
            "⚠️ WARNING: found state-changing functions in a Mock contract that are NOT guarded by any handler_xxx "
            "(the fuzzer can call them with extreme values, possibly making other invariants fail falsely):" + chr(10) +
            _warn_lines + chr(10) + chr(10) +
            "This is not a bug in the target contract, but a gap in the test setup. Continuing with the test.\n" +
            "Note: this warning covers ALL .sol files in the test folder, including ones that may NOT be deployed in this contract run."
        )
    if _check_missing_target_contract(os.path.join(FOUNDRY_DIR, "test")):
        await update.message.reply_text(
            "⚠️ WARNING: no targetContract(...) call found in any test file. "
            "This means the fuzzer CAN call any function on any deployed contract "
            "DIRECTLY (raw path), even if a handler_xxx with clamping exists - a handler only adds "
            "an alternative path, it does NOT close the raw path. The PASS/FAIL result of this invariant test may "
            "not represent a scenario that is truly restricted to the handler path."
        )
    _inv_contract = _extract_contract_name(["Invariants"]); res = run_forge_test(aid, fuzz=True, match_contract=_inv_contract)
    if "error" in res:
        await update.message.reply_text(f"❌ Failed: {res['error']}")
        return
    MAX_FUZZ_RETRY = 2
    fuzz_attempt = 0
    ai_call_failed = False
    ai_failure_reason = ""
    while res.get("category") == "COMPILE_ERROR" and fuzz_attempt < MAX_FUZZ_RETRY:
        fuzz_attempt += 1
        ai_call_failed = False
        await update.message.reply_text(f"⚠️ Compile error in the fuzz test. Trying an automatic fix (Attempt {fuzz_attempt}/{MAX_FUZZ_RETRY})...")
        
        fail_detail = res.get("fail_detail", "Unknown compile error")
        _record_poc_lesson(aid, "fuzz", fail_detail, context="fuzz")
        
        test_files_content = []
        _k1a2_pat = ["verify_poc*.sol", "*Handler.sol", "*Invariants.t.sol", "*Invariants.sol", "Mock*.sol"]
        try:
            for _k1a2_n, _k1a2_c in _k1a2_extra_files(audit_path(aid), str(fail_detail) + chr(10) + str(res.get("output", "")), _k1a2_pat):
                test_files_content.append(f"// FILE: {_k1a2_n}" + chr(10) + _k1a2_c)
                logger.warning(f"K1-A2: file {_k1a2_n} added to the retry prompt because a compiler error names it (audit {aid})")
        except Exception:
            logger.exception("K1-A2: failed to add file from error message")
        for pattern in ["verify_poc*.sol", "*Handler.sol", "*Invariants.t.sol", "*Invariants.sol", "Mock*.sol"]:
            for fpath in sorted(glob.glob(os.path.join(audit_path(aid), pattern))):
                fname = os.path.basename(fpath)
                with open(fpath, "r", encoding="utf-8") as f:
                    test_files_content.append(f"// FILE: {fname}" + chr(10) + f.read())
        
        target_code = load_stage(aid, "code") or ""
        lessons_snippet = _build_poc_lessons_prompt_snippet()
        
        user_prompt = (
            f"Below are the fuzz test files that failed to compile, along with their target contract." + chr(10) +
            f"{lessons_snippet}" + chr(10) + chr(10) +
            f"Compiler Error Message:" + chr(10) + f"```" + chr(10) + f"{fail_detail}" + chr(10) + f"```" + chr(10) + chr(10) +
            f"Target Contract Code:" + chr(10) + f"```solidity" + chr(10) + f"{target_code}" + chr(10) + f"```" + chr(10) + chr(10) +
            f"Existing Test Files:" + chr(10) + chr(10).join(test_files_content) + chr(10) + chr(10) +
            f"Instructions: Fix the compile errors above. Return ALL test files that need changes using the marker `// FILE: filename.sol`. Do not return files that need no changes."
        )
        system_prompt = "You are an expert Solidity smart contract auditor and Foundry developer. Fix the compilation errors in the test files."
        
        try:
            ai_result = await call_hermes_api(system_prompt, user_prompt, audit_id=aid)
            if not ai_result or ai_result.startswith("[ERROR]"):
                ai_call_failed = True
                ai_failure_reason = ai_result or "The AI returned no response."
                break

            blocks = extract_solidity_blocks(ai_result)
            if not blocks:
                ai_call_failed = True
                ai_failure_reason = "The AI responded but no Solidity code block could be extracted."
                break

            _k1_new_files = []
            _k1_replaced = []
            _k1_dir = audit_path(aid)
            try:
                os.makedirs(os.path.join(_k1_dir, "attempts"), exist_ok=True)
                with open(os.path.join(_k1_dir, "attempts", f"fuzz_attempt_{fuzz_attempt}.md"), "w", encoding="utf-8") as _af:
                    _af.write(f"# fuzz attempt {fuzz_attempt}\n\n## prompt (ringkas)\n{user_prompt[:500]}\n\n## output mentah\n{ai_result}\n")
            except Exception:
                logger.exception("K1-A: failed to save attempt trace")
            try:
                _k1g2_b, _k1g2_rej, _k1g2_fo = k1g_guard_blocks(blocks, _k1_dir, str(fail_detail) + chr(10) + str(res.get("output", "")))
                blocks = _k1g2_b
                if _k1g2_rej:
                    await update.message.reply_text("Retry fuzz attempt " + str(fuzz_attempt) + ": block REJECTED by guard (file not overwritten): " + ", ".join(str(_n) + " [" + _r + "]" for _n, _r in _k1g2_rej))
            except Exception:
                logger.exception("K1-G2: run_fuzz guard failed, using the original block")
            for fname, code in blocks:
                _safe = os.path.basename(fname) if fname else ""
                if not _safe:
                    logger.warning(f"K1-A: blocks without a file name skipped (audit {aid}, attempt {fuzz_attempt})")
                    continue
                fpath = os.path.join(_k1_dir, _safe)
                if os.path.exists(fpath):
                    try:
                        os.makedirs(os.path.join(_k1_dir, "versions"), exist_ok=True)
                        shutil.copy2(fpath, os.path.join(_k1_dir, "versions", f"{_safe}.{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"))
                        _k1_replaced.append(_safe)
                    except Exception:
                        logger.exception(f"K1-A: failed to quarantine {_safe}")
                else:
                    _k1_new_files.append(_safe)
                with open(fpath, "w", encoding="utf-8") as f:
                    f.write(code)
            if _k1_new_files or _k1_replaced:
                await update.message.reply_text(
                    f"Retry fuzz attempt ke-{fuzz_attempt}: "
                    + (f"NEW file created (not overwriting): {', '.join(_k1_new_files)}. " if _k1_new_files else "")
                    + (f"file overwritten (old version in versions/): {', '.join(_k1_replaced)}." if _k1_replaced else "")
                )

            _prep_ok, _prep_info, _unused_retry_warnings = _prepare_foundry_target(aid)
            if not _prep_ok:
                ai_call_failed = True
                ai_failure_reason = "Failed to prepare the foundry target: " + str(_prep_info)
                break

            _inv_contract = _extract_contract_name(["Invariants"]) or _inv_contract
            res = run_forge_test(aid, fuzz=True, match_contract=_inv_contract)
            if "error" in res:
                ai_call_failed = True
                ai_failure_reason = res.get("error", "Unknown error in run_forge_test.")
                break
        except Exception as e:
            ai_call_failed = True
            ai_failure_reason = "Exception internal: " + type(e).__name__ + ": " + str(e)
            break

    if ai_call_failed and fuzz_attempt >= MAX_FUZZ_RETRY:
        await update.message.reply_text(
            f"WARNING: Automatic fixing STOPPED because the AI failed to respond (not because the Solidity code is wrong)." + chr(10) +
            f"Alasan:" + chr(10) + f"<pre>{ai_failure_reason[:1500]}</pre>" + chr(10) +
            f"Suggestion: try running /run_fuzz again in a moment.",
            parse_mode="HTML"
        )
        save_stage(aid, "fuzz_result", f"# Fuzz Test Failed - AI Provider Error" + chr(10) + chr(10) + f"```" + chr(10) + f"{ai_failure_reason}" + chr(10) + f"```")
        return
    elif res.get("category") == "COMPILE_ERROR" and fuzz_attempt >= MAX_FUZZ_RETRY:
        _record_poc_lesson(aid, "fuzz", res.get("fail_detail", "Unknown compile error"), context="fuzz")
        await update.message.reply_text(
            f"Compile failed after {MAX_FUZZ_RETRY}x automatic retries. MUST be reviewed manually." + chr(10) +
            f"Error terakhir:" + chr(10) + f"<pre>{res.get('fail_detail', 'Unknown error')[:1500]}</pre>",
            parse_mode="HTML"
        )
        save_stage(aid, "fuzz_result", f"# Fuzz Test Failed Compile - COMPILE ERROR" + chr(10) + chr(10) + "Fuzz runs: N/A (COMPILE ERROR, fuzz was not run)" + chr(10) + chr(10) + f"```" + chr(10) + f"{res.get('output', '')}" + chr(10) + f"```")
        return

    status, status_note = _format_forge_status(res)
    result_md = (
        f"# Fuzz Test Result - {aid}\n\n"
        f"Status: {status}\n"
        f"Source: {res['source_used']}\n"
        f"Fuzz runs: {FUZZ_INVARIANT_RUNS if res.get('category') != 'COMPILE_ERROR' else 'N/A (COMPILE ERROR, fuzz was not run)'}\n"
        f"Timestamp: {datetime.now().isoformat()}\n\n"
        f"## Output\n```\n{res['output']}\n```\n"
    )
    save_stage(aid, "fuzz_result", result_md)
    _checklist = _format_invariant_checklist(res['output'])
    checklist_block_md = ""
    if _checklist:
        checklist_block_md = (chr(10) + "## Ringkasan test" + chr(10) + _checklist + chr(10) + chr(10) + LEGEND_FUZZ_MD + chr(10))
    fuzz_report_md = (
        "# Fuzz Test Result - " + aid + chr(10) + chr(10) +
        "Status: " + status + chr(10) +
        status_note + chr(10) +
        checklist_block_md + chr(10) +
        "## Output Lengkap forge test" + chr(10) + "```" + chr(10) + res['output'] + chr(10) + "```" + chr(10)
    )
    fuzz_report_path = f"/tmp/{aid}_fuzz_result_{int(time.time())}.md"
    with open(fuzz_report_path, "w", encoding="utf-8") as _fuzz_f:
        _fuzz_f.write(fuzz_report_md)
    with open(fuzz_report_path, "rb") as _fuzz_doc:
        await update.message.reply_document(
            document=_fuzz_doc,
            filename=f"{aid}_fuzz_result.md",
            caption=f"{status} - fuzz test result for {aid} (also saved in stage 'fuzz_result')."
        )


async def run_invariant(update, context):
    if not context.args:
        await update.message.reply_text("Format: /run_invariant <audit_id>")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    await update.message.reply_text(f"Running invariant test for {aid}... (can take up to 3 minutes)")
    _prep_ok, _prep_info, _prep_warnings = _prepare_foundry_target(aid)
    if not _prep_ok:
        await update.message.reply_text(f"❌  Failed: {_prep_info}")
        return
    if _prep_warnings:
        _warn_lines = chr(10).join(f"- {cn}.{fn}()" for cn, fn in _prep_warnings)
        await update.message.reply_text(
            "⚠️ WARNING: found state-changing functions in a Mock contract that are NOT guarded by any handler_xxx "
            "(the fuzzer can call them with extreme values, possibly making other invariants fail falsely):" + chr(10) +
            _warn_lines + chr(10) + chr(10) +
            "This is not a bug in the target contract, but a gap in the test setup. Continuing with the test.\n" +
            "Note: this warning covers ALL .sol files in the test folder, including ones that may NOT be deployed in this contract run."
        )
    if _check_missing_target_contract(os.path.join(FOUNDRY_DIR, "test")):
        await update.message.reply_text(
            "⚠️ WARNING: no targetContract(...) call found in any test file. "
            "This means the fuzzer CAN call any function on any deployed contract "
            "DIRECTLY (raw path), even if a handler_xxx with clamping exists - a handler only adds "
            "an alternative path, it does NOT close the raw path. The PASS/FAIL result of this invariant test may "
            "not represent a scenario that is truly restricted to the handler path."
        )
    import glob as _glob
    inv_files = sorted(set(
        _glob.glob(os.path.join(FOUNDRY_DIR, "test", "*Invariants.sol"))
        + _glob.glob(os.path.join(FOUNDRY_DIR, "test", "*Invariants.t.sol"))
    ))
    match_contract = None
    for _inv_file in inv_files:
        try:
            with open(_inv_file, "r", encoding="utf-8", errors="ignore") as f:
                src = f.read()
            m_inv = re.search(r"contract\s+(\w+)\s+is\s+[\w\s,]*\bStdInvariant\b[\w\s,]*\bTest\b", src)
            if m_inv:
                match_contract = m_inv.group(1)
                break
            m = re.search(r"contract\s+(\w+)\s+is\s+[\w\s,]*\bTest\b", src)
            if m:
                match_contract = m.group(1)
                break
        except Exception:
            continue
    if not match_contract:
        await update.message.reply_text(
            "❌  No *Invariants.sol file found in foundry_runner/test/, "
            "or its contract name could not be detected. Make sure the invariant test file "
            "has been copied to foundry_runner/test/."
        )
        return
    res = run_forge_test(aid, fuzz=False, match_contract=match_contract)
    if "error" in res:
        await update.message.reply_text(f"❌  Failed: {res['error']}")
        return
    status, status_note = _format_forge_status(res)
    result_md = (
        f"# Invariant Test Result - {aid}\n\n"
        f"Status: {status}\n"
        f"Contract: {match_contract}\n"
        f"Source: {res['source_used']}\n"
        f"Timestamp: {datetime.now().isoformat()}\n\n"
        f"## Output\n```\n{res['output']}\n```\n"
    )
    save_stage(aid, "invariant_run_result", result_md)
    _checklist = _format_invariant_checklist(res['output'])
    checklist_block_md = ""
    if _checklist:
        checklist_block_md = (chr(10) + "## Ringkasan test" + chr(10) + _checklist + chr(10) + chr(10) + LEGEND_FUZZ_MD + chr(10))
    invariant_report_md = (
        "# Invariant Test Result - " + aid + chr(10) + chr(10) +
        "Status: " + status + chr(10) +
        "Contract: " + match_contract + chr(10) +
        status_note + chr(10) +
        checklist_block_md + chr(10) +
        "## Output Lengkap forge test" + chr(10) + "```" + chr(10) + res['output'] + chr(10) + "```" + chr(10)
    )
    invariant_report_path = f"/tmp/{aid}_invariant_result_{int(time.time())}.md"
    with open(invariant_report_path, "w", encoding="utf-8") as _inv_f:
        _inv_f.write(invariant_report_md)
    with open(invariant_report_path, "rb") as _inv_doc:
        await update.message.reply_document(
            document=_inv_doc,
            filename=f"{aid}_invariant_result.md",
            caption=f"{status} - invariant test result for {aid} (also saved in stage 'invariant_run_result')."
        )


LEGEND_POC_MD = ("ℹ️ Meaning of PoC results:\n✅ PASSED = the scenario in the test ran fully to its final state (assertions satisfied).\n❌ TEST FAILED (assertion) = the scenario ran fully but the final result did not match expectations.\n⚠️ TEST FAILED (unexpected revert) = the scenario stopped midway -> the PoC needs fixing, the finding is not yet proven either way.\n\n⚠️ IMPORTANT: what PASSED means depends on the TYPE of test. ATTACK PoC (exploit runs to the end without expectRevert on the exploit action) -> PASSED = the bug is CONFIRMED. FIX VERIFICATION PoC (uses vm.expectRevert() BEFORE the exploit action, proving it is blocked) -> PASSED = the fix WORKS, the bug cannot be exploited. Read the test function to know which one it is.\n")


LEGEND_FUZZ_MD = ("Meaning of invariant/fuzz test results:\n✅ PASSED = the rule was NEVER broken across thousands of random transaction combinations -> the contract is safe for this rule.\n❌ TEST FAILED (assertion) = the fuzzer FOUND a combination that breaks the rule -> the bug is CONFIRMED.\n⚠️ TEST FAILED (unexpected revert) = an unexpected transaction revert occurred during fuzzing -> usually a test setup problem, not a contract bug.\n")
