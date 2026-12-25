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


async def _execute_hybrid_session(update, context, chat_id, _extra_context=None, _entry=None):
    entry = _entry if _entry is not None else pending_sessions.pop(chat_id)
    session = entry["session"]
    skill = get_skill_for_mode(entry["skill_name"], session.mode)
    soul = read_soul()
    system_prompt = build_system_prompt(soul, skill, session.mode)

    prompt = session.render_prompt()
    logger.info(f"DEBUG_PROMPT_CHECK mode={session.mode} has_slither={"STATIC ANALYSIS (Slither):" in prompt} has_aderyn={"STATIC ANALYSIS (Aderyn):" in prompt} slither_snippet={prompt[prompt.find("STATIC ANALYSIS (Slither)"):prompt.find("STATIC ANALYSIS (Slither)")+150] if "STATIC ANALYSIS (Slither)" in prompt else "NOT_FOUND"}")
    if _extra_context:
        prompt += "\n\n" + _extra_context
    session.save_audit_trail()


    if session.mode == "FIX":
        _wider_obs = _observe_wider_pattern(session)
        if _wider_obs:
            prompt += "\n\n" + _wider_obs
            await update.message.reply_text(_wider_obs)
    import redo as _redo
    import catatan as _cat
    _folder = audit_path(session.audit_id)
    try:
        _blok, _nomor = _redo.blok(_folder, entry["stage_out"])
    except _cat.CatatanError as _e:
        await update.message.reply_text(str(_e) + "\nStage not run.")
        return
    if _blok:
        prompt += "\n\n" + _blok
    if entry["stage_out"] == "report":
        try:
            _lap_teks, _lap_belum = _redo.blok_laporan(_folder)
        except _cat.CatatanError as _e:
            await update.message.reply_text(str(_e) + "\nStage not run.")
            return
        except Exception:
            logger.exception("redo: failed to read notebook for report")
            _lap_teks, _lap_belum = "", []
            await update.message.reply_text("Failed to read the notebook. Report runs WITHOUT it. Check the log.")
        if _lap_teks:
            prompt += "\n\n" + _lap_teks
            if len(_lap_teks) > 30000:
                await update.message.reply_text("Warning: the notebook is large (" + str(len(_lap_teks)) + " characters), the report prompt grows too.")
        if _lap_belum:
            await update.message.reply_text(
                "Unfixed notes (BELUM DIFIX): " + ", ".join(_lap_belum)
                + ".\nUpstream results still contain that claim. The report is told to ignore it. Running /redo first is recommended.")
    _save_prompt_snapshot(session.audit_id, session.mode, system_prompt, prompt)
    msg = await update.message.reply_text(
        f"All fields complete. Running {entry['label']} for {session.audit_id}...\n"
        f"Calling the AI model, please wait..."
    )
    _perf_start = time.time()
    if session.mode == "CLIENT-REPORT":
        _max_regen = 3
        _regen_attempts = 0
        result = await call_hermes_api(system_prompt, prompt, audit_id=session.audit_id)
        while _needs_regenerate(_strip_internal_markers(result)) and _regen_attempts < _max_regen - 1:
            _regen_attempts += 1
            logger.warning(
                f"CLIENT-REPORT {session.audit_id}: regeneration #{_regen_attempts + 1} "
                f"(CJK or wrong title detected in the previous attempt)"
            )
            result = await call_hermes_api(system_prompt, prompt, audit_id=session.audit_id)
        if _needs_regenerate(_strip_internal_markers(result)):
            logger.error(
                f"CLIENT-REPORT {session.audit_id}: still not clean after {_max_regen}x "
                f"regeneration attempts, falling back to manual review flag"
            )
            result = (
                "**[MANUAL REVIEW REQUIRED - foreign characters or wrong title "
                f"detected after {_max_regen}x automatic regeneration attempts]**\n\n" + result
            )
    elif session.mode == "BOUNTY-SUBMIT":
        _max_regen_b = 3
        _regen_attempts_b = 0
        result = await call_hermes_api(system_prompt, prompt, audit_id=session.audit_id)
        while _has_cjk_leak(_strip_internal_markers(result)) and _regen_attempts_b < _max_regen_b - 1:
            _regen_attempts_b += 1
            logger.warning(
                f"BOUNTY-SUBMIT {session.audit_id}: regeneration #{_regen_attempts_b + 1} "
                f"(CJK terdeteksi di percobaan sebelumnya)"
            )
            result = await call_hermes_api(system_prompt, prompt, audit_id=session.audit_id)
        if _has_cjk_leak(_strip_internal_markers(result)):
            logger.error(
                f"BOUNTY-SUBMIT {session.audit_id}: still not clean after {_max_regen_b}x "
                f"regeneration attempts, falling back to manual review flag"
            )
            result = (
                "**[MANUAL REVIEW REQUIRED - foreign characters (CJK) detected after "
                f"{_max_regen_b}x automatic regeneration attempts]**\n\n" + result
            )
    else:
        _max_regen_generic = 3
        _regen_attempts_generic = 0
        result = await call_hermes_api(system_prompt, prompt, audit_id=session.audit_id)
        while _has_cjk_leak(_strip_internal_markers(result)) and _regen_attempts_generic < _max_regen_generic - 1:
            _regen_attempts_generic += 1
            logger.warning(
                f"{session.mode} {session.audit_id}: regeneration #{_regen_attempts_generic + 1} "
                f"(CJK terdeteksi di percobaan sebelumnya)"
            )
            result = await call_hermes_api(system_prompt, prompt, audit_id=session.audit_id)
        if _has_cjk_leak(_strip_internal_markers(result)):
            logger.error(
                f"{session.mode} {session.audit_id}: still not clean after {_max_regen_generic}x "
                f"regeneration attempts, falling back to manual review flag"
            )
            result = (
                "**[MANUAL REVIEW REQUIRED - foreign characters (CJK) detected after "
                f"{_max_regen_generic}x automatic regeneration attempts]**\n\n" + result
            )
    _perf_duration = time.time() - _perf_start
    if "[ERROR]" in result:
        _perf_status = "error"
    elif "_(processed via fallback" in result:
        _perf_status = "fallback"
    else:
        _perf_status = "success"
    if _perf_status == "success" and "[[MENUNGGU_JAWABAN]]" in result:
        _perf_status = "waiting_answer"
    _perf_error_reason = None
    if _perf_status == "error":
        if "Cloudflare failed (HTTP" in result:
            _perf_error_reason = "cloudflare_http_error"
        elif "Cloudflare timeout AND NVIDIA fallback failed" in result:
            _perf_error_reason = "cloudflare_timeout"
        elif "Cloudflare error (" in result:
            _perf_error_reason = "cloudflare_other_error"
        else:
            _perf_error_reason = "unknown"
    _log_perf(session.audit_id, session.mode, _perf_duration, _perf_status, error_reason=_perf_error_reason)
    result = _strip_internal_markers(result)
    if "[[MENUNGGU_JAWABAN]]" in result:
        _n1_text = result.replace("[[MENUNGGU_JAWABAN]]", "").strip()
        try:
            _h = os.path.join(audit_path(session.audit_id), ".history")
            os.makedirs(_h, exist_ok=True)
            with open(os.path.join(_h, f"{entry['stage_out']}.draft.{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.md"), "w", encoding="utf-8") as _f:
                _f.write(_n1_text)
        except Exception:
            logger.exception("N-1: saving draft failed")
        entry["ff_rounds"] = entry.get("ff_rounds", 0) + 1
        if entry["ff_rounds"] > 3:
            result = "**[DRAFT: limit of 3 Q&A rounds reached, not final]**\n\n" + _n1_text
    if "[[MENUNGGU_JAWABAN]]" in result:
        _clean_question = result.replace("[[MENUNGGU_JAWABAN]]", "").strip()
        pending_freeform_answer[chat_id] = {
            "entry": entry,
            "prior_prompt": prompt,
            "ai_question": _clean_question,
        }
        G03_FILE_THRESHOLD = 1000
        _g03_sent_file = False
        if len(_clean_question) > G03_FILE_THRESHOLD:
            _g03_path = os.path.join(
                "/tmp",
                f"{session.audit_id}_{entry['stage_out']}_pertanyaan_"
                + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".md",
            )
            try:
                with open(_g03_path, "w", encoding="utf-8") as _gf:
                    _gf.write(_clean_question)
                with open(_g03_path, "rb") as _gd:
                    await update.message.reply_document(
                        document=_gd,
                        filename=f"{session.audit_id}_{entry['stage_out']}_pertanyaan.md",
                        caption="Full text attached. The questions are at the end of the file. Reply with plain text.",
                    )
                _g03_sent_file = True
            except Exception:
                logger.exception("G-03: sending question file failed")
            finally:
                try:
                    os.remove(_g03_path)
                except Exception:
                    pass
        if _g03_sent_file:
            _display_question = None
        elif len(_clean_question) > 3900:
            _display_question = (
                "[Sending the file failed. Showing the end of the text (total "
                + str(len(_clean_question)) + " karakter).]\n\n"
                + _clean_question[-3900:]
            )
        else:
            _display_question = _clean_question
        if _display_question is not None:
            for part in chunk_send(markdown_to_html(_display_question)):
                await safe_reply_html(update.message, part)
        await update.message.reply_text(
            "\u23f3 Waiting for your answer to the questions above. Reply with plain text."
        )
        return
    if session.mode in ("CLIENT-REPORT", "BOUNTY-SUBMIT"):
        result = _clean_client_report(result)
    _static_report_modes = {
        "SCOPE", "INVARIANT-DEFINE", "REVIEW-AUDIT",
        "GOV-SCOPE", "GOV-AUDIT", "OPSEC-SCOPE", "OPSEC-AUDIT",
        "CLIENT-REPORT", "COMBINED-REPORT",
    }
    if session.mode in _static_report_modes:
        from static_analysis_state import (
            load_status as _load_final_sa_status,
            sync_report_text as _sync_final_sa_text,
            overall_status as _overall_final_sa_status,
        )
        _final_code = load_stage(session.audit_id, "code") or ""
        _final_sa_state = _load_final_sa_status(
            audit_path(session.audit_id), _final_code
        )
        result = _sync_final_sa_text(result, _final_sa_state)

        if session.mode in ("CLIENT-REPORT", "COMBINED-REPORT"):
            if "**STATUS STATIC ANALYSIS (SUMBER SISTEM):**" not in result:
                result += (
                    "\n\n---\n"
                    "**STATUS STATIC ANALYSIS (SUMBER SISTEM):**\n"
                    + _overall_final_sa_status(_final_sa_state)
                )

    bounty_report_body = None
    bounty_auditor_note = None
    if session.mode == "BOUNTY-SUBMIT":
        _fix_warning = _get_fix_status_warning(session.audit_id, result)
        bounty_report_body, bounty_auditor_note = _split_bounty_report_and_note(result)
        if _fix_warning:
            bounty_auditor_note = (bounty_auditor_note + "\n\n" + _fix_warning) if bounty_auditor_note else _fix_warning
    if _perf_status == "error":
        await update.message.reply_text(
            f"\u274c Failed to run {entry['label']} for {session.audit_id}.\n\n"
            + result +
            "\n\nResult NOT saved (the old stage, if any, is intact). "
            "Please try again shortly."
        )
        return
    _ingat = []
    if _nomor:
        result, _ingat = _redo.periksa(result, _folder, entry["stage_out"], _nomor)
    _lap_ingat = []
    if entry["stage_out"] == "report":
        try:
            _lap_ingat = _redo.periksa_laporan(result, _folder)
        except Exception:
            logger.exception("redo: failed to check report")
            _lap_ingat = []
    if entry["stage_out"] == "fix":
        _append_fix_stage_dedup(session.audit_id, session.values.get("BUG_ID", ""), result)
    else:
        save_stage(session.audit_id, entry["stage_out"], result)
    try:
        _redo.selesai(_folder, entry["stage_out"], _nomor)
    except Exception:
        logger.exception("redo: failed to mark status")
        await update.message.reply_text("Result saved, but updating the note/BASI status failed.")
    if _lap_ingat:
        await update.message.reply_text(
            ("\u26a0\ufe0f The report still contains previously refuted claims:\n" + "\n".join(_lap_ingat))[:3900])
    if _nomor:
        await update.message.reply_text(
            ("Notes used: " + ", ".join("K" + str(n) for n in _nomor)
             + ". Status PERLU CEK."
             + ("\n\u26a0\ufe0f " + "\n\u26a0\ufe0f ".join(_ingat) if _ingat else ""))[:3900])
    sol_path = None
    sol_fixed = False
    if session.mode in SOL_EXTRACT_MODES:
        sol_path, sol_fixed = save_sol_file(session.audit_id, entry["stage_out"], result)
        try:
            _k1b_hp = os.path.join(audit_path(session.audit_id), entry["stage_out"] + "_attempts.json")
            if os.path.exists(_k1b_hp):
                with open(_k1b_hp, "r", encoding="utf-8") as _k1b_f:
                    _k1b_hist = json.load(_k1b_f)
                _k1b_last = _k1b_hist[-1] if _k1b_hist else {}
                if _k1b_last.get("replaced"):
                    await update.message.reply_text(
                        "Active file REPLACED by stage " + str(entry["stage_out"]) +
                        " (attempt ke-" + str(_k1b_last.get("attempt")) + "): " +
                        ", ".join(_k1b_last["replaced"]) +
                        ". The old version is saved in versions/ in the audit folder."
                    )
        except Exception:
            logger.exception("K1-B2: failed to send file replacement message")
    if session.mode == "FIX" and sol_path:
        with open(sol_path, "r", encoding="utf-8") as _f:
            clean_code = _f.read()
        save_stage(session.audit_id, "code_pending_fix", clean_code)
        await update.message.reply_text(
            "Fix saved as pending. Run /approve_fix " + session.audit_id +
            " to apply it and automatically trigger PoC draft validation (mismatch detection, "
            "draft generation, and diff review)."
        )
    elif session.mode == "FIX" and not sol_path:
        save_stage(session.audit_id, "code_raw_pending", result)
        await update.message.reply_text(
            "⚠️ FIX finished but Solidity extraction failed - stage 'code' was NOT "
            "updated automatically.\n\n"
            "Raw AI output is saved in stage 'code_raw_pending'. Check it manually, "
            "fix the .sol file if needed, then run /sync_code "
            f"{session.audit_id} to refill stage 'code' before /run_poc."
        )
    _gate_failed = False
    if session.mode == "INVARIANT-TEST" and sol_path:
        await update.message.reply_text("🔍 Automatic compile check for the INVARIANT-TEST result (may take up to ~3 minutes)...")
        _gate_res = run_forge_test(session.audit_id, fuzz=False)
        _gate_attempt = 0
        while _gate_res.get("category") == "COMPILE_ERROR" and _gate_attempt < 2:
            _gate_attempt += 1
            await update.message.reply_text(
                f"⚠️ Compile error in the INVARIANT-TEST result. Trying an automatic fix (Attempt {_gate_attempt}/2)..."
            )
            _gate_fail = _gate_res.get("fail_detail", "Unknown compile error")
            _record_poc_lesson(session.audit_id, "invarianttest", _gate_fail, context="invarianttest")
            _gate_files = []
            try:
                _k1g_pat = ["verify_poc*.sol", "*Handler.sol", "*Invariants.t.sol", "*Invariants.sol", "Mock*.sol"]
                for _k1g_n, _k1g_c in _k1a2_extra_files(audit_path(session.audit_id), str(_gate_fail) + chr(10) + str(_gate_res.get("output", "")), _k1g_pat):
                    _gate_files.append(f"// FILE: {_k1g_n}" + chr(10) + _k1g_c)
                    logger.warning(f"K1-G: file {_k1g_n} added to the gate prompt because a compiler error names it (audit {session.audit_id})")
            except Exception:
                logger.exception("K1-G: failed to add file from error message")
            for _pat in ["verify_poc*.sol", "*Handler.sol", "*Invariants.t.sol", "*Invariants.sol", "Mock*.sol"]:
                for _fp in sorted(glob.glob(os.path.join(audit_path(session.audit_id), _pat))):
                    _fn = os.path.basename(_fp)
                    with open(_fp, "r", encoding="utf-8") as _gf:
                        _gate_files.append(f"// FILE: {_fn}" + chr(10) + _gf.read())
            _gate_target = load_stage(session.audit_id, "code") or ""
            _gate_prompt = (
                f"Below are the invariant test files that failed to compile and their target contracts." + chr(10) + chr(10) +
                f"Compiler error message:" + chr(10) + "```" + chr(10) + _gate_fail + chr(10) + "```" + chr(10) + chr(10) +
                f"Target contract code:" + chr(10) + "```solidity" + chr(10) + _gate_target + chr(10) + "```" + chr(10) + chr(10) +
                f"Existing test files:" + chr(10) + chr(10).join(_gate_files) + chr(10) + chr(10) +
                f"Instructions: Fix the compile errors above. Return ALL test files that need changes using the marker `// FILE: filename.sol`. Do not return files that need no change. Make sure EVERY function called on another contract (including public array length getters) is actually defined in that contract."
            )
            _gate_sys = "You are an expert Solidity smart contract auditor and Foundry developer. Fix the compilation errors in the test files."
            try:
                _gate_ai = await call_hermes_api(_gate_sys, _gate_prompt, audit_id=session.audit_id)
                if not _gate_ai or _gate_ai.startswith("[ERROR]"):
                    break
                _gate_blocks = extract_solidity_blocks(_gate_ai)
                if not _gate_blocks:
                    break
                _k1g2_accepted = set()
                try:
                    _k1g2_b, _k1g2_rej, _k1g2_fo = k1g_guard_blocks(_gate_blocks, audit_path(session.audit_id), str(_gate_fail) + chr(10) + str(_gate_res.get("output", "")))
                    _gate_blocks = _k1g2_b
                    _k1g2_accepted = set(os.path.basename(str(_n)) for _n, _c in _gate_blocks)
                    if _k1g2_rej:
                        await update.message.reply_text("Gate attempt " + str(_gate_attempt) + ": block REJECTED by guard (file not overwritten): " + ", ".join(str(_n) + " [" + _r + "]" for _n, _r in _k1g2_rej))
                except Exception:
                    logger.exception("K1-G2: guard gate failed, using original block")
                    _k1g2_accepted = set(os.path.basename(str(_n)) for _n, _c in _gate_blocks if _n)
                _gate_clean_ts = int(time.time())
                for _pat in ["verify_poc*.sol", "*Handler.sol", "*Invariants.t.sol", "*Invariants.sol", "Mock*.sol"]:
                    for _old_fp in glob.glob(os.path.join(audit_path(session.audit_id), _pat)):
                        if os.path.basename(_old_fp).endswith(".sol"):
                            if _pat == "verify_poc*.sol" and os.path.basename(_old_fp) not in _k1g2_accepted:
                                continue
                            _k1b_archive(session.audit_id, os.path.basename(_old_fp), entry["stage_out"])
                            _bak_fp = _old_fp + f".bak_gateclean_{_gate_clean_ts}"
                            try:
                                shutil.move(_old_fp, _bak_fp)
                            except Exception:
                                logger.exception(f"GATE CLEANUP: backup failed {_old_fp}")
                for _gfn, _gcode in _gate_blocks:
                    with open(os.path.join(audit_path(session.audit_id), os.path.basename(_gfn)), "w", encoding="utf-8") as _gf:
                        _gf.write(_gcode)
                try:
                    _k1g_dir = audit_path(session.audit_id)
                    os.makedirs(os.path.join(_k1g_dir, "attempts"), exist_ok=True)
                    with open(os.path.join(_k1g_dir, "attempts", f"invariant_attempt_{_gate_attempt}.md"), "w", encoding="utf-8") as _k1g_af:
                        _k1g_af.write(_gate_ai)
                    _k1g_moved = list(_K1B_REPLACED.get((session.audit_id, entry["stage_out"]), []))
                    _k1b_record(session.audit_id, entry["stage_out"], [os.path.basename(_n) for _n, _c in _gate_blocks if _n])
                    if _k1g_moved:
                        await update.message.reply_text(
                            "Gate INVARIANT-TEST attempt " + str(_gate_attempt) + ": old files MOVED out of the active folder: " +
                            ", ".join(_k1g_moved) + ". Copies are in versions/ and .bak_gateclean_*."
                        )
                except Exception:
                    logger.exception("K1-G: gate trace/history/message failed")
                _gate_res = run_forge_test(session.audit_id, fuzz=False)
            except Exception:
                logger.exception("GATE INVARIANT-TEST: compile fix retry failed")
                break
        if _gate_res.get("category") == "COMPILE_ERROR" or "error" in _gate_res:
            _gate_detail = _gate_res.get("fail_detail") or _gate_res.get("error", "Unknown")
            await update.message.reply_text(
                "❌ INVARIANT-TEST NOT finished: generated result FAILED to compile after "
                + str(_gate_attempt) + "x percobaan perbaikan otomatis." + chr(10) + chr(10) +
                "Detail error:" + chr(10) + _gate_detail + chr(10) + chr(10) +
                "Generated files are KEPT in the audit folder for manual fixing. "
                "Do not treat this stage as finished."
            )
            _gate_failed = True
        else:
            await update.message.reply_text("✅ Automatic compile check: OK -- the INVARIANT-TEST result compiles.")
    if _gate_failed:
        status_text = f"⚠️ {entry['label']} FAILED to compile for {session.audit_id} (see error details above). Generated files are attached below for manual fixing:"
    else:
        status_text = f"{entry['label']} finished for {session.audit_id}. Result below:"
    if sol_path:
        status_text += f"\n\nSolidity code extracted to: {os.path.basename(sol_path)}"
        if session.mode == "FIX":
            status_text += "\n\n⏳ The fixed code is still PENDING (not yet in the active 'code' stage). Run /approve_fix " + session.audit_id + " after review to apply it."
        if sol_fixed:
            status_text += "\n⚠️ Code formatting was auto-fixed (indentation/crammed comments). Check manually before /run_poc or /run_fuzz."
    await msg.edit_text(status_text)
    if entry["label"] in ("client_report", "bounty_submit", "audit_review",
                           "audit_invarianttest", "audit_verify", "audit_fix",
                           "gov_scope", "gov_audit", "opsec_audit", "combined_report") or len(result) > 3500:
        _file_content = bounty_report_body if (session.mode == "BOUNTY-SUBMIT" and bounty_report_body is not None) else result
        report_path = f"/tmp/{session.audit_id}_{entry['label']}_{int(time.time())}.md"
        with open(report_path, "w", encoding="utf-8") as _rf:
            _rf.write(_file_content)
        with open(report_path, "rb") as _doc:
            await update.message.reply_document(
                document=_doc,
                filename=f"{session.audit_id}_{entry['label']}.md",
                caption=(
                    f"⚠️ {entry['label']} FAILED to compile for {session.audit_id}. Generated files attached for manual fixing."
                    if _gate_failed else
                    f"{entry['label']} finished for {session.audit_id}. Full report attached."
                )
            )
        if session.mode == "BOUNTY-SUBMIT" and bounty_auditor_note:
            note_path = f"/tmp/{session.audit_id}_{entry['label']}_catatan_{int(time.time())}.md"
            with open(note_path, "w", encoding="utf-8") as _nf:
                _nf.write(bounty_auditor_note)
            with open(note_path, "rb") as _ndoc:
                await update.message.reply_document(
                    document=_ndoc,
                    filename=f"{session.audit_id}_{entry['label']}_CATATAN_UNTUK_AUDITOR.md",
                    caption="Note for the Auditor (not part of the report) - attached separately."
                )
        if entry["label"] == "client_report":
            try:
                import state_manager as _sm
                _master_path = os.path.join(_sm._audit_dir(session.audit_id), "contract_master", "TreasuryDAO.sol")
                if os.path.exists(_master_path):
                    with open(_master_path, "r", encoding="utf-8") as _mf:
                        _master_code_text = _mf.read()
                    _md_wrapped = (
                        f"# {session.audit_id} - TreasuryDAO.sol (FINAL, contract_master)\n\n"
                        "```solidity\n" + _master_code_text + "\n```\n"
                    )
                    _md_code_path = f"/tmp/{session.audit_id}_TreasuryDAO_FINAL_{int(time.time())}.md"
                    with open(_md_code_path, "w", encoding="utf-8") as _mwf:
                        _mwf.write(_md_wrapped)
                    with open(_md_code_path, "rb") as _codedoc:
                        await update.message.reply_document(
                            document=_codedoc,
                            filename=f"{session.audit_id}_TreasuryDAO_FINAL.md",
                            caption="Final contract code (contract_master) attached as a separate file."
                        )
                else:
                    await update.message.reply_text(
                        "⚠️ contract_master/TreasuryDAO.sol not found -- "
                        "final code file NOT attached. Check the state manager."
                    )
            except Exception as _e:
                await update.message.reply_text(
                    f"⚠️ Failed to attach final code from state manager: {_e}"
                )
    else:
        for part in chunk_send(markdown_to_html(result)):
            await safe_reply_html(update.message, part)
