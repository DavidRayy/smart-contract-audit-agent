import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
from datetime import datetime
from perf_report import generate_perf_report
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, MessageHandler, filters, ApplicationHandlerStop
from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner
from stats import VALIDITY_LOG_PATH, _tu_entry_ts_after, token_usage_cmd, _append_validity_log, validity_stats
from bot_state import pending_code, pending_sessions, pending_batch_confirm, pending_poc_negatif, pending_poc_retry_approval, pending_chat, pending_freeform_answer, pending_external, pending_verify_code, pending_delete_confirm, pending_manual
from auth import ADMIN_CHAT_IDS, is_authorized
import logging

logger = logging.getLogger(__name__)


async def list_audits(update, context):
    if not os.path.exists(AUDITS_DIR):
        await update.message.reply_text("No audits yet.")
        return
    all_ids = os.listdir(AUDITS_DIR)
    ids = [aid for aid in all_ids
           if os.path.exists(os.path.join(AUDITS_DIR, aid, "scope.md"))]
    ids = sorted(ids, reverse=True)[:15]
    if not ids:
        await update.message.reply_text("No audits yet.")
        return
    chat_id = update.effective_chat.id
    lines = []
    for aid in ids:
        owner = get_owner(aid)
        if chat_id in ADMIN_CHAT_IDS:
            if owner is None:
                tag = "(shared/legacy)"
            else:
                tag = f"(admin-view, owner={owner})"
        elif owner is None:
            tag = "(shared/legacy)"
        elif owner == chat_id:
            tag = "(yours)"
        else:
            tag = "(not yours)"
        lines.append(f"{aid} {tag}")
    await update.message.reply_text("Audit terbaru:\n\n" + "\n".join(lines))


