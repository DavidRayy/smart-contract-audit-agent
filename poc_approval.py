import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
import hermes_coverage_guard
import glob
from datetime import datetime
from ai_client import CF_ACCOUNT_ID, OPENROUTER_MODEL_PRIMARY, call_hermes_api
from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner
from forge_exec import FOUNDRY_BIN, FUZZ_INVARIANT_RUNS, _filter_poc_paths_by_fix_manifest, _prepare_foundry_target, run_forge_test
from poc_draft import POC_STATIC_CHECKLIST, _ai_crosscheck_poc_intent, _generate_poc_draft, _generate_poc_negatif_draft
from sol_storage import _K1B_REPLACED, _k1b_archive, _k1b_record, save_sol_file, _detect_poc_mismatch
from code_checks import _FOREIGN_SCRIPT_PATTERN, _K1G_CN, _extract_bare_file_blocks, extract_solidity_blocks, k1g_guard_blocks, _k1c_filter_for_poc, _scan_precondition_antipatterns, _observe_wider_pattern, _detect_target_redefinition, _needs_regenerate, _has_cjk_leak
from solidity_utils import _sanitize_finding_id, _sanitize_solidity_output, _dedupe_spdx_pragma_duplicates, _find_unguarded_mock_functions, _check_missing_target_contract, check_duplicate_functions, _detect_special_components, _diagnose_compile_error, _extract_contract_name_from_code, _extract_solidity_from_draft_md, _sanitize_code_prefix, _check_poc_markdown_contamination
from formatting import _strip_internal_markers, markdown_to_html, chunk_send, html_balanced, _clean_cell_stripfmt, strip_audit_style_formatting, safe_reply_html
from skill_prompts import HERMES_DIR, read_skill, SKILL_MARKER, get_skill_for_mode, read_soul, PREFILL_RULES, _prefill_hint, _contradiction_warnings, _P2_LOGGED, _session_contradiction_notes, _find_field_context, _ask_next_field, build_system_prompt, _save_prompt_snapshot
from bot_state import pending_code, pending_sessions, pending_batch_confirm, pending_poc_negatif, pending_poc_retry_approval, pending_chat, pending_freeform_answer, pending_external, pending_verify_code, pending_delete_confirm, pending_manual
import logging

logger = logging.getLogger(__name__)


async def _run_tahap45_tahap6_flow(update, audit_id, clean_code, old_code=None):
    _poc_mismatch_msg, _mismatch_dict = _detect_poc_mismatch(audit_id, clean_code, old_code=old_code)
    if _poc_mismatch_msg:
        await update.message.reply_text(_poc_mismatch_msg)
        try:
            if _mismatch_dict:
                await update.message.reply_text(f"PoC mismatch detected for {audit_id}, regenerating draft (with automatic compile check), please wait. DO NOT run other commands for this audit until the draft has been sent.")
                _draft_files = await _generate_poc_draft(audit_id, clean_code, _mismatch_dict)
                if _draft_files:
                    for _df in _draft_files:
                        try:
                            _dfp = os.path.join(audit_path(audit_id), _df)
                            await update.message.reply_document(document=open(_dfp, "rb"), filename=_df)
                        except Exception:
                            logger.exception(f"Failed to send draft file {_df} to Telegram")
                    await update.message.reply_text(
                        "📝 Draft PoC diupdate otomatis: " + ", ".join(_draft_files) +
                        "\n\nReview it, then run /approve_poc_draft " + audit_id +
                        " to apply it, or ignore this draft if it is not suitable."
                    )
        except Exception:
            logger.exception(f"Stage 5: failed to process draft for {audit_id}")
    if not _poc_mismatch_msg:
        await _run_tahap6_diff_review_flow(update, audit_id, new_code=clean_code)


