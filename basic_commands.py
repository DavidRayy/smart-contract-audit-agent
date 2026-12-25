import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
from datetime import datetime
from ai_client import CF_ACCOUNT_ID, OPENROUTER_MODEL_PRIMARY, call_hermes_api
from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner
from command_handlers import start, help_cmd, panduan, skills
from solidity_utils import _sanitize_finding_id, _sanitize_solidity_output, _dedupe_spdx_pragma_duplicates, _find_unguarded_mock_functions, _check_missing_target_contract, check_duplicate_functions, _detect_special_components, _diagnose_compile_error, _extract_contract_name_from_code, _extract_solidity_from_draft_md, _sanitize_code_prefix, _check_poc_markdown_contamination
from skill_prompts import HERMES_DIR, read_skill, SKILL_MARKER, get_skill_for_mode, read_soul, PREFILL_RULES, _prefill_hint, _contradiction_warnings, _P2_LOGGED, _session_contradiction_notes, _find_field_context, _ask_next_field, build_system_prompt, _save_prompt_snapshot
from bot_state import pending_code, pending_sessions, pending_batch_confirm, pending_poc_negatif, pending_poc_retry_approval, pending_chat, pending_freeform_answer, pending_external, pending_verify_code, pending_delete_confirm, pending_manual
import logging

logger = logging.getLogger(__name__)


verify_code_buffer = {}


text_buffer = {}


code_buffer = {}


def _get_fix_status_warning(aid: str, text: str) -> str:
    try:
        import state_manager as _sm
        state = _sm.load_state(aid)
    except Exception as e:
        logger.warning(f"_get_fix_status_warning: load_state failed ({e}), skipping check.")
        return ""

    findings = state.get("findings", {}) if state else {}
    if not findings:
        return ""

    mentioned_flagged = []
    for fid, finfo in findings.items():
        status = finfo.get("status", "")
        if status not in ("FIXED", "PARTIAL_FIX"):
            continue
        if re.search(r"(?<![A-Za-z0-9-])" + re.escape(fid) + r"(?![A-Za-z0-9-])", text):
            mentioned_flagged.append((fid, status))

    if not mentioned_flagged:
        return ""

    lines_detail = "\n".join(f"- {fid}: status = {status}" for fid, status in mentioned_flagged)
    return (
        "\u26a0\ufe0f FINDING STATUS VERIFICATION NOTE:\n"
        "The following findings mentioned in this report have ALREADY passed the /audit_fix stage:\n"
        f"{lines_detail}\n"
        "The attached PoC will likely show the exploit FAILING against the current "
        "code (evidence the code is now safe), NOT a successful exploit. For a "
        "pure bounty submission, platforms expect a PoC against a vulnerability "
        "that is NOT yet fixed - review again before actually submitting."
    )


async def new_audit(update, context):
    if len(context.args) < 3:
        await update.message.reply_text(
            "Format: /new <klien> <nama_pekerjaan> <nomor>\nContoh: /new BankX BridgeV2 001"
        )
        return
    klien = context.args[0]
    pekerjaan = context.args[1]
    nomor = context.args[2]
    aid = f"{klien}-{pekerjaan}-{nomor}"
    audit_path(aid)
    set_owner(aid, update.effective_chat.id)
    pending_code[update.effective_chat.id] = aid
    code_buffer.pop(update.effective_chat.id, None)
    await update.message.reply_text(
        f"Audit created: {aid}\n\nNow send the Solidity code (paste as text or upload a .sol file) - it will be saved to this audit automatically."
    )


async def done_code(update, context):
    chat_id = update.effective_chat.id
    if not context.args:
        await update.message.reply_text("Format: /done_code <audit_id>")
        return
    aid = context.args[0]
    if pending_code.get(chat_id) != aid:
        await update.message.reply_text(
            f"No code submission session is waiting for {aid} in this chat "
            f"(it may already be finalized, or the audit_id is wrong)."
        )
        return
    code = code_buffer.get(chat_id, "")
    if not code:
        await update.message.reply_text(f"No code has been sent for {aid} yet. Send the code before /done_code.")
        return
    pending_code.pop(chat_id, None)
    code_buffer.pop(chat_id, None)
    await update.message.reply_text(
        f"Code for audit {aid} finalized ({len(code):,} chars total).\n\n"
        f"Next: /audit_scope {aid} (or /generate, /save_base, etc.)"
    )


async def done_verify_code(update, context):
    chat_id = update.effective_chat.id
    if not context.args:
        await update.message.reply_text("Format: /done_verify_code <audit_id>")
        return
    aid = context.args[0]
    vinfo = pending_verify_code.get(chat_id)
    if not vinfo or vinfo["audit_id"] != aid:
        await update.message.reply_text(f"No VERIFY code session is waiting for {aid}.")
        return
    code = verify_code_buffer.get(chat_id, "")
    if not code:
        await update.message.reply_text(f"No PoC code has been sent for {aid} yet.")
        return
    _poc_warnings = _check_poc_markdown_contamination(code)
    if _poc_warnings:
        _warn_text = "\n".join(f"- {w}" for w in _poc_warnings)
        await update.message.reply_text(
            f"⚠️ CODE REJECTED - it does not look clean:\n\n{_warn_text}\n\n"
            f"Resend a pure Solidity version (no markdown, a single SPDX/pragma, "
            f"all contracts merged into one file), then type /done_verify_code {aid} again."
        )
        return
    fid = _sanitize_finding_id(vinfo.get("finding_id"))
    sol_name = f"verify_poc_{fid}.sol" if fid else "verify_poc.sol"
    sol_path = os.path.join(audit_path(aid), sol_name)
    with open(sol_path, "w", encoding="utf-8") as f:
        f.write(code)
    pending_verify_code.pop(chat_id, None)
    verify_code_buffer.pop(chat_id, None)
    pending_external[chat_id] = {"audit_id": aid, "stage": "verify", "label": "VERIFY", "finding_id": vinfo.get("finding_id")}
    await update.message.reply_text(
        f"PoC code for audit {aid} finalized to {sol_name} ({len(code):,} chars) - AS IS, without parsing.\n\n"
        f"EXTERNAL VERIFY mode (step 2/2 - RESULT) for {aid}.\n"
        f"Now paste the verification result/verdict from the external model."
    )


