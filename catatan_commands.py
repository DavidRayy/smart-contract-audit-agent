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


async def _catatan_folder(update, aid):
    import re as _re_c
    if (not _re_c.fullmatch(r"[A-Za-z0-9_.-]+", aid)) or ".." in aid or aid == ".":
        await update.message.reply_text("Invalid audit_id.")
        return None
    folder = os.path.join(AUDITS_DIR, aid)
    if not os.path.isdir(folder):
        await update.message.reply_text("Audit not found.")
        return None
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text("This audit is not yours. Access denied.")
        return None
    return folder


async def catatan_cmd(update, context):
    import io as _io_c
    import catatan as _c
    if len(context.args) != 1:
        await update.message.reply_text("Format: /catatan audit_id")
        return
    aid = context.args[0]
    folder = await _catatan_folder(update, aid)
    if not folder:
        return
    try:
        data = _c.laporan(folder).encode("utf-8")
        await update.message.reply_document(
            document=_io_c.BytesIO(data), filename="catatan_" + aid + ".md",
            caption="Notebook " + aid)
    except _c.CatatanError as e:
        await update.message.reply_text(str(e))
    except Exception:
        logger.exception("notes: failed")
        await update.message.reply_text("Failed to open the notebook.")


async def _catatan_status(update, context, status, cmd):
    import catatan as _c
    if len(context.args) != 3:
        await update.message.reply_text("Format: /" + cmd + " audit_id stage number")
        return
    aid, tahap, nomor = context.args
    nomor = nomor.upper().lstrip("K")
    if not (nomor.isascii() and nomor.isdigit()):
        await update.message.reply_text("Number must be numeric, e.g. 1 or K1")
        return
    folder = await _catatan_folder(update, aid)
    if not folder:
        return
    try:
        _c.ubah_status(folder, tahap, int(nomor), status)
        await update.message.reply_text("K" + nomor + " " + _c.tahap_resmi(tahap) + ": " + status)
    except _c.CatatanError as e:
        await update.message.reply_text(str(e))
    except Exception:
        logger.exception("notes: failed to change status")
        await update.message.reply_text("Failed to change status.")


async def fix_ok(update, context):
    await _catatan_status(update, context, "SUDAH DIFIX", "fix_ok")


async def cabut(update, context):
    await _catatan_status(update, context, "DICABUT", "cabut")


async def chat_cmd(update, context):
    import chat_koreksi as _k
    import catatan as _c
    chat_id = update.effective_chat.id
    if len(context.args) != 2:
        await update.message.reply_text("Format: /chat audit_id stage")
        return
    if chat_id in pending_chat:
        await update.message.reply_text("A chat is still active. Close it first with /done_chat")
        return
    if _chat_lain(chat_id):
        await update.message.reply_text("Another session is active. Finish it first.")
        return
    aid, tahap = context.args
    folder = await _catatan_folder(update, aid)
    if not folder:
        return
    try:
        tahap = _k.siapkan(folder, tahap)
        lama = len(_k.riwayat(folder, tahap, chat_id))
    except _c.CatatanError as e:
        await update.message.reply_text(str(e))
        return
    pending_chat[chat_id] = {"aid": aid, "folder": folder, "tahap": tahap,
                             "buf": [], "usul": None, "sibuk": False}
    await update.message.reply_text(
        "Chat opened: " + aid + " / " + tahap + " (previous messages: " + str(lama) + ")\n"
        "Write your message, then /kirim. Test results: start a new line with TEST:\n"
        "Finish: /done_chat")


async def redo_cmd(update, context):
    import redo as _r
    import catatan as _c
    chat_id = update.effective_chat.id
    if len(context.args) != 2:
        await update.message.reply_text("Format: /redo audit_id stage")
        return
    if chat_id in pending_chat:
        await update.message.reply_text("Close the chat first: /done_chat")
        return
    if _chat_lain(chat_id):
        await update.message.reply_text("Another session is active. Finish it first.")
        return
    aid, tahap = context.args
    folder = await _catatan_folder(update, aid)
    if not folder:
        return
    try:
        tahap = _r.bisa_redo(folder, tahap)
    except _c.CatatanError as e:
        await update.message.reply_text(str(e))
        return
    jalan = {"scope": audit_scope, "invariant_list": invariant_define,
             "invariant_test": audit_invarianttest, "review": audit_review,
             "gov_scope": gov_scope, "gov_audit": gov_audit,
             "opsec_scope": opsec_scope, "opsec_audit": opsec_audit}
    await update.message.reply_text(
        "Mengulang " + tahap + ". The old result is saved in .history "
        "(including if it came from an external model).")
    context.args = [aid]
    await jalan[tahap](update, context)