async def approve_poc_draft(update, context):
    if not context.args:
        await update.message.reply_text("Format: /approve_poc_draft <audit_id> [nama_draft.md opsional]")
        return
    audit_id = context.args[0]
    try:
        draft_paths = sorted(glob.glob(os.path.join(audit_path(audit_id), "*_draft.md")))
        if len(context.args) > 1:
            wanted = context.args[1]
            draft_paths = [p for p in draft_paths if os.path.basename(p) == wanted]
        if not draft_paths:
            await update.message.reply_text(f"No draft file (*_draft.md) found for {audit_id}.")
            return
        pending = []
        skipped = []
        for draft_path in draft_paths:
            with open(draft_path, "r", encoding="utf-8") as f: md_text = f.read()
            sol_code = _extract_solidity_from_draft_md(md_text)
            if not sol_code:
                skipped.append(os.path.basename(draft_path))
                continue
            draft_name = os.path.basename(draft_path)
            target_sol = draft_name[:-len("_draft.md")] + ".sol"
            target_path = os.path.join(audit_path(audit_id), target_sol)
            had_existing = os.path.exists(target_path)
            old_content = None
            if had_existing:
                with open(target_path, "r", encoding="utf-8") as f: old_content = f.read()
            pending.append({"draft_path": draft_path, "target_path": target_path, "target_sol": target_sol, "sol_code": sol_code, "had_existing": had_existing, "old_content": old_content})
        if skipped:
            await update.message.reply_text("⚠️ Failed to extract Solidity code from: " + ", ".join(skipped) + ", dilewati.")
        if not pending:
            await update.message.reply_text("No draft was applied.")
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        force_overwrite = "--force-overwrite" in context.args
        merged_code_map = {}
        for item in pending:
            new_sol = item["sol_code"]
            report_lines = []
            if item["had_existing"] and "Invariants" in item["target_sol"] and not force_overwrite:
                try:
                    from invariant_integrity_guard import (
                        merge_missing_functions, check_semantic_drift, check_renamed_drift
                    )
                    merged_sol, missing_list, renamed_list = merge_missing_functions(item["old_content"], new_sol)
                    if missing_list:
                        report_lines.append("Auto-restored: " + ", ".join(missing_list))
                    drift_list = check_semantic_drift(item["old_content"], merged_sol)
                    for d in drift_list:
                        report_lines.append("DRIFT (" + d["issue"] + ") in " + d["function"] + ": dropped_calls=" + ", ".join(d.get("dropped_calls", [])))
                    for r in renamed_list:
                        report_lines.append("RENAME-DRIFT: " + r["old_name"] + " -> " + r["new_name"] + " (" + r["note"] + ")")
                    new_sol = merged_sol
                except Exception:
                    logger.exception("invariant_integrity_guard failed, using original draft without merge")
                    new_sol = item["sol_code"]
                    report_lines = []
            elif force_overwrite:
                report_lines.append("(--force-overwrite dipakai, auto-merge DILEWATI sesuai permintaan)")
            item["sol_code"] = new_sol
            item["_integrity_report"] = " | ".join(report_lines)
            merged_code_map[item["target_sol"]] = new_sol
            if item["had_existing"]:
                shutil.copy(item["target_path"], item["target_path"] + ".bak_manual_" + ts)
            with open(item["target_path"], "w", encoding="utf-8") as f: f.write(item["sol_code"])
        try:
            from hermes_integrity import _find_duplicate_contract_names
            all_sol_paths = glob.glob(os.path.join(audit_path(audit_id), "*.sol"))
            all_sol_map = {}
            for p in all_sol_paths:
                with open(p, "r", encoding="utf-8") as f2:
                    all_sol_map[os.path.basename(p)] = f2.read()
            dup_names = _find_duplicate_contract_names(all_sol_map)
            if dup_names:
                dup_lines = []
                for name, files in dup_names.items():
                    dup_lines.append(name + " -> " + ", ".join(files))
                warn_msg = ("⚠️ WARNING (non-blocking): the same contract name was detected "
                    "in more than one .sol file in this audit. Solidity "
                    "ALLOWS this as long as there is no ambiguous cross-import, so it is "
                    "NOT blocked - but it risks match-contract ambiguity and "
                    "confusing the reviewer. Please check manually:\n" + "\n".join(dup_lines))
                for i in range(0, len(warn_msg), 3500):
                    await update.message.reply_text(warn_msg[i:i+3500])
        except Exception:
            logger.exception("Duplicate contract name guard failed to run, continuing without this warning")

        check_res = run_forge_test(audit_id)
        category = check_res.get("category")
        if category == "COMPILE_ERROR" or (category is None and check_res.get("error")):
            for item in pending:
                if item["had_existing"]:
                    with open(item["target_path"], "w", encoding="utf-8") as f: f.write(item["old_content"])
                else:
                    if os.path.exists(item["target_path"]): os.remove(item["target_path"])
            fail_detail = check_res.get("fail_detail") or check_res.get("error") or "No details available."
            await update.message.reply_text("❌ COMPILE CHECK FAILED - draft NOT applied (original file restored). The .md draft is kept for revision. Compiler error summary: " + str(fail_detail)[:1500])
            return
        applied = []
        for item in pending:
            os.remove(item["draft_path"])
            applied.append(item["target_sol"])
        await update.message.reply_text("✅ Passed compile check. Draft applied to: " + ", ".join(applied) + "(Old file backup saved with suffix .bak_manual_<timestamp>)")
        precondition_warnings = []
        for item in pending:
            found = _scan_precondition_antipatterns(item["sol_code"])
            if found:
                precondition_warnings.append(item["target_sol"] + ": " + " | ".join(found))
        if precondition_warnings:
            await update.message.reply_text("SUGGESTION (precondition scan, not a block): " + " || ".join(precondition_warnings))
        save_stage(audit_id, "poc_pending_review", "\n\n".join(merged_code_map.values()))
        integrity_msgs = []
        for item in pending:
            rpt = item.get("_integrity_report", "")
            if rpt:
                integrity_msgs.append(item["target_sol"] + ": " + rpt)
        if integrity_msgs:
            full_msg = "🔧 AUTO-RESTORE / DRIFT WARNING:\n" + "\n".join(integrity_msgs)
            for i in range(0, len(full_msg), 3500):
                await update.message.reply_text(full_msg[i:i+3500])
        await _run_tahap6_diff_review_flow(update, audit_id, new_code=load_stage(audit_id, "code"))
    except Exception:
        logger.exception(f"approve_poc_draft failed for {audit_id}")
        await update.message.reply_text("⚠️ Failed to apply draft. Check the server log.")