async def done_fp_check(update, context):
    chat_id = update.effective_chat.id
    if not context.args:
        await update.message.reply_text("Format: /done_fp_check <audit_id>")
        return
    aid = context.args[0]
    hasil = text_buffer.get(chat_id, "")
    if not hasil:
        await update.message.reply_text(f"No FP-CHECK text for {aid} yet.")
        return
    tagged = (
        f"_(FP-CHECK result from EXTERNAL verification - an independent model outside Hermes, "
        f"not Cloudflare/NVIDIA. Saved as is, without reprocessing by Hermes AI.)_\n\n"
        + hasil
    )
    _append_stage(aid, "fp_check", tagged)
    text_buffer.pop(chat_id, None)
    pending_external.pop(chat_id, None)
    await update.message.reply_text(
        f"FP-CHECK for {aid} finalized ({len(hasil):,} chars).\n\n"
        f"Stage 'fp_check' now contains this full result."
    )


async def done_verify(update, context):
    chat_id = update.effective_chat.id
    if not context.args:
        await update.message.reply_text("Format: /done_verify <audit_id>")
        return
    aid = context.args[0]
    hasil = text_buffer.get(chat_id, "")
    if not hasil:
        await update.message.reply_text(f"No VERIFY text for {aid} yet.")
        return
    tagged = (
        f"_(VERIFY result from EXTERNAL verification - an independent model outside Hermes, "
        f"not Cloudflare/NVIDIA. Saved as is, without reprocessing by Hermes AI.)_\n\n"
        + hasil
    )
    _append_stage(aid, "verify", tagged)
    sol_path, sol_fixed = None, False
    text_buffer.pop(chat_id, None)
    pending_external.pop(chat_id, None)
    reply_msg = (
        f"VERIFY for {aid} finalized ({len(hasil):,} chars).\n\n"
        f"Stage 'verify' now contains this full result."
    )
    if sol_path:
        reply_msg += f"\n\nSolidity code extracted to: {os.path.basename(sol_path)}"
        if sol_fixed:
            reply_msg += "\n⚠️ Code formatting was auto-fixed (indentation/crammed comments). Please check manually before /run_poc."
    elif "pragma solidity" in hasil or "contract " in hasil:
        reply_msg += (
            "\n\n⚠️ WARNING: This text seems to contain Solidity code, but it "
            "FAILED to be extracted into a .sol file (the ```solidity...``` block was probably broken "
            "when pasting - missing backticks). /run_poc will NOT use this PoC. "
            "Check manually (grep pragma in verify.md) or resend by uploading a .txt file."
        )
    await update.message.reply_text(reply_msg)


def _check_poc_gate(aid):
    review_text = load_stage(aid, "review")
    if not review_text:
        return True, ""

    severity_pattern = re.compile(r'\b(Critical|High)\b', re.IGNORECASE)
    has_critical_high = bool(severity_pattern.search(review_text))
    if not has_critical_high:
        return True, ""

    poc_result = load_stage(aid, "poc_result")
    if not poc_result or "PASS" not in poc_result:
        return False, (
            f"POC GATE: Audit {aid} has Critical/High findings in REVIEW, "
            f"but the PoC has not been run or has not PASSED.\n\n"
            f"Run /run_poc {aid} until its status is PASS "
            f"before submitting a bounty."
        )
    return True, ""


async def save_base(update, context):
    if not context.args:
        await update.message.reply_text("Format: /save_base <audit_id>")
        return
    aid = context.args[0]
    code = load_stage(aid, "code")
    if code is None:
        await update.message.reply_text(f"Audit {aid} has no code yet. Send the code after /new.")
        return
    save_stage(aid, "code_base", code)
    await update.message.reply_text(
        f"Base version saved for {aid} ({len(code):,} chars).\n\n"
        f"Now send the NEW VERSION of the code (it will overwrite the current 'code'), then run /diff_review {aid}"
    )


async def status(update, context):
    n_audits = len(os.listdir(AUDITS_DIR)) if os.path.exists(AUDITS_DIR) else 0
    n_pending = len(pending_sessions)
    await update.message.reply_text(
        f"HERMES v6 Status\n\nTime: {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
        f"Bot: Online\nProvider: OpenRouter Ox Alpha ({OPENROUTER_MODEL_PRIMARY})\n"
        f"Total saved audits: {n_audits}\n"
        f"Hybrid sessions awaiting an answer: {n_pending}"
    )


async def soul(update, context):
    s = read_soul()
    await update.message.reply_text(f"SOUL.md\n\n{s[:1000]}...\n\n{len(s):,} bytes")


async def callback(update, context):
    q = update.callback_query
    await q.answer()
    if q.data == "skills":
        await skills(update, context)
    elif q.data == "status":
        await status(update, context)
    elif q.data == "help":
        await help_cmd(update, context)
