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


async def sync_code(update, context):
    if not context.args:
        await update.message.reply_text("Format: /sync_code <audit_id>")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    sol_files = glob.glob(os.path.join(FOUNDRY_DIR, "src", "*.sol"))
    if not sol_files:
        await update.message.reply_text(
            "❌ No .sol file found in foundry_runner/src/. "
            "Nothing to sync."
        )
        return
    sol_path = sol_files[0]
    with open(sol_path, "r", encoding="utf-8") as f:
        code = f.read()
    save_stage(aid, "code", code)
    await update.message.reply_text(
        f"✅ Stage 'code' for {aid} synced from "
        f"{os.path.basename(sol_path)} ({len(code)} characters). "
        f"You can now run /run_poc {aid}."
    )


async def approve_and_send(update, context):
    if not context.args:
        await update.message.reply_text(
            "Format: /approve_and_send <audit_id> [optional contact]\n\n"
            "Example: /approve_and_send demo-audit-1 client@example.com\n"
            "If the contact is left empty, a placeholder is filled in that you can "
            "edit by hand in the output file."
        )
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    kontak = " ".join(context.args[1:]) if len(context.args) > 1 else "[ADD CONTACT]"
    try:
        report = load_stage(aid, "report")
        if not report:
            await update.message.reply_text(
                f"No client_report yet for {aid}. "
                f"Run /client_report {aid} first, read and review the result, "
                f"then run /approve_and_send."
            )
            return
        tanggal = datetime.now().strftime("%d %B %Y")
        attestation = (
            "\n\n---\n\n"
            "This report has been reviewed and approved by:\n\n"
            "Your Name\n"
            "Smart Contract Security Auditor\n"
            f"Review date: {tanggal}\n"
            f"Contact: {kontak}\n"
        )
        combined = report + attestation
        save_stage(aid, "client_report_approved", combined)
        _approved_path = f"/tmp/{aid}_client_report_APPROVED_{int(time.time())}.md"
        with open(_approved_path, "w", encoding="utf-8") as _f:
            _f.write(combined)
        with open(_approved_path, "rb") as _doc:
            await update.message.reply_document(
                document=_doc,
                filename=f"{aid}_client_report_APPROVED.md",
                caption=(
                    f"\u2705 Report {aid} has been approved with attestation. "
                    f"This is the file to forward to the client."
                )
            )
    except Exception:
        logger.exception(f"approve_and_send failed for {aid}")
        await update.message.reply_text("\u26a0\ufe0f Failed to process the approval. Check the server log.")


async def approve_fix(update, context):
    if not context.args:
        await update.message.reply_text("Format: /approve_fix <audit_id>")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    try:
        pending_code = load_stage(aid, "code_pending_fix")
        if not pending_code:
            await update.message.reply_text(
                f"No pending fix for {aid}. Run /audit_fix first; "
                f"if you already approved it earlier, the 'code' stage is already active."
            )
            return
        if _has_trailing_garbage_after_last_brace(pending_code):
            await update.message.reply_text(
                "\u26a0\ufe0f BLOCKED: the pending code for " + aid + " appears to "
                "have suspicious content after the last closing brace of the contract "
                "(possibly a trailing snippet or old code fragment got merged in). "
                "The fix was NOT applied to the 'code' stage or src/, to prevent "
                "a dirty file. Run /audit_fix again to regenerate clean fix "
                "code, then /approve_fix again."
            )
            return
        _old_code_before_overwrite = load_stage(aid, "code")
        save_stage(aid, "code", pending_code)
        _synced_path, _sync_err = _sync_fix_to_src(aid, pending_code, audit_path)
        if _sync_err:
            await update.message.reply_text(
                "\u26a0\ufe0f " + _sync_err + "\n\n"
                "Note: the 'code' stage HAS ALREADY been updated even though the sync to src/ failed "
                "- check it by hand before continuing to /run_poc."
            )
            return
        await _run_tahap45_tahap6_flow(update, aid, pending_code, old_code=_old_code_before_overwrite)
        await update.message.reply_text(
            f"\u2705 The fix for {aid} has been applied to the active 'code' stage "
            f"({len(pending_code)} characters).\n\n"
            f"Continue with /run_poc {aid} for final validation."
        )
    except Exception:
        logger.exception(f"approve_fix failed for {aid}")
        await update.message.reply_text("\u26a0\ufe0f Failed to apply the fix. Check the server log.")