async def reject_poc_draft(update, context):
    if not context.args:
        await update.message.reply_text("Format: /reject_poc_draft <audit_id> [nama_draft.md opsional]")
        return
    audit_id = context.args[0]
    try:
        draft_paths = sorted(glob.glob(os.path.join(audit_path(audit_id), "*_draft.md")))
        if len(context.args) > 1:
            wanted = context.args[1]
            draft_paths = [p for p in draft_paths if os.path.basename(p) == wanted]
        if not draft_paths:
            await update.message.reply_text(f"No draft file (*_draft.md) found for {audit_id}.")
            return
        
        rejected = []
        for draft_path in draft_paths:
            try:
                os.remove(draft_path)
                rejected.append(os.path.basename(draft_path))
            except Exception as e:
                logger.warning(f"Failed to delete draft {draft_path}: {e}")
        
        hermes_coverage_guard._log_decision(audit_id, "reject_poc_draft", {
            "rejected_drafts": rejected,
            "reason": "User rejected draft via /reject_poc_draft",
            "preserved_files": "Original .sol file unchanged"
        }, audit_path)
        _trend_warning = hermes_coverage_guard._check_coverage_trend(audit_id, audit_path)
        
        await update.message.reply_text(
            "\u274c Draft rejected and deleted: " + ", ".join(rejected) +
            "\n\nThe original .sol file is kept. "
            "Run /run_poc " + audit_id + " with the original version."
        )
        if _trend_warning:
            await update.message.reply_text("\u26a0 " + _trend_warning)
    except Exception:
        logger.exception(f"reject_poc_draft failed for {audit_id}")
        await update.message.reply_text("\u26a0 Failed to reject draft. Check the server log.")


