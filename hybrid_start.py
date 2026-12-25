import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
import hermes_coverage_guard
import glob
from datetime import datetime
import httpx
from perf_report import generate_perf_report
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, MessageHandler, filters, ApplicationHandlerStop
from hermes_hybrid import HermesSession, FieldKind, SessionState
from dotenv import load_dotenv
import ai_client
from ai_client import CF_ACCOUNT_ID, OPENROUTER_MODEL_PRIMARY, call_hermes_api
import ai_judge
from ai_judge import _ai_corroborate_finding, _suggest_fokus
import audit_storage
from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner
import audit_helpers
from audit_helpers import _k1a2_extra_files, _rule_total_supply, _multisig_context_hint, _format_invariant_checklist, _extract_contract_name
import run_helpers
from run_helpers import _log_perf, _find_poc_sol_path, _find_poc_sol_paths_for_run_poc, _extract_contract_names_for_run_poc, _format_test_checklist_detailed
import forge_exec
from forge_exec import FOUNDRY_BIN, FUZZ_INVARIANT_RUNS, _filter_poc_paths_by_fix_manifest, _prepare_foundry_target, run_forge_test
import poc_draft
from poc_draft import POC_STATIC_CHECKLIST, _ai_crosscheck_poc_intent, _generate_poc_draft, _generate_poc_negatif_draft
import sol_storage
from sol_storage import _K1B_REPLACED, _k1b_archive, _k1b_record, save_sol_file, _detect_poc_mismatch
import poc_lessons
from poc_lessons import POC_LESSONS_PATH, POC_LESSONS_MAX, POC_LESSONS_INJECT_N, _load_poc_lessons, _record_poc_lesson, _build_poc_lessons_prompt_snippet
import stats
from stats import VALIDITY_LOG_PATH, _tu_entry_ts_after, token_usage_cmd, _append_validity_log, validity_stats
import code_checks
from code_checks import _FOREIGN_SCRIPT_PATTERN, _K1G_CN, _extract_bare_file_blocks, extract_solidity_blocks, k1g_guard_blocks, _k1c_filter_for_poc, _scan_precondition_antipatterns, _observe_wider_pattern, _detect_target_redefinition, _needs_regenerate, _has_cjk_leak
import command_handlers
from command_handlers import start, help_cmd, panduan, skills
import report_utils
from report_utils import _split_bounty_report_and_note, _clean_client_report, _extract_relevant, _suggest_success, _detect_poc_semantic_drift, _detect_unexpected_revert_fails, classify_poc_tests
import solidity_utils
from solidity_utils import _sanitize_finding_id, _sanitize_solidity_output, _dedupe_spdx_pragma_duplicates, _find_unguarded_mock_functions, _check_missing_target_contract, check_duplicate_functions, _detect_special_components, _diagnose_compile_error, _extract_contract_name_from_code, _extract_solidity_from_draft_md, _sanitize_code_prefix, _check_poc_markdown_contamination
import forge_runner
from forge_runner import FOUNDRY_DIR, _is_revert_in_scope, k1e_extract_compile_detail, classify_forge_output, _format_forge_status
import formatting
from formatting import _strip_internal_markers, markdown_to_html, chunk_send, html_balanced, _clean_cell_stripfmt, strip_audit_style_formatting, safe_reply_html
from hermes_integrity import _scan_poc_target_integrity, _sync_fix_to_src, _has_trailing_garbage_after_last_brace, _extract_function_body
from skill_prompts import HERMES_DIR, read_skill, SKILL_MARKER, get_skill_for_mode, read_soul, PREFILL_RULES, _prefill_hint, _contradiction_warnings, _P2_LOGGED, _session_contradiction_notes, _find_field_context, _ask_next_field, build_system_prompt, _save_prompt_snapshot
from bot_state import pending_code, pending_sessions, pending_batch_confirm, pending_poc_negatif, pending_poc_retry_approval, pending_chat, pending_freeform_answer, pending_external, pending_verify_code, pending_delete_confirm, pending_manual
from manual_chat import _manual_other_active, manual_tools, manual_capture, done_manual, _chat_lain, chat_capture, kirim_chat, done_chat, show_manual, cancel_manual, MANUAL_MAX_FILE
from basic_commands import verify_code_buffer, text_buffer, code_buffer, _get_fix_status_warning, new_audit, done_code, done_verify_code, done_fp_check, done_verify, _check_poc_gate, save_base, status, soul, callback
from auth import ADMIN_CHAT_IDS, is_authorized
from forge_commands import run_poc, run_fuzz, run_invariant, LEGEND_POC_MD, LEGEND_FUZZ_MD
import re as _re_dupcheck
from poc_approval import _run_tahap45_tahap6_flow, approve_poc_draft, reject_poc_draft, approve_poc_negatif, retry_poc_draft, DiffReviewError, _run_diff_review, _run_tahap6_diff_review_flow, diff_review
from audit_records import list_audits, delete_audit, log_validity, log_validity_auto, list_findings, perf_report_cmd
from poc_retry import _generate_poc_retry_draft
from audit_commands import audit_scope, invariant_define, audit_review, audit_invarianttest, fp_check, audit_verify, fp_check_external, review_external, verify_external, audit_fix, invariant_verify, monitor, client_report, bounty_submit, gov_scope, gov_audit, opsec_scope, opsec_audit, combined_report, generate_code
from catatan_commands import _catatan_folder, catatan_cmd, _catatan_status, fix_ok, cabut, chat_cmd, redo_cmd
from approve_commands import approve_and_send, approve_fix, sync_code
from hybrid_session import _execute_hybrid_session


