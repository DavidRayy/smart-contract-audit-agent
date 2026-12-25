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
load_dotenv()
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

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
from skill_prompts import HERMES_DIR, read_skill, SKILL_MARKER, get_skill_for_mode, read_soul, PREFILL_RULES, _prefill_hint, _contradiction_warnings, _P2_LOGGED, _session_contradiction_notes, _find_field_context, _ask_next_field, build_system_prompt, _save_prompt_snapshot
CF_BASE_URL = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1"


os.makedirs(AUDITS_DIR, exist_ok=True)
logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)
ai_client.logger = logger
formatting.logger = logger
forge_runner.logger = logger
solidity_utils.logger = logger
report_utils.logger = logger
command_handlers.logger = logger
code_checks.logger = logger
stats.logger = logger
poc_lessons.logger = logger
audit_storage.logger = logger
ai_judge.logger = logger
logging.getLogger("httpx").setLevel(logging.WARNING)

from bot_state import pending_code, pending_sessions, pending_batch_confirm, pending_poc_negatif, pending_poc_retry_approval, pending_chat, pending_freeform_answer, pending_external, pending_verify_code, pending_delete_confirm, pending_manual
from manual_chat import _manual_other_active, manual_tools, manual_capture, done_manual, _chat_lain, chat_capture, kirim_chat, done_chat, show_manual, cancel_manual, MANUAL_MAX_FILE



from basic_commands import verify_code_buffer, text_buffer, code_buffer, _get_fix_status_warning, new_audit, done_code, done_verify_code, done_fp_check, done_verify, _check_poc_gate, save_base, status, soul, callback

from auth import ADMIN_CHAT_IDS, is_authorized





















SOL_EXTRACT_MODES = {"GENERATE", "INVARIANT-TEST", "FIX", "INVARIANT-VERIFY"}











































from forge_commands import run_poc, run_fuzz, run_invariant, LEGEND_POC_MD, LEGEND_FUZZ_MD











import re as _re_dupcheck



















































































from poc_approval import _run_tahap45_tahap6_flow, approve_poc_draft, reject_poc_draft, approve_poc_negatif, retry_poc_draft, DiffReviewError, _run_diff_review, _run_tahap6_diff_review_flow, diff_review























































from audit_records import list_audits, delete_audit, log_validity, log_validity_auto, list_findings, perf_report_cmd

































async def _tahan_basi(update, context):
    import re as _re_b
    import redo as _r
    import catatan as _c
    args = context.args or []
    if not args or not _re_b.fullmatch(r"[A-Za-z0-9_.-]+", args[0]) or ".." in args[0]:
        return False
    folder = os.path.join(AUDITS_DIR, args[0])
    if not os.path.isdir(folder) or not is_authorized(args[0], update.effective_chat.id):
        return False
    if len(args) > 1 and args[1] == "PAKSA":
        return False
    try:
        daftar = [x for x in _r.basi(folder) if x != "report"]
    except _c.CatatanError as e:
        await update.message.reply_text(str(e))
        return True
    if not daftar:
        return False
    await update.message.reply_text(
        "Held. BASI (stale) stages: " + ", ".join(daftar) + "\nRedo those stages, or: /client_report "
        + args[0] + " PAKSA")
    return True





























from poc_retry import _generate_poc_retry_draft
from audit_commands import audit_scope, invariant_define, audit_review, audit_invarianttest, fp_check, audit_verify, fp_check_external, review_external, verify_external, audit_fix, invariant_verify, monitor, client_report, bounty_submit, gov_scope, gov_audit, opsec_scope, opsec_audit, combined_report, generate_code
from catatan_commands import _catatan_folder, catatan_cmd, _catatan_status, fix_ok, cabut, chat_cmd, redo_cmd
from approve_commands import approve_and_send, approve_fix, sync_code
from hybrid_session import _execute_hybrid_session
from hybrid_start import start_hybrid_mode
from field_answer import handle_field_answer
from batch_confirm import handle_batch_confirm
from code_receiver import receive_code