async def approve_poc_negatif(update, context):
    if len(context.args) < 2:
        await update.message.reply_text("Format: /approve_poc_negatif <audit_id> <nama_draft.md>")
        return
    audit_id = context.args[0]
    draft_name = context.args[1]
    try:
        draft_path = os.path.join(audit_path(audit_id), draft_name)
        if not os.path.exists(draft_path):
            await update.message.reply_text(f"Draft {draft_name} not found for {audit_id}.")
            return
        with open(draft_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        func_code = _extract_solidity_from_draft_md(md_text)
        if not func_code:
            await update.message.reply_text(f"⚠️ Failed to extract Solidity code from {draft_name}.")
            return
        poc_path = os.path.join(audit_path(audit_id), "verify_poc.sol")
        if not os.path.exists(poc_path):
            await update.message.reply_text(f"verify_poc.sol not found for {audit_id}.")
            return
        with open(poc_path, "r", encoding="utf-8") as f:
            poc_content = f.read()
        last_brace_idx = poc_content.rfind("}")
        if last_brace_idx == -1:
            await update.message.reply_text("⚠️ No closing brace found in verify_poc.sol - unrecognized file format, cancelled.")
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy(poc_path, poc_path + ".bak_manual_" + ts)
        new_poc_content = (
            poc_content[:last_brace_idx].rstrip() + "\n\n    " +
            func_code.strip() + "\n" + poc_content[last_brace_idx:]
        )
        with open(poc_path, "w", encoding="utf-8") as f:
            f.write(new_poc_content)
        os.remove(draft_path)
        await update.message.reply_text(
            f"✅ Negative PoC function inserted into verify_poc.sol for {audit_id}.\n"
            f"(Old file backup saved with suffix .bak_manual_{ts})\n\n"
            f"Run /run_poc {audit_id} to see the result."
        )
    except Exception:
        logger.exception(f"approve_poc_negatif failed for {audit_id}")
        await update.message.reply_text("⚠️ Failed to insert negative PoC draft. Check the server log.")


async def retry_poc_draft(update, context):
    if not context.args:
        await update.message.reply_text("Format: /retry_poc_draft <audit_id>")
        return
    audit_id = context.args[0]
    try:
        code_path = os.path.join(audit_path(audit_id), "code.md")
        if not os.path.exists(code_path):
            await update.message.reply_text(f"No 'code' stage saved for {audit_id}. Run /audit_fix first.")
            return
        with open(code_path, "r", encoding="utf-8") as f:
            clean_code = f.read()
        poc_mismatch_msg, mismatch_dict = _detect_poc_mismatch(audit_id, clean_code)
        if not poc_mismatch_msg:
            await update.message.reply_text(f"No PoC mismatch detected for {audit_id}. No new draft needed.")
            return
        await update.message.reply_text(poc_mismatch_msg)
        if not mismatch_dict:
            return
        await update.message.reply_text(f"Trying to regenerate the PoC draft for {audit_id} (with automatic compile check), please wait (may take several minutes if the main AI provider fails). DO NOT run other commands for this audit until the draft has been sent.")
        draft_files = await _generate_poc_draft(audit_id, clean_code, mismatch_dict)
        if draft_files:
            for _df in draft_files:
                try:
                    _dfp = os.path.join(audit_path(audit_id), _df)
                    await update.message.reply_document(document=open(_dfp, "rb"), filename=_df)
                except Exception:
                    logger.exception(f"Failed to send draft file {_df} to Telegram")
            await update.message.reply_text(
                "📝 Draft PoC berhasil diupdate: " + ", ".join(draft_files) +
                "\n\nReview it, then run /approve_poc_draft " + audit_id +
                " to apply it."
            )
        else:
            await update.message.reply_text("⚠️ Failed to generate draft (all AI providers probably failed). Try again later.")
    except Exception:
        logger.exception(f"retry_poc_draft failed for {audit_id}")
        await update.message.reply_text("⚠️ Failed to run retry_poc_draft. Check the server log.")


class DiffReviewError(Exception):
    pass


async def _run_diff_review(aid, new_code=None):
    base = load_stage(aid, "code_base")
    new = new_code if new_code is not None else load_stage(aid, "code")
    if base is None:
        raise DiffReviewError(f"No base version yet for {aid}. Run /save_base {aid} first (before sending new code).")
    if new is None:
        raise DiffReviewError(f"No new code version yet for {aid}.")
    if base == new:
        raise DiffReviewError("Warning: code_base and the current code are identical - make sure you sent the new version after /save_base.")
    skill = read_skill("audit-verify-fpcheck")
    soul = read_soul()
    system_prompt = soul + "\n\n" + skill
    user_prompt = (
        f"MODE: DIFF-REVIEW\n\n"
        f"BASE VERSION:\n```solidity\n{base}\n```\n\n"
        f"NEW VERSION:\n```solidity\n{new}\n```\n\n"
        f"FOKUS: regression check + fix validation + new bug introduced"
    )
    result = await call_hermes_api(system_prompt, user_prompt, audit_id=aid)
    save_stage(aid, "diff_review", result)
    md_name = "diff_review.md"
    md_path = os.path.join(audit_path(aid), md_name)
    md_content = (
        "# DIFF-REVIEW: " + aid + "\n\n"
        "**Waktu:** " + datetime.now().isoformat() + "\n\n"
        "---\n\n" + result + "\n"
    )
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)
    return result, md_path


