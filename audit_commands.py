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


async def audit_scope(update, context):
    await start_hybrid_mode(update, context, "SCOPE",
                             "audit-scope-invariant", "scope", "audit_scope")


async def invariant_define(update, context):
    await start_hybrid_mode(update, context, "INVARIANT-DEFINE",
                             "audit-scope-invariant", "invariant_list", "invariant_define",
                             extra_context_stages=["scope"])


async def audit_review(update, context):
    await start_hybrid_mode(update, context, "REVIEW-AUDIT",
                             "audit-review-invarianttest", "review", "audit_review",
                             extra_context_stages=["scope", "invariant_list", "invariant_test", "fuzz_result", "invariant_run_result", "gov_scope", "gov_audit", "opsec_scope", "opsec_audit"])


async def audit_invarianttest(update, context):
    await start_hybrid_mode(update, context, "INVARIANT-TEST",
                             "audit-review-invarianttest", "invariant_test",
                             "audit_invarianttest",
                             extra_context_stages=["scope", "invariant_list"])


async def fp_check(update, context):
    await start_hybrid_mode(update, context, "FP-CHECK",
                             "audit-verify-fpcheck", "fp_check", "fp_check")


async def audit_verify(update, context):
    await start_hybrid_mode(update, context, "VERIFY",
                             "audit-verify-fpcheck", "verify", "audit_verify",
                             extra_context_stages=["scope", "review"])


async def fp_check_external(update, context):
    if not context.args:
        await update.message.reply_text("Format: /fp_check_external <audit_id>\nSee /list for existing audit_ids.")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    pending_external[update.effective_chat.id] = {"audit_id": aid, "stage": "fp_check", "label": "FP-CHECK"}
    await update.message.reply_text(
        f"EXTERNAL FP-CHECK mode for {aid}.\n\n"
        f"Now paste the false-positive-check analysis from an external model "
        f"(e.g. Claude) - as text or a file upload. It is saved directly without "
        f"being reprocessed by the Hermes AI."
    )


async def review_external(update, context):
    if not context.args:
        await update.message.reply_text("Format: /review_external <audit_id>\nSee /list for existing audit_ids.")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    pending_external[update.effective_chat.id] = {"audit_id": aid, "stage": "review", "label": "REVIEW-AUDIT"}
    await update.message.reply_text(
        f"EXTERNAL REVIEW-AUDIT mode for {aid}.\n\n"
        f"Now paste the review from an external model (e.g. Claude) - as text "
        f"or a file upload. It is saved directly without being reprocessed by the "
        f"Hermes AI, and automatically becomes context for FP-CHECK, VERIFY, FIX, "
        f"CLIENT-REPORT, and BOUNTY-SUBMIT.\n\n"
        f"WARNING: this will OVERWRITE the previous REVIEW-AUDIT result (if any) "
        f"in the 'review' stage."
    )


async def verify_external(update, context):
    if not context.args:
        await update.message.reply_text("Format: /verify_external <audit_id> [finding_id]\nUse it to paste a VERIFY result from an external model (e.g. Claude) - this is NOT automatic verification by Hermes. See /list for existing audit_ids.")
        return
    aid = context.args[0]
    finding_id_raw = context.args[1] if len(context.args) > 1 else None
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    pending_verify_code[update.effective_chat.id] = {"audit_id": aid, "finding_id": finding_id_raw}
    await update.message.reply_text(
        f"EXTERNAL VERIFY mode (step 1/2 - CODE) for {aid}.\n\n"
        f"Now paste the Solidity PoC CODE from the external model - as text or "
        f"a file upload. The code is saved AS IS as .sol (NO "
        f"parsing/extraction), so it is not cut wrongly out of mixed text.\n\n"
        f"If you send text (several messages are fine), type /done_verify_code {aid} "
        f"once the code is complete. A file upload is final immediately."
    )


async def audit_fix(update, context):
    await start_hybrid_mode(update, context, "FIX",
                             "audit-fix-monitor", "fix", "audit_fix",
                             extra_context_stages=["scope", "invariant_list", "invariant_test", "fuzz_result", "invariant_run_result", "gov_scope", "gov_audit", "opsec_scope", "opsec_audit", "fp_check", "verify", "poc_result"])


async def invariant_verify(update, context):
    await start_hybrid_mode(update, context, "INVARIANT-VERIFY",
                             "audit-fix-monitor", "invariant_verify", "invariant_verify")


async def monitor(update, context):
    await start_hybrid_mode(update, context, "MONITOR",
                             "audit-fix-monitor", "monitor", "monitor")


async def client_report(update, context):
    if await _tahan_basi(update, context):
        return
    await start_hybrid_mode(update, context, "CLIENT-REPORT",
                             "audit-report-bounty", "report", "client_report",
                             extra_context_stages=["scope", "review", "verify", "fix", "poc_result", "invariant_run_result"])


async def bounty_submit(update, context):
    if context.args:
        gate_ok, gate_msg = _check_poc_gate(context.args[0])
        if not gate_ok:
            await update.message.reply_text(gate_msg)
            return
    await start_hybrid_mode(update, context, "BOUNTY-SUBMIT",
                             "audit-report-bounty", "bounty", "bounty_submit",
                             extra_context_stages=["scope", "review", "verify", "fix", "poc_result", "invariant_run_result"])


