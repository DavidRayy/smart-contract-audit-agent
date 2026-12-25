import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, MessageHandler, filters, ApplicationHandlerStop
import logging

logger = logging.getLogger(__name__)

def _tu_entry_ts_after(entry, cutoff_timestamp):
    ts_raw = entry.get("ts")
    if not ts_raw:
        return True
    try:
        return datetime.fromisoformat(ts_raw).timestamp() >= cutoff_timestamp
    except Exception:
        return True

async def token_usage_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    days = None
    if context.args:
        arg = context.args[0].strip().lower()
        m = re.fullmatch(r"(\d+)d?", arg)
        if not m:
            await update.message.reply_text("Unrecognized argument format. Example: /token_usage 7d")
            return
        days = int(m.group(1))
        if days <= 0:
            await update.message.reply_text("The number of days must be greater than 0.")
            return
    log_path = _paths.os.path.join(_paths.DATA_DIR, "token_usage.jsonl")
    if not os.path.exists(log_path):
        await update.message.reply_text("📊 No token usage data yet.")
        return
    entries = []
    with open(log_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
    if days is not None:
        cutoff = datetime.now().timestamp() - (days * 86400)
        entries = [e for e in entries if _tu_entry_ts_after(e, cutoff)]
    if not entries:
        await update.message.reply_text("📊 No token usage data for this period yet.")
        return
    period_label = f"{days} hari terakhir" if days is not None else "All-Time"
    total_prompt = sum(e.get("prompt_tokens", 0) for e in entries)
    total_completion = sum(e.get("completion_tokens", 0) for e in entries)
    total = sum(e.get("total_tokens", 0) for e in entries) or (total_prompt + total_completion)
    cf = [e for e in entries if e.get("provider") == "cloudflare"]
    nv = [e for e in entries if e.get("provider") == "nvidia"]
    cf_tok = sum(e.get("total_tokens", 0) or (e.get("prompt_tokens", 0) + e.get("completion_tokens", 0)) for e in cf)
    nv_tok = sum(e.get("total_tokens", 0) or (e.get("prompt_tokens", 0) + e.get("completion_tokens", 0)) for e in nv)
    msg = (
        "📊 <b>Token Usage Report</b> (" + period_label + ")\n\n"
        "<b>Total:</b> " + str(len(entries)) + " requests | " + "{:,}".format(total) + " tokens\n"
        "  ├─ Input: " + "{:,}".format(total_prompt) + " tokens\n"
        "  └─ Output: " + "{:,}".format(total_completion) + " tokens\n\n"
        "<b>By Provider:</b>\n"
        "  ☁️ Cloudflare: " + str(len(cf)) + " req | " + "{:,}".format(cf_tok) + " tok\n"
        "  🟢 NVIDIA: " + str(len(nv)) + " req | " + "{:,}".format(nv_tok) + " tok\n\n"
        "<i>Log: " + log_path + "</i>"
    )
    await update.message.reply_text(msg, parse_mode="HTML")

VALIDITY_LOG_PATH = _paths.os.path.join(_paths.DATA_DIR, "validity_log.jsonl")

def _append_validity_log(entry):
    try:
        with open(VALIDITY_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return True
    except Exception:
        logger.exception("Failed to write validity_log.jsonl")
        return False

async def validity_stats(update, context):
    if not os.path.exists(VALIDITY_LOG_PATH):
        await update.message.reply_text("No validity-rate data recorded yet. Use /log_validity after VERIFY is done.")
        return
    entries = []
    try:
        with open(VALIDITY_LOG_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
    except Exception:
        logger.exception("Failed to read validity_log.jsonl")
        await update.message.reply_text("Failed to read the validity-rate log.")
        return

    if not entries:
        await update.message.reply_text("No validity-rate data recorded yet.")
        return

    total_diajukan = sum(e["diajukan"] for e in entries)
    total_tp = sum(e["true_positive"] for e in entries)
    overall_rate = round(total_tp / total_diajukan * 100, 1) if total_diajukan > 0 else 0

    recent = entries[-10:][::-1]
    recent_lines = "\n".join(
        f"  • {e['audit_id']}: {e['true_positive']}/{e['diajukan']} ({e['validity_rate']}%)"
        for e in recent
    )

    msg = (
        "📊 <b>Validity Rate Report</b>\n\n"
        f"<b>Overall:</b> {total_tp}/{total_diajukan} true positive ({overall_rate}%)\n"
        f"<b>Total audit tercatat:</b> {len(entries)}\n\n"
        f"<b>10 entri terakhir:</b>\n{recent_lines}\n\n"
        f"<i>Target skill: validity rate &gt;50% dianggap sehat.</i>"
    )
    await update.message.reply_text(msg, parse_mode="HTML")