async def _run_tahap6_diff_review_flow(update, aid, new_code=None):
    try:
        await update.message.reply_text(
            "📋 Before continuing, checklist:\n\n"
            "1. Old PoC has been updated (if there was a mismatch) ✅\n"
            "2. PoC assertions - do they match the new behavior? (check manually)\n"
            "3. Have new/changed functions been checked for access control/bypass/DoS?\n\n"
            "🔬 Running automatic DIFF-REVIEW..."
        )
        result, md_path = await _run_diff_review(aid, new_code=new_code)
        try:
            await update.message.reply_document(document=open(md_path, "rb"), filename=os.path.basename(md_path))
        except Exception:
            logger.exception(f"Failed to send diff_review.md for {aid}")
            for part in chunk_send(markdown_to_html(result)):
                await safe_reply_html(update.message, part)
        chat_id = update.effective_chat.id
        _severity_pattern_gate6 = re.compile(r'\b(Critical|High)\b', re.IGNORECASE)
        _has_critical_high_gate6 = bool(_severity_pattern_gate6.search(result))
        pending_poc_negatif[chat_id] = {"aid": aid, "code": new_code if new_code is not None else load_stage(aid, "code"), "high_risk": _has_critical_high_gate6}
        await update.message.reply_text(
            "Check the DIFF-REVIEW result above.\n\n"
            "Any finding you want to prove with a negative PoC (Stage 7)? "
            "Type its description now (e.g. 'prove a non-owner can call "
            "requestSweep without reverting').\n\n" +
            (f"Or type 'skip' if it is already safe, then run /run_poc {aid} for the final Stage 8."
             if not _has_critical_high_gate6 else
             f"⚠️ DIFF-REVIEW found CRITICAL/HIGH findings. To skip without a negative PoC, "
             f"type exactly: 'i understand the risk, continue {aid}' (not just 'skip'). "
             f"Or type a negative PoC description to prove/disprove the finding first.")
        )
    except DiffReviewError as e:
        await update.message.reply_text(f"⚠️ Stage 6 (automatic diff review) skipped: {e}")
    except Exception:
        logger.exception(f"Stage 6: automatic diff_review failed for {aid}")
        await update.message.reply_text(
            f"⚠️ Stage 6 (automatic diff review) failed to run. Run manually: /diff_review {aid}"
        )


async def diff_review(update, context):
    if not context.args:
        await update.message.reply_text("Format: /diff_review <audit_id>")
        return
    aid = context.args[0]
    msg = await update.message.reply_text(f"Running DIFF-REVIEW for {aid}...")
    try:
        result, md_path = await _run_diff_review(aid)
    except DiffReviewError as e:
        await update.message.reply_text(str(e))
        return
    await msg.edit_text(f"DIFF-REVIEW finished for {aid}. Result sent below:")
    try:
        await update.message.reply_document(document=open(md_path, "rb"), filename=os.path.basename(md_path))
    except Exception:
        logger.exception(f"Failed to send diff_review.md for {aid}")
        for part in chunk_send(markdown_to_html(result)):
            await safe_reply_html(update.message, part)