async def delete_audit(update, context):
    if update.message is None:
        return
    if not context.args:
        await update.message.reply_text("Format: /delete_audit <audit_id>")
        return
    aid = context.args[0]
    chat_id = update.effective_chat.id
    audit_dir = os.path.join(AUDITS_DIR, aid)
    if aid in (".", "..") or os.path.basename(aid) != aid or os.path.islink(audit_dir):
        await update.message.reply_text("Invalid audit_id.")
        return
    if not os.path.isdir(audit_dir):
        await update.message.reply_text(f"Audit {aid} not found.")
        return
    if not is_authorized(aid, chat_id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    if pending_delete_confirm.get(chat_id) == aid:
        pending_delete_confirm.pop(chat_id, None)
        shutil.rmtree(audit_dir)
        await update.message.reply_text(f"Audit {aid} has been permanently deleted.")
        return
    pending_delete_confirm[chat_id] = aid
    await update.message.reply_text(
        f"WARNING: this will PERMANENTLY delete audit {aid} and all its contents.\n\n"
        f"Retype exactly: /delete_audit {aid}\nto confirm."
    )


async def log_validity(update, context):
    if len(context.args) < 3:
        await update.message.reply_text(
            "Format: /log_validity <audit_id> <count_submitted_to_fp_check> <count_true_positive_in_verify>\n\n"
            "Example: /log_validity BankX-BridgeV2-001 5 4\n"
            "(meaning 5 findings passed FP-CHECK, 4 of them confirmed TRUE POSITIVE in VERIFY)"
        )
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    try:
        diajukan = int(context.args[1])
        true_positive = int(context.args[2])
    except ValueError:
        await update.message.reply_text("diajukan and true_positive must be numbers.")
        return
    if diajukan <= 0 or true_positive < 0 or true_positive > diajukan:
        await update.message.reply_text("Invalid values - make sure true_positive <= submitted, and submitted > 0.")
        return

    fp_check_path = os.path.join(audit_path(aid), "fp_check.md")
    if os.path.exists(fp_check_path):
        fp_check_ts = datetime.fromtimestamp(os.path.getmtime(fp_check_path))
        time_to_verify_seconds = round((datetime.now() - fp_check_ts).total_seconds(), 1)
    else:
        time_to_verify_seconds = None

    entry = {
        "audit_id": aid,
        "diajukan": diajukan,
        "true_positive": true_positive,
        "validity_rate": round(true_positive / diajukan * 100, 1),
        "timestamp": datetime.now().isoformat(),
        "chat_id": update.effective_chat.id,
        "time_to_verify_seconds": time_to_verify_seconds,
    }
    ok = _append_validity_log(entry)
    if not ok:
        await update.message.reply_text("Failed to save log. Try again.")
        return

    await update.message.reply_text(
        f"Recorded for {aid}: {true_positive}/{diajukan} true positive "
        f"({entry['validity_rate']}% validity rate).\n\n"
        f"See /validity_stats for the total across all audits."
    )


async def log_validity_auto(update, context):
    import re as _re
    if not context.args:
        await update.message.reply_text("Format: /log_validity_auto <audit_id>")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    base = audit_path(aid)
    review_path = os.path.join(base, "review.md")
    fp_path = os.path.join(base, "fp_check.md")
    verify_path = os.path.join(base, "verify.md")
    if not os.path.exists(review_path):
        await update.message.reply_text(f"No review.md yet for {aid}. Run REVIEW-AUDIT first.")
        return
    if not os.path.exists(fp_path):
        await update.message.reply_text(f"No fp_check.md yet for {aid}. Run FP-CHECK first.")
        return
    with open(review_path, "r", encoding="utf-8") as f:
        review_text = f.read()
    with open(fp_path, "r", encoding="utf-8") as f:
        fp_text = f.read()
    verify_text = ""
    if os.path.exists(verify_path):
        with open(verify_path, "r", encoding="utf-8") as f:
            verify_text = f.read()

    summary_match = _re.search(
        r"##\s*6\.\s*FINDINGS SUMMARY TABLE(.*?)(?=\n\*\*Total\*\*|\Z)",
        review_text, _re.DOTALL
    )
    if not summary_match:
        await update.message.reply_text(
            f"Section '## 6. FINDINGS SUMMARY TABLE' not found in review.md {aid}.\n"
            f"Automatic parsing failed - the review.md format may differ. Use /log_validity manually."
        )
        return
    summary_block = summary_match.group(1)
    row_pattern = _re.compile(r"\|\s*([A-Z]{2,10}-\d+)\s*\|\s*\*{0,2}([A-Za-z\-]+)\*{0,2}\s*\|")
    id_severity = {}
    for m in row_pattern.finditer(summary_block):
        id_severity[m.group(1)] = m.group(2).strip()

    if not id_severity:
        await update.message.reply_text(f"No finding ID detected in FINDINGS SUMMARY TABLE {aid}.")
        return

    EXCLUDE_SEVERITIES = {"Low", "Informational"}
    diajukan_ids = [fid for fid, sev in id_severity.items() if sev not in EXCLUDE_SEVERITIES]

    fp_verdicts = {}
    for sec in _re.split(r"\n(?=##\s+[A-Z]{2,10}-\d+)", fp_text):
        m_id = _re.match(r"##\s+([A-Z]{2,10}-\d+)", sec)
        if not m_id:
            continue
        m_verdict = _re.search(r"Verdict:\s*(TRUE POSITIVE|FALSE POSITIVE)", sec)
        if m_verdict:
            fp_verdicts[m_id.group(1)] = m_verdict.group(1)

    verify_verdicts = {}
    for sec in _re.split(r"\n(?=##\s+VERIFY:\s*[A-Z]{2,10}-\d+)", verify_text):
        m_id = _re.match(r"##\s+VERIFY:\s*([A-Z]{2,10}-\d+)", sec)
        if not m_id:
            continue
        m_verdict = _re.search(r"(?:Verdict independen|Independent verdict):\s*(TRUE POSITIVE|FALSE POSITIVE)", sec)
        if m_verdict:
            verify_verdicts[m_id.group(1)] = m_verdict.group(1)

    lines = [f"Automatic detection for {aid} (Medium and above only):", ""]
    true_positive = 0
    unresolved = []
    for fid in diajukan_ids:
        sev = id_severity[fid]
        if fid in verify_verdicts:
            final, source = verify_verdicts[fid], "VERIFY"
        elif fid in fp_verdicts:
            final, source = fp_verdicts[fid], "FP-CHECK"
        else:
            final, source = "NOT FOUND", "-"
            unresolved.append(fid)
        if final == "TRUE POSITIVE":
            true_positive += 1
        lines.append(f"- {fid} ({sev}): {final} [{source}]")

    diajukan = len(diajukan_ids)
    lines.append("")
    if unresolved:
        lines.append(f"⚠️ {len(unresolved)} Medium+ IDs have no verdict found: {', '.join(unresolved)}")
        lines.append("This is an anomaly - check manually before continuing.")
        lines.append("")
    lines.append(f"diajukan = {diajukan}")
    lines.append(f"true_positive = {true_positive}")
    if diajukan > 0:
        rate = round(true_positive / diajukan * 100, 1)
        lines.append(f"validity_rate = {rate}%")
        lines.append("")
        lines.append(f"If these numbers are correct, run:\n/log_validity {aid} {diajukan} {true_positive}")
    else:
        lines.append("")
        lines.append("No Medium+ findings detected - nothing to record.")

    await update.message.reply_text("\n".join(lines))


async def list_findings(update, context):
    if not context.args:
        await update.message.reply_text("Format: /list_findings <audit_id>\nSee /list for existing audit_ids.")
        return
    aid = context.args[0]
    if not is_authorized(aid, update.effective_chat.id):
        await update.message.reply_text(f"Audit {aid} is not yours. Access denied.")
        return
    fp_text = load_stage(aid, "fp_check")
    if not fp_text:
        await update.message.reply_text(
            f"No FP-CHECK result yet for {aid}. Run /fp_check_external or /fp_check first.\n\n"
            f"(Accurate severity is only available after FP-CHECK; severity from REVIEW-AUDIT alone "
            f"can still change/be downgraded.)"
        )
        return
    section_match = re.search(r'##\s*RINGKASAN VERDICT(.*?)(?:\n##|\n---\s*\n##|\Z)', fp_text, re.DOTALL)
    search_text = section_match.group(1) if section_match else fp_text
    row_pattern = re.compile(
        r'\|\s*([A-Z][A-Z0-9]{0,5}(?:-[A-Z0-9]{1,6})+)[^\|]*\|\s*([^\|]+?)\s*\|\s*([^\|]+?)\s*\|\s*([^\|]+?)\s*\|'
    )
    seen = set()
    rows = []
    for m in row_pattern.finditer(search_text):
        fid = m.group(1)
        if fid in seen:
            continue
        seen.add(fid)
        severity_awal = m.group(2).strip(" *")
        verdict = m.group(3).strip(" *")
        severity_final = m.group(4).strip(" *")
        rows.append((fid, severity_awal, verdict, severity_final))
    if not rows:
        await update.message.reply_text(
            f"Could not automatically parse the FP-CHECK table for {aid} (unrecognized format).\n\n"
            f"Check the fp_check.md file manually."
        )
        return
    verify_text = load_stage(aid, "verify") or ""
    def _is_verified(fid):
        return bool(re.search(re.escape(fid) + r'\b', verify_text))
    rows_verified = [r for r in rows if _is_verified(r[0])]
    rows_unverified = [r for r in rows if not _is_verified(r[0])]
    rows_sorted = rows_verified + rows_unverified
    md_lines = [
        f"# Findings for {aid} (final severity after FP-CHECK, VERIFY takes priority)\n",
        "| ID | VERIFY | Severity Awal | Verdict FP-Check | Severity Final |",
        "|---|---|---|---|---|",
    ]
    for fid, severity_awal, verdict, severity_final in rows_sorted:
        verify_mark = "✅ Done" if _is_verified(fid) else "—"
        md_lines.append(f"| {fid} | {verify_mark} | {severity_awal} | {verdict} | {severity_final} |")
    md_lines.append("\n(Source: fp_check.md + fp_check.verify; the VERIFY column is based on detecting the ID in the verify stage -- NOT precise verdict parsing. For full VERIFY details, check verify.md.)")
    md_lines.append("(For code line/function locations, check /audit_review.)")
    findings_path = f"/tmp/{aid}_list_findings_{int(time.time())}.md"
    with open(findings_path, "w", encoding="utf-8") as _ff:
        _ff.write("\n".join(md_lines))
    with open(findings_path, "rb") as _doc:
        await update.message.reply_document(
            document=_doc,
            filename=f"{aid}_list_findings.md",
            caption=f"Findings list for {aid} ({len(rows)} findings, final severity after FP-CHECK)."
        )


async def perf_report_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if chat_id not in ADMIN_CHAT_IDS:
        await update.message.reply_text("This command is admin only. Access denied.")
        return
    days = None
    if context.args:
        arg = context.args[0].strip().lower()
        m = re.fullmatch(r"(\d+)d?", arg)
        if not m:
            await update.message.reply_text(
                "Unrecognized argument format. Example: /perf_report 3d or /perf_report 7d. "
                "No argument = all-time."
            )
            return
        days = int(m.group(1))
        if days <= 0:
            await update.message.reply_text("Number of days must be greater than 0.")
            return
    msg = await update.message.reply_text("Building performance report, please wait...")
    try:
        report_path = generate_perf_report(days=days)
    except Exception as e:
        logger.exception("Failed to generate perf report")
        await msg.edit_text(f"Failed to build report: {type(e).__name__}: {e}")
        return
    await msg.edit_text("Report built. Sending file...")
    with open(report_path, "rb") as f:
        await update.message.reply_document(document=f, filename=os.path.basename(report_path))