LEGEND_POC = ('ℹ️ <b>Meaning of PoC results:</b>\n✅  PASSED = the scenario in the test ran fully to its final condition (assertions met).\n❌  TEST FAILED (assertion) = the scenario ran fully but the final result did not match expectations.\n⚠️ TEST FAILED (unexpected revert) = the scenario stopped midway -> the PoC needs fixing; there is no evidence yet whether the finding is valid.\n\n⚠️ <b>IMPORTANT:</b> what PASSED means depends on the TYPE of test. ATTACK PoC (the exploit runs to the end without expectRevert on the exploit action) -> PASSED = the bug is CONFIRMED real. FIX-VERIFICATION PoC (uses vm.expectRevert() BEFORE the exploit action, proving the action is blocked) -> PASSED = the fix WORKS, the bug CANNOT be exploited. Read the test function to know which one it is.\n')
LEGEND_FUZZ = ('ℹ️ <b>Meaning of invariant/fuzz test results:</b>\n✅ PASSED = the rule was NEVER broken across thousands of random transaction combinations -> the contract is safe for this rule.\n❌ TEST FAILED (assertion) = the fuzzer FOUND a combination that breaks the rule -> the bug is CONFIRMED real.\n⚠️ TEST FAILED (unexpected revert) = a transaction reverted unexpectedly during fuzzing -> usually a test setup problem, not a contract bug.\n')

import audit_commands as _ac
_ac.start_hybrid_mode = start_hybrid_mode
_ac._tahan_basi = _tahan_basi

import catatan_commands as _cc
_cc.logger = logger

import approve_commands as _ap
_ap.logger = logger

import hybrid_session as _hs
_hs.logger = logger
_hs.SOL_EXTRACT_MODES = SOL_EXTRACT_MODES

import hybrid_start as _st
_st.logger = logger

import field_answer as _fa
_fa.logger = logger
import code_receiver as _cr
_cr.logger = logger

def main():
    logger.info("HERMES v6 starting...")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    handlers = [
        ("token_usage", token_usage_cmd),
        ("perf_report", perf_report_cmd),
        ("start", start), ("help", help_cmd), ("new", new_audit),
        ("generate", generate_code),
        ("audit_scope", audit_scope), ("invariant_define", invariant_define),
        ("audit_review", audit_review),
        ("audit_invarianttest", audit_invarianttest),
        ("fp_check", fp_check),
        ("fp_check_external", fp_check_external),
        ("verify_external", verify_external),
        ("done_verify_code", done_verify_code),
        ("audit_verify", audit_verify), ("audit_fix", audit_fix),
        ("invariant_verify", invariant_verify), ("run_invariant", run_invariant), ("monitor", monitor),
        ("client_report", client_report), ("bounty_submit", bounty_submit),
        ("gov_scope", gov_scope), ("gov_audit", gov_audit),
        ("opsec_scope", opsec_scope), ("opsec_audit", opsec_audit),
        ("combined_report", combined_report),
        ("save_base", save_base), ("diff_review", diff_review),
        ("skills", skills), ("status", status), ("soul", soul), ("list", list_audits),
        ("delete_audit", delete_audit),
        ("done_code", done_code),
        ("manual_tools", manual_tools), ("done_manual", done_manual), ("cancel_manual", cancel_manual),
        ("show_manual", show_manual),
        ("redo", redo_cmd),
        ("chat", chat_cmd), ("kirim", kirim_chat), ("done_chat", done_chat),
        ("catatan", catatan_cmd), ("fix_ok", fix_ok), ("cabut", cabut),
        ("done_fp_check", done_fp_check),
        ("done_verify", done_verify),
        ("panduan", panduan),
        ("run_poc", run_poc), ("run_fuzz", run_fuzz),
        ("sync_code", sync_code),
        ("review_external", review_external),
        ("log_validity", log_validity), ("log_validity_auto", log_validity_auto), ("validity_stats", validity_stats),
        ("list_findings", list_findings),
        ("approve_poc_draft", approve_poc_draft),
        ("reject_poc_draft", reject_poc_draft),
        ("approve_poc_negatif", approve_poc_negatif),
        ("retry_poc_draft", retry_poc_draft),
        ("approve_fix", approve_fix),
        ("approve_and_send", approve_and_send),
    ]
    from telegram.ext import TypeHandler
    from auth import ADMIN_CHAT_IDS
    async def gerbang(update, context):
        chat = update.effective_chat
        if chat is None or chat.id not in ADMIN_CHAT_IDS:
            raise ApplicationHandlerStop
    app.add_handler(TypeHandler(Update, gerbang), group=-10)
    for cmd, h in handlers:
        app.add_handler(CommandHandler(cmd, h))
    app.add_handler(MessageHandler((filters.TEXT & ~filters.COMMAND) | filters.Document.ALL, chat_capture), group=-2)
    app.add_handler(MessageHandler((filters.TEXT & ~filters.COMMAND) | filters.Document.ALL, manual_capture), group=-1)
    app.add_handler(MessageHandler((filters.TEXT & ~filters.COMMAND) | filters.Document.ALL, receive_code))
    app.add_handler(CallbackQueryHandler(callback))
    logger.info("Bot ready. Polling...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