async def start_hybrid_mode(update, context, mode, skill_name, stage_out, label,
                             extra_context_stages=None, template="2A"):
    if not context.args:
        await update.message.reply_text(f"Format: /{label} <audit_id>")
        return
    aid = context.args[0]
    chat_id = update.effective_chat.id
    if not is_authorized(aid, chat_id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return

    code = load_stage(aid, "code")
    if code is None:
        await update.message.reply_text(f"Audit {aid} was not found or has no code yet.")
        return

    if mode == "FIX":
        existing_base = load_stage(aid, "code_base")
        if existing_base != code:
            save_stage(aid, "code_base", code)
    session = HermesSession(audit_id=aid, mode=mode, template=template, storage_path=AUDITS_DIR)
    session._check_hook = _session_contradiction_notes
    session.autofill_from_storage()
    try:
        import state_manager as _sm
        _state = _sm.load_state(aid)
        _master_path = os.path.join(_sm._audit_dir(aid), "contract_master", "TreasuryDAO.sol")
        _master_code = ""
        if os.path.exists(_master_path):
            with open(_master_path, "r", encoding="utf-8") as _mf:
                _master_code = _mf.read()
        _state_text = json.dumps(_state, indent=2, ensure_ascii=False)
        _state_manager_payload = (
            "=== STATE MANAGER -- SOURCE OF TRUTH (MUST BE USED AS THE PRIMARY SOURCE) ===\n"
            "The finding and invariant statuses below are the VERIFIED FINAL STATE.\n"
            "DO NOT use statuses from history stages (review/verify/fix) if they conflict.\n\n"
            + _state_text + "\n\n"
            + "=== CONTRACT MASTER -- VERIFIED FINAL CODE ===\n"
            + _master_code + "\n"
            + "=== END OF STATE MANAGER ==="
        )
        session.set_field("STATE_MANAGER_DATA", _state_manager_payload, source="auto")
    except Exception as _e:
        session.set_field("STATE_MANAGER_DATA",
            "=== STATE MANAGER -- ERROR: " + str(_e) + " ===\n"
            "Continue with the normal history stages, but warn the user.", source="auto")
    if code:
        from static_analysis_state import (
            load_status as _load_sa_status,
            record_result as _record_sa_result,
            tool_summary as _sa_tool_summary,
            sync_report_text as _sync_sa_report_text,
        )

        _audit_dir = audit_path(aid)
        _static_state = _load_sa_status(_audit_dir, code)
        _static_modes = (
            "SCOPE", "REVIEW-AUDIT", "INVARIANT-DEFINE",
            "INVARIANT-TEST", "GOV-AUDIT", "OPSEC-AUDIT",
        )

        if mode in _static_modes:
            for _tool in ("slither", "aderyn"):
                if _static_state["tools"][_tool]["status"] != "SUCCESS":
                    try:
                        if _tool == "slither":
                            from slither_runner import run as _runner
                        else:
                            from aderyn_runner import run as _runner
                        _runner_result = _runner(code, aid)
                    except Exception as _exc:
                        _runner_result = {
                            "success": False,
                            "summary": (
                                f"{_tool.upper()} FAILED: "
                                f"{type(_exc).__name__}: {_exc}"
                            ),
                            "error": str(_exc),
                            "returncode": None,
                        }

                    try:
                        _static_state = _record_sa_result(
                            _audit_dir, code, _tool, _runner_result
                        )
                    except Exception:
                        logger.exception(
                            "Failed to save the static analysis manifest %s for %s",
                            _tool, aid,
                        )

                _static_state = _load_sa_status(_audit_dir, code)
                _summary = _sa_tool_summary(_static_state, _tool)
                save_stage(
                    aid,
                    "pre_audit_summary" if _tool == "slither" else "aderyn_summary",
                    _summary,
                )
                session.set_field(
                    "PRE_AUDIT_SUMMARY" if _tool == "slither" else "ADERYN_SUMMARY",
                    _summary,
                    source="auto",
                )

        if mode in ("SCOPE", "INVARIANT-DEFINE", "REVIEW-AUDIT",
                    "GOV-AUDIT", "OPSEC-AUDIT"):
            _static_state = _load_sa_status(_audit_dir, code)
            for _stage_name in ("scope", "invariant_list"):
                _old_text = load_stage(aid, _stage_name)
                if _old_text:
                    _new_text = _sync_sa_report_text(_old_text, _static_state)
                    if _new_text != _old_text:
                        save_stage(aid, _stage_name, _new_text)
    if mode == "REVIEW-AUDIT" and code:
        cached_dhl = load_stage(aid, "defihacklabs_reference")
        if cached_dhl and cached_dhl != "not run yet":
            session.set_field("DEFIHACKLABS_REFERENCE", cached_dhl, source="auto")
        else:
            scope_text = load_stage(aid, "scope")
            if not scope_text:
                dhl_msg = "SCOPE has not been run, so DeFiHackLabs references cannot be searched automatically."
                save_stage(aid, "defihacklabs_reference", dhl_msg)
                session.set_field("DEFIHACKLABS_REFERENCE", dhl_msg, source="auto")
            else:
                from defihacklabs_runner import extract_categories_from_scope, run as _run_dhl
                categories = extract_categories_from_scope(scope_text)
                categories_lower = [c.lower() for c in categories]
                dhl_summary = _run_dhl(categories_lower, aid)
                if dhl_summary:
                    save_stage(aid, "defihacklabs_reference", dhl_summary)
                    session.set_field("DEFIHACKLABS_REFERENCE", dhl_summary, source="auto")
    if mode == "SCOPE" and code:
        cached_cg = load_stage(aid, "call_graph")
        _cg_bad = ("", "not run yet", "not available yet")
        if (cached_cg and cached_cg.strip().lower() not in _cg_bad
                and not cached_cg.startswith("CALL GRAPH FAILED")):
            session.set_field("CALL_GRAPH", cached_cg, source="auto")
        else:
            from call_graph_runner import run as _run_call_graph
            call_graph_summary = _run_call_graph(code, aid)
            if call_graph_summary:
                if not call_graph_summary.startswith("CALL GRAPH FAILED"):
                    save_stage(aid, "call_graph", call_graph_summary)
                session.set_field("CALL_GRAPH", call_graph_summary, source="auto")
    if mode == "GOV-AUDIT":
        cached_market = load_stage(aid, "gov_market_data")
        if cached_market:
            session.set_field("GOV_MARKET_DATA_INPUT", cached_market, source="auto")

    if extra_context_stages:
        for st in extra_context_stages:
            prev = load_stage(aid, st)
            if not prev:
                continue
            if st == "scope":
                session.set_field("PETA_SCOPE_CALL_GRAPH", prev, source="auto")
                session.set_field("HASIL_SCOPE", prev, source="auto")
            elif st == "invariant_list":
                session.set_field("HASIL_INVARIANT_DEFINE", prev, source="auto")
            elif st == "invariant_test":
                session.set_field("HASIL_INVARIANT_TEST", prev, source="auto")
            elif st in ("fuzz_result", "invariant_run_result"):
                session.set_field("HASIL_RUN_FUZZ", prev, source="auto")
            elif st == "gov_scope":
                _prev_for_ctx = strip_audit_style_formatting(prev) if "SCOPE" in mode else prev
                _gov_scope_note = (
                    " DO NOT COPY THE FORMAT/STYLE OF THIS REPORT (ID/Severity/"
                    "Capital-cost tables, prioritized recommendations) IN YOUR CURRENT "
                    "OUTPUT - that is ONLY relevant to audit modes, not to the "
                    "scope/mapping mode you are running."
                    if "SCOPE" in mode else ""
                )
                session.set_field("HASIL_GOV_SCOPE",
                    f"=== GOV-SCOPE (STATUS: DONE/FINAL - MUST BE USED AS THE PRIMARY SOURCE, "
                    f"DO NOT ASK FOR THIS DATA AGAIN. NOTE: this is model output, not a code fact. Check numbers, function names, and compile status against the code. If they differ, the code wins and you must state the difference.{_gov_scope_note}) ===\n{_prev_for_ctx}\n=== END OF GOV-SCOPE ===",
                    source="auto")
            elif st == "gov_audit":
                _gov_audit_note = (
                    " DO NOT COPY THE FORMAT/STYLE OF THIS REPORT (ID/Severity/"
                    "Capital-cost tables, prioritized recommendations) IN YOUR CURRENT "
                    "OUTPUT - that is ONLY relevant to audit modes, not to the "
                    "scope/mapping mode you are running."
                    if "SCOPE" in mode else ""
                )
                _prev_for_ctx = strip_audit_style_formatting(prev) if "SCOPE" in mode else prev
                session.set_field("TEMUAN_GOV_AUDIT",
                    f"=== GOV-AUDIT (STATUS: DONE/FINAL - MUST BE USED AS THE PRIMARY SOURCE "
                    f"FOR TREASURY/TVL/GOVERNANCE DATA, DO NOT ASK FOR THIS DATA AGAIN, "
                    f"DO NOT ASSUME GOV-AUDIT IS UNFINISHED. NOTE: this is model output, not a code fact. Check numbers, function names, and compile status against the code. If they differ, the code wins and you must state the difference.{_gov_audit_note}) ===\n{_prev_for_ctx}\n=== END OF GOV-AUDIT ===",
                    source="auto")
            elif st == "opsec_scope":
                session.set_field("TEMUAN_OPSEC_SCOPE",
                    f"=== OPSEC-SCOPE (STATUS: DONE/FINAL - MUST BE USED AS THE PRIMARY SOURCE, "
                    f"DO NOT ASK FOR THIS DATA AGAIN. NOTE: this is model output, not a code fact. Check numbers, function names, and compile status against the code. If they differ, the code wins and you must state the difference.) ===\n{prev}\n=== END OF OPSEC-SCOPE ===",
                    source="auto")
            elif st == "opsec_audit":
                session.set_field("TEMUAN_OPSEC_AUDIT", prev, source="auto")
            elif st == "review":
                session.set_field("TEMUAN_TEMPLATE_A", prev, source="auto")
            elif st == "fp_check":
                session.set_field("HASIL_FP_CHECK", prev, source="auto")
            elif st == "verify":
                session.set_field("HASIL_VERIFY", prev, source="auto")
            elif st == "poc_result":
                session.set_field("HASIL_POC_RESULT", prev, source="auto")
            elif st == "fix":
                session.set_field("HASIL_FIX_HISTORY", prev, source="auto")
            elif st == "state_manager":
                session.set_field("STATE_MANAGER_DATA", prev, source="auto")

    missing = session.get_missing_required()
    pending_sessions[chat_id] = {
        "session": session, "missing": missing, "idx": 0,
        "skill_name": skill_name, "stage_out": stage_out, "label": label,
    }

    if not missing:
        await _execute_hybrid_session(update, context, chat_id)
        return

    await update.message.reply_text(
        f"Preparing {label} for {aid}. There are {len(missing)} fields you need to answer first:"
    )
    await _ask_next_field(update, chat_id)
