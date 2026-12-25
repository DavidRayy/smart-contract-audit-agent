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
from hybrid_start import start_hybrid_mode


async def handle_field_answer(update, context, chat_id):
    entry = pending_sessions[chat_id]
    session = entry["session"]
    missing = entry["missing"]
    idx = entry["idx"]
    fs = missing[idx]

    answer = update.message.text
    session.set_field(fs.name, answer, source="manual")
    save_stage(session.audit_id, fs.name.lower(), answer)
    if fs.name == "GOV_MARKET_DATA_INPUT":
        save_stage(session.audit_id, "gov_market_data", answer)
        _gm_parsed = {}
        for _gm_part in answer.replace("\n", ",").split(","):
            if "=" in _gm_part:
                _gm_k, _gm_v = _gm_part.split("=", 1)
                _gm_parsed[_gm_k.strip().upper()] = _gm_v.strip()
        for _gm_key in ("HARGA_TOKEN", "MARKET_CAP", "TVL", "LIQUIDITY_DEPTH",
                        "SLIPPAGE_ESTIMATE", "QUORUM", "TIMELOCK",
                        "VOTER_PARTICIPATION", "TOTAL_SUPPLY", "TREASURY_VALUE"):
            if _gm_key in _gm_parsed:
                session.set_field(_gm_key, _gm_parsed[_gm_key], source="manual")
        try:
            for _w in _contradiction_warnings(session.audit_id, _gm_parsed):
                await update.message.reply_text(_w)
        except Exception:
            logger.exception("PATCH A: contradiction check failed (continuing)")
    if fs.name == "PROTOKOL":
        try:
            _extract_sys = ("You are a data extractor. From the protocol description below, "
                             "extract TWO things: (1) the estimated TVL/treasury as a number "
                             "if mentioned, (2) the governance token structure if "
                             "mentioned. Reply with EXACTLY 2 lines in this format, no other text:" + chr(10) +
                             "TVL_TREASURY: <value or 'not mentioned'>" + chr(10) +
                             "TOKEN_GOVERNANCE: <value or 'not mentioned'>")
            _extract_result = await call_hermes_api(_extract_sys, answer, session.audit_id)
            for _line in _extract_result.splitlines():
                _stripped = _line.strip()
                if _stripped.startswith("TVL_TREASURY:"):
                    _val = _stripped.split(":", 1)[1].strip()
                    if _val and "not mentioned" not in _val.lower():
                        session.set_field("TVL_TREASURY", _val, source="auto")
                        save_stage(session.audit_id, "tvl_treasury", _val)
                elif _stripped.startswith("TOKEN_GOVERNANCE:"):
                    _val = _stripped.split(":", 1)[1].strip()
                    if _val and "not mentioned" not in _val.lower():
                        session.set_field("TOKEN_GOVERNANCE", _val, source="auto")
                        save_stage(session.audit_id, "token_governance", _val)
        except Exception:
            logger.exception(f"Failed to extract TVL/governance from PROTOKOL for {session.audit_id}")

    if fs.name == "BUG_ID" and session.mode == "FIX":
        bug_id = answer.strip()
        sources = [
            ("verify", load_stage(session.audit_id, "verify") or ""),
            ("fp_check", load_stage(session.audit_id, "fp_check") or ""),
            ("review", load_stage(session.audit_id, "review") or ""),
            ("scope", load_stage(session.audit_id, "scope") or ""),
        ]
        WINDOW_BEFORE = 150
        WINDOW_AFTER = 1200
        MAX_PER_STAGE = 3000
        heading_pattern = re.compile(
            r'^(#{1,4}\s*\[?' + re.escape(bug_id) + r'\]?\b'
            r'|^#{1,4}.*\(?\s*(?:[Uu]ntuk|[Ff]or)\s+' + re.escape(bug_id) + r'\b)',
            re.MULTILINE
        )
        any_heading_pattern = re.compile(r'^#{1,4}\s*\[?[A-Z]+-\d+[a-z]?\]?\b', re.MULTILINE)

        combined_parts = []
        for stage_name, text in sources:
            if not text:
                continue
            positions = []
            search_from = 0
            while True:
                idx_found = text.find(bug_id, search_from)
                if idx_found == -1:
                    break
                positions.append(idx_found)
                search_from = idx_found + len(bug_id)
            if not positions:
                continue

            heading_snippets = []
            other_snippets = []
            for pos in positions:
                start = max(0, pos - WINDOW_BEFORE)
                default_end = min(len(text), pos + len(bug_id) + WINDOW_AFTER)

                line_start = text.rfind("\n", 0, pos) + 1
                line_text = text[line_start:text.find("\n", pos) if text.find("\n", pos) != -1 else len(text)]
                is_heading = bool(heading_pattern.match(line_text))

                if is_heading:
                    end = default_end
                    heading_snippets.append(text[start:end])
                else:
                    search_region = text[pos:default_end]
                    m_next_heading = any_heading_pattern.search(search_region, len(bug_id))
                    if m_next_heading:
                        end = pos + m_next_heading.start()
                    else:
                        end = default_end
                    other_snippets.append(text[start:end])

            ordered_snippets = heading_snippets + other_snippets
            stage_combined = "\n[...]\n".join(ordered_snippets)
            if len(stage_combined) > MAX_PER_STAGE:
                stage_combined = stage_combined[:MAX_PER_STAGE] + "\n[...truncated...]"
            combined_parts.append(f"--- from stage '{stage_name}' ({len(positions)} occurrences, {len(heading_snippets)} heading-anchored) ---\n{stage_combined}")
        if combined_parts:
            root_cause_value = "\n\n".join(combined_parts)
        else:
            root_cause_value = (
                f"WARNING: ID '{bug_id}' was not found in verify.md, "
                f"fp_check.md, review.md, or scope.md. The root cause is NOT "
                f"known automatically - the AI may guess."
            )
        session.set_field("ROOT_CAUSE", root_cause_value, source="auto")

    entry["idx"] += 1
    if entry["idx"] >= len(missing):
        summary = session.get_auto_confirm_summary()
        if summary:
            session.state = SessionState.AWAITING_BATCH_CONFIRM
            pending_batch_confirm[chat_id] = pending_sessions.pop(chat_id)
            _summary_msg = (
                "All required fields are filled. You may NOT have checked the automatic fields below. Labels: [manual]=filled by you, [auto]=taken from stage/file, [default]=bot's built-in value, [empty]=no value. Check before typing YES:\n\n"
                + summary +
                "\n\nType YES to continue, or FIELD_NAME: new value (one line per field) to correct."
            )
            for _part in chunk_send(_summary_msg):
                await update.message.reply_text(_part)
            try:
                _long = session.get_auto_confirm_long()
                if _long:
                    _lp = f"/tmp/{session.audit_id}_confirmation_summary_{int(time.time())}.md"
                    with open(_lp, "w", encoding="utf-8") as _lf:
                        _lf.write(f"# Confirmation Summary - {session.audit_id}\n\n")
                        _lf.write("Full content of the long automatic fields. The chat shows only the beginning.\n\n")
                        _lf.write("| Field | Source | Length |\n|---|---|---|\n")
                        _items = []
                        for _k, _v in _long.items():
                            _name, _, _tg = _k.partition(" [")
                            _tg = _tg.rstrip("]")
                            _items.append((_name, _tg, _v))
                            _lf.write(f"| {_name} | {_tg} | {len(_v)} characters |\n")
                        for _name, _tg, _v in _items:
                            _code = ("pragma solidity" in _v) or (_v.count(";") >= 5 and _v.count("{") >= 2)
                            _lf.write(f"\n---\n\n## {_name}\n\n*Source: {_tg} | Length: {len(_v)} characters*\n\n")
                            if _code:
                                _fence = "`" * 4 if "```" in _v else "`" * 3
                                _lang = "solidity" if "pragma solidity" in _v else ""
                                _lf.write(f"{_fence}{_lang}\n{_v.strip()}\n{_fence}\n")
                            else:
                                _lf.write(_v.strip() + "\n")
                    with open(_lp, "rb") as _ld:
                        await update.message.reply_document(
                            document=_ld, filename="CONFIRMATION_SUMMARY.md",
                            caption="Full content of long fields (the chat summary shows only the beginning)")
            except Exception:
                logger.exception("Failed to send CONFIRMATION_SUMMARY.md")
            try:
                if session.mode == "SCOPE":
                    _cgp = os.path.join(audit_path(session.audit_id), "call_graph.md")
                    if os.path.exists(_cgp) and os.path.getsize(_cgp) > 0:
                        with open(_cgp, "rb") as _cgf:
                            await update.message.reply_document(
                                document=_cgf, filename="call_graph.md",
                                caption="Call graph (content of the CALL_GRAPH field used by the AI)")
            except Exception:
                logger.exception("Failed to send call_graph.md to Telegram")
        else:
            await _execute_hybrid_session(update, context, chat_id)
    else:
        await _ask_next_field(update, chat_id)