async def gov_scope(update, context):
    chat_id = update.effective_chat.id
    args = context.args
    aid = get_active_audits(chat_id).get("active_audit_id") if not args else args[0]
    if aid:
        scope_data = load_stage(aid, "scope")
        if scope_data:
            preview = scope_data
            _gs_msg = (
                f"ℹ️ Context from SCOPE (Template A):\n\n{preview}\n\n"
                f"Answer the following questions based on the context above (type YES or a correction)."
            )
            _gs_path = f"/tmp/{aid}_gov_scope_preview_{int(time.time())}.md"
            with open(_gs_path, "w", encoding="utf-8") as _gsf:
                _gsf.write(_gs_msg)
            with open(_gs_path, "rb") as _gsdoc:
                await context.bot.send_document(
                    chat_id=chat_id,
                    document=_gsdoc,
                    filename=f"{aid}_gov_scope_preview.md",
                    caption="GOV-SCOPE context (preview) attached."
                )
    await start_hybrid_mode(update, context, "GOV-SCOPE", "governance-opsec-audit",
                             "gov_scope", "gov_scope", template="2B",
                             extra_context_stages=["scope", "invariant_list", "invariant_test", "fuzz_result", "invariant_run_result"])


async def gov_audit(update, context):
    chat_id = update.effective_chat.id
    args = context.args
    aid = get_active_audits(chat_id).get("active_audit_id") if not args else args[0]
    if aid:
        gov_scope_data = load_stage(aid, "gov_scope")
        if gov_scope_data:
            preview = gov_scope_data
            _ga_msg = (
                f"ℹ️ Context from GOV-SCOPE:\n\n{preview}\n\n"
                f"Answer the following questions based on the context above (type YES or a correction). GOV_MARKET_DATA_INPUT must still be filled in manually."
            )
            _ga_path = f"/tmp/{aid}_gov_audit_context_preview_{int(time.time())}.md"
            with open(_ga_path, "w", encoding="utf-8") as _gaf:
                _gaf.write(_ga_msg)
            with open(_ga_path, "rb") as _gadoc:
                await context.bot.send_document(
                    chat_id=chat_id,
                    document=_gadoc,
                    filename=f"{aid}_gov_audit_context_preview.md",
                    caption="GOV-SCOPE context for GOV-AUDIT (preview) attached."
                )
    await start_hybrid_mode(update, context, "GOV-AUDIT", "governance-opsec-audit",
                             "gov_audit", "gov_audit", template="2B",
                             extra_context_stages=["scope", "invariant_list", "invariant_test", "fuzz_result", "invariant_run_result", "gov_scope"])


async def opsec_scope(update, context):
    chat_id = update.effective_chat.id
    args = context.args
    aid = get_active_audits(chat_id).get("active_audit_id") if not args else args[0]
    if aid:
        gov_audit_data = load_stage(aid, "gov_audit")
        if gov_audit_data:
            preview = gov_audit_data
            _os_msg = (
                f"ℹ️ Context from GOV-AUDIT:\n\n{preview}\n\n"
                f"Answer the following questions based on the context above (type YES or a correction)."
            )
            _os_path = f"/tmp/{aid}_opsec_scope_preview_{int(time.time())}.md"
            with open(_os_path, "w", encoding="utf-8") as _osf:
                _osf.write(_os_msg)
            with open(_os_path, "rb") as _osdoc:
                await context.bot.send_document(
                    chat_id=chat_id,
                    document=_osdoc,
                    filename=f"{aid}_opsec_scope_preview.md",
                    caption="GOV-AUDIT context for OPSEC-SCOPE (preview) attached."
                )
    await start_hybrid_mode(update, context, "OPSEC-SCOPE", "governance-opsec-audit",
                             "opsec_scope", "opsec_scope", template="2B",
                             extra_context_stages=["scope", "invariant_list", "invariant_test",
                                                   "fuzz_result", "invariant_run_result",
                                                   "gov_scope", "gov_audit"])


async def opsec_audit(update, context):
    chat_id = update.effective_chat.id
    args = context.args
    aid = get_active_audits(chat_id).get("active_audit_id") if not args else args[0]
    if aid:
        opsec_scope_data = load_stage(aid, "opsec_scope")
        if opsec_scope_data:
            preview = opsec_scope_data
            _oa_msg = (
                f"ℹ️ Context from OPSEC-SCOPE:\n\n{preview}\n\n"
                f"Answer the following questions based on the context above (type YES or a correction)."
            )
            _oa_path = f"/tmp/{aid}_opsec_audit_context_preview_{int(time.time())}.md"
            with open(_oa_path, "w", encoding="utf-8") as _oaf:
                _oaf.write(_oa_msg)
            with open(_oa_path, "rb") as _oadoc:
                await context.bot.send_document(
                    chat_id=chat_id,
                    document=_oadoc,
                    filename=f"{aid}_opsec_audit_context_preview.md",
                    caption="OPSEC-SCOPE context for OPSEC-AUDIT (preview) attached."
                )
    await start_hybrid_mode(update, context, "OPSEC-AUDIT", "governance-opsec-audit",
                             "opsec_audit", "opsec_audit", template="2B",
                             extra_context_stages=["scope", "invariant_list", "invariant_test",
                                                   "fuzz_result", "invariant_run_result",
                                                   "gov_scope", "gov_audit", "opsec_scope"])


async def combined_report(update, context):
    await start_hybrid_mode(update, context, "COMBINED-REPORT", "governance-opsec-audit",
                             "combined_report", "combined_report", template="2B",
                             extra_context_stages=["review", "gov_audit", "opsec_audit"])


async def generate_code(update, context):
    await start_hybrid_mode(update, context, "GENERATE",
                             "audit-generate", "generated", "generate")
