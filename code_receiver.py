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
from poc_approval import _run_tahap45_tahap6_flow, approve_poc_draft, reject_poc_draft, approve_poc_negatif, retry_poc_draft, DiffReviewError, _run_diff_review, _run_tahap6_diff_review_flow, diff_review
from audit_records import list_audits, delete_audit, log_validity, log_validity_auto, list_findings, perf_report_cmd
from poc_retry import _generate_poc_retry_draft
from audit_commands import audit_scope, invariant_define, audit_review, audit_invarianttest, fp_check, audit_verify, fp_check_external, review_external, verify_external, audit_fix, invariant_verify, monitor, client_report, bounty_submit, gov_scope, gov_audit, opsec_scope, opsec_audit, combined_report, generate_code
from catatan_commands import _catatan_folder, catatan_cmd, _catatan_status, fix_ok, cabut, chat_cmd, redo_cmd
from approve_commands import approve_and_send, approve_fix, sync_code
from hybrid_session import _execute_hybrid_session
from hybrid_start import start_hybrid_mode
from field_answer import handle_field_answer
from batch_confirm import handle_batch_confirm


async def receive_code(update, context):
    chat_id = update.effective_chat.id
    if chat_id in pending_verify_code:
        vinfo = pending_verify_code[chat_id]
        aid = vinfo["audit_id"]
        if update.message.document:
            file = await update.message.document.get_file()
            content_bytes = await file.download_as_bytearray()
            code = content_bytes.decode("utf-8", errors="replace")
            _poc_warnings = _check_poc_markdown_contamination(code)
            if _poc_warnings:
                _warn_text = "\n".join(f"- {w}" for w in _poc_warnings)
                await update.message.reply_text(
                    f"⚠️ CODE REJECTED - it does not look clean:\n\n{_warn_text}\n\n"
                    f"Resend a pure Solidity version (no markdown, a single SPDX/pragma, "
                    f"all contracts merged into one file)."
                )
                return
            fid = _sanitize_finding_id(vinfo.get("finding_id"))
            sol_name = f"verify_poc_{fid}.sol" if fid else "verify_poc.sol"
            sol_path = os.path.join(audit_path(aid), sol_name)
            with open(sol_path, "w", encoding="utf-8") as f:
                f.write(code)
            pending_verify_code.pop(chat_id, None)
            pending_external[chat_id] = {"audit_id": aid, "stage": "verify", "label": "VERIFY", "finding_id": vinfo.get("finding_id")}
            await update.message.reply_text(
                f"PoC code saved AS IS to {sol_name} ({len(code):,} chars) - FINAL.\n\n"
                f"EXTERNAL VERIFY mode (step 2/2 - RESULT) for {aid}.\n"
                f"Now paste the verification result/verdict from the external model."
            )
            return
        chunk = update.message.text
        verify_code_buffer[chat_id] = verify_code_buffer.get(chat_id, "") + ("\n" if chat_id in verify_code_buffer else "") + chunk
        total = len(verify_code_buffer[chat_id])
        await update.message.reply_text(
            f"PoC code chunk saved (total so far: {total:,} chars) - NOT FINAL.\n\n"
            f"If the code is complete, type /done_verify_code {aid} to finalize.\n"
            f"If there is more, send the next message now."
        )
        return
    if chat_id in pending_external:
        ext = pending_external[chat_id]
        aid = ext["audit_id"]
        stage = ext["stage"]
        label = ext["label"]

        if update.message.document:
            pending_external.pop(chat_id, None)
            file = await update.message.document.get_file()
            content_bytes = await file.download_as_bytearray()
            hasil = content_bytes.decode("utf-8", errors="replace")
            tagged = (
                f"_({label} result from EXTERNAL verification - an independent model outside Hermes, "
                f"not Cloudflare/NVIDIA. Saved as is, without reprocessing by Hermes AI.)_\n\n"
                + hasil
            )
            if stage in ("verify", "review", "fp_check"):
                _append_stage(aid, stage, tagged)
            else:
                save_stage(aid, stage, tagged)
            sol_path = None
            sol_fixed = False
            reply_msg = (
                f"External {label} file saved to audit {aid} ({len(hasil):,} chars) - FINAL "
                f"(a file upload is treated as complete right away).\n\n"
                f"Stage '{stage}' now contains this result and will automatically be used "
                f"as context by other modes that need it."
            )
            if sol_path:
                reply_msg += f"\n\nSolidity code extracted to: {os.path.basename(sol_path)}"
                if sol_fixed:
                    reply_msg += "\n⚠️ Code formatting was auto-fixed (indentation/crammed comments). Please check manually before /run_poc."
            elif stage == "verify" and ("pragma solidity" in hasil or "contract " in hasil):
                reply_msg += (
                    "\n\n⚠️ WARNING: This text seems to contain Solidity code, but it "
                    "FAILED to be extracted into a .sol file. /run_poc will NOT use this PoC. "
                    "Check manually or resend."
                )
            await update.message.reply_text(reply_msg)
            return
        else:
            chunk = update.message.text
            text_buffer[chat_id] = text_buffer.get(chat_id, "") + ("\n" if chat_id in text_buffer else "") + chunk
            total = len(text_buffer[chat_id])
            done_cmd = "done_fp_check" if stage == "fp_check" else "done_verify" if stage == "verify" else f"done_{stage}"
            await update.message.reply_text(
                f"{label} chunk saved (total so far: {total:,} chars) - NOT FINAL.\n\n"
                f"If the text is complete, type /{done_cmd} {aid} to finalize.\n"
                f"If there is more, send the next message now (it will be appended automatically)."
            )
            return
    if chat_id in pending_poc_retry_approval and update.message.text:
        _retry_info = pending_poc_retry_approval.pop(chat_id)
        _reply_text = update.message.text.strip().lower()
        _aid_retry = _retry_info["aid"]
        if _reply_text in ("yes", "y", "continue"):
            try:
                with open(_retry_info["draft_path"], "r", encoding="utf-8") as _df:
                    _draft_md = _df.read()
                _new_bodies = re.findall(r"```solidity\n(.*?)\n```", _draft_md, re.DOTALL)
                if not _new_bodies:
                    await update.message.reply_text("⚠️ Failed to extract Solidity code from the draft. Handle manually.")
                    return
                _sol_path_apply = _retry_info["sol_path"]
                with open(_sol_path_apply, "r", encoding="utf-8") as _sf:
                    _sol_content = _sf.read()
                _ts_bak = datetime.now().strftime("%Y%m%d_%H%M%S")
                shutil.copy(_sol_path_apply, _sol_path_apply + ".bak_pocretry_" + _ts_bak)
                _applied_names = []
                for _name in _retry_info["failed_tests"]:
                    _m = re.search(
                        r"function\s+" + re.escape(_name) + r"\s*\([^)]*\)[^{]*\{",
                        _sol_content
                    )
                    if not _m:
                        continue
                    _bstart = _m.end() - 1
                    _depth = 0
                    _i = _bstart
                    _bend = None
                    while _i < len(_sol_content):
                        _ch = _sol_content[_i]
                        if _ch == chr(123):
                            _depth += 1
                        elif _ch == chr(125):
                            _depth -= 1
                            if _depth == 0:
                                _bend = _i + 1
                                break
                        _i += 1
                    if _bend is None:
                        continue
                    _old_body = _sol_content[_m.start():_bend]
                    _replacement = None
                    for _nb in _new_bodies:
                        if _name in _nb:
                            _replacement = _nb.strip()
                            break
                    if _replacement:
                        _sol_content = _sol_content.replace(_old_body, _replacement, 1)
                        _applied_names.append(_name)
                        _cnt_prev = load_stage(_aid_retry, "poc_retry_" + _name)
                        _cnt_prev_val = int(_cnt_prev) if _cnt_prev and _cnt_prev.isdigit() else 0
                        save_stage(_aid_retry, "poc_retry_" + _name, str(_cnt_prev_val + 1))
                with open(_sol_path_apply, "w", encoding="utf-8") as _sf:
                    _sf.write(_sol_content)
                os.remove(_retry_info["draft_path"])
                await update.message.reply_text(
                    "✅ Draft applied to: " + ", ".join(_applied_names) + "\n"
                    "(The old file is backed up with the suffix .bak_pocretry_<timestamp>)\n\n"
                    "Rerunning /run_poc " + _aid_retry + "..."
                )
                context.args = [_aid_retry]
                await run_poc(update, context)
            except Exception:
                logger.exception("Failed to apply PoC retry draft for " + _aid_retry)
                await update.message.reply_text("⚠️ Failed to apply the draft. Check the server log. Handle manually.")
        else:
            try:
                os.remove(_retry_info["draft_path"])
            except Exception:
                pass
            await update.message.reply_text(
                "Cancelled. The automatic fix draft was not applied - handle manually: "
                + ", ".join(_retry_info["failed_tests"])
            )
        return
    if chat_id in pending_poc_negatif and update.message.text:
        _pn_entry = pending_poc_negatif.pop(chat_id)
        if isinstance(_pn_entry, dict):
            aid = _pn_entry["aid"]
            _pn_code = _pn_entry.get("code")
        else:
            aid = _pn_entry
            _pn_code = None
        desc = update.message.text.strip()
        _pn_high_risk = _pn_entry.get("high_risk", False) if isinstance(_pn_entry, dict) else False
        if desc.lower() == "skip":
            if _pn_high_risk:
                pending_poc_negatif[chat_id] = _pn_entry
                await update.message.reply_text(
                    f"⚠️ This cannot simply be skipped - DIFF-REVIEW for {aid} found "
                    f"CRITICAL/HIGH findings. Type exactly: 'i understand the risk, continue {aid}' "
                    f"to confirm explicitly, or type a negative PoC description to prove it first."
                )
                return
            await update.message.reply_text(
                f"Skipped. If you are sure it is safe, run /run_poc {aid} for the final Stage 8."
            )
            return
        if _pn_high_risk and desc.lower() == f"i understand the risk, continue {aid}".lower():
            await update.message.reply_text(
                f"✅ Risk accepted for {aid} (recorded). Run /run_poc {aid} for the final Stage 8."
            )
            return
        await update.message.reply_text(f"Running Stage 7 (generate negative PoC) for {aid}, please wait...")
        try:
            clean_code = _pn_code if _pn_code is not None else load_stage(aid, "code")
            diff_review_text = load_stage(aid, "diff_review")
            if clean_code is None:
                await update.message.reply_text(f"No 'code' stage for {aid}. Stage 7 cancelled.")
                return
            draft_name, draft_path = await _generate_poc_negatif_draft(aid, clean_code, diff_review_text, desc)
            if not draft_name:
                await update.message.reply_text("⚠️ Failed to generate the negative PoC draft. Check the server log or try again.")
                return
            try:
                await update.message.reply_document(document=open(draft_path, "rb"), filename=draft_name)
            except Exception:
                logger.exception(f"Failed to send negative PoC draft file {draft_name} to Telegram")
            await update.message.reply_text(
                f"📝 Negative PoC draft created: {draft_name}\n\n"
                f"Review it, then run /approve_poc_negatif {aid} {draft_name} to insert it "
                f"into verify_poc.sol, or ignore this draft if it does not fit."
            )
        except Exception:
            logger.exception(f"Stage 7: failed to process negative PoC for {aid}")
            await update.message.reply_text("⚠️ Stage 7 failed to run. Check the server log.")
        return
    if chat_id in pending_batch_confirm:
        await handle_batch_confirm(update, context, chat_id)
        return
    if chat_id in pending_freeform_answer and update.message.text:
        _ff = pending_freeform_answer.pop(chat_id)
        _extra = (
            "\n\n[Pertanyaan AI sebelumnya]: " + _ff["ai_question"] +
            "\n\n[Jawaban user]: " + update.message.text.strip()
        )
        await update.message.reply_text("Jawaban diterima, melanjutkan proses...")
        await _execute_hybrid_session(
            update, context, chat_id,
            _extra_context=_extra, _entry=_ff["entry"]
        )
        return
    if chat_id in pending_sessions:
        await handle_field_answer(update, context, chat_id)
        return
    aid = pending_code.get(chat_id)
    if not aid:
        await update.message.reply_text("No active audit yet. Type /new <name> before sending code.")
        return
    if update.message.document:
        file = await update.message.document.get_file()
        content_bytes = await file.download_as_bytearray()
        code = content_bytes.decode("utf-8", errors="replace")
        code, _stripped = _sanitize_code_prefix(code)
        code_buffer[chat_id] = code
        save_stage(aid, "code", code)
        pending_code.pop(chat_id, None)
        code_buffer.pop(chat_id, None)
        await update.message.reply_text(
            f"Code file saved to audit {aid} ({len(code):,} chars) - FINAL "
            f"(a file upload is treated as complete right away, no need for /done_code).\n\n"
            f"Next: /audit_scope {aid} (or /generate, /save_base, etc.)"
        )
        return
    chunk = update.message.text
    if chat_id not in code_buffer:
        chunk, _stripped = _sanitize_code_prefix(chunk)
    code_buffer[chat_id] = code_buffer.get(chat_id, "") + chunk
    save_stage(aid, "code", code_buffer[chat_id])
    total = len(code_buffer[chat_id])
    await update.message.reply_text(
        f"Chunk saved to audit {aid} (total so far: {total:,} chars) - NOT FINAL.\n\n"
        f"If the code is complete, type /done_code {aid} to finalize.\n"
        f"If there is more, send the next message now (it will be appended automatically)."
    )
