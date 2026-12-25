import logging
import os
from datetime import datetime

from telegram.ext import ApplicationHandlerStop

from ai_client import call_hermes_api
from audit_storage import AUDITS_DIR, _append_stage
from bot_state import pending_code, pending_sessions, pending_batch_confirm, pending_poc_negatif, pending_poc_retry_approval, pending_chat, pending_freeform_answer, pending_external, pending_verify_code, pending_delete_confirm, pending_manual

logger = logging.getLogger(__name__)


MANUAL_MAX_FILE = 2 * 1024 * 1024


def _manual_other_active(chat_id):
    _d = (("pending_code", pending_code), ("pending_sessions", pending_sessions),
          ("pending_batch_confirm", pending_batch_confirm),
          ("pending_poc_negatif", pending_poc_negatif),
          ("pending_poc_retry_approval", pending_poc_retry_approval),
          ("pending_freeform_answer", pending_freeform_answer),
          ("pending_external", pending_external),
          ("pending_verify_code", pending_verify_code),
          ("pending_delete_confirm", pending_delete_confirm), ("pending_chat", pending_chat))
    return [n for n, d in _d if chat_id in d]


async def manual_tools(update, context):
    import re as _re_mt
    chat_id = update.effective_chat.id
    if not context.args:
        await update.message.reply_text("Format: /manual_tools audit_id")
        return
    aid = context.args[0]
    if (not _re_mt.fullmatch(r"[A-Za-z0-9_.-]+", aid)) or ".." in aid:
        await update.message.reply_text("Invalid audit_id (only letters, numbers, - _ .).")
        return
    if not os.path.isdir(os.path.join(AUDITS_DIR, aid)):
        await update.message.reply_text("Audit " + aid + " does not exist. Check /list. No folder was created.")
        return
    if chat_id in pending_manual:
        await update.message.reply_text(
            "manual_tools session for " + pending_manual[chat_id]["audit_id"] +
            " is still ACTIVE. End it first with /done_manual or /cancel_manual.")
        return
    busy = _manual_other_active(chat_id)
    if busy:
        await update.message.reply_text(
            "Rejected: this chat still has another active session (" + ", ".join(busy) +
            "). Finish or cancel it first.")
        return
    pending_manual[chat_id] = {"audit_id": aid, "chunks": []}
    await update.message.reply_text(
        "manual_tools session for " + aid + " is OPEN.\n\n"
        "Send the tool output as text (may be split into several messages) or as a text file (max 2 MB).\n"
        "Finish: /done_manual " + aid + "\n"
        "Cancel: /cancel_manual\n\n"
        "While the session is active, plain text messages go into this buffer.")


async def manual_capture(update, context):
    chat_id = update.effective_chat.id
    sess = pending_manual.get(chat_id)
    if not sess:
        return
    if _manual_other_active(chat_id):
        return
    msg = update.message
    if msg is None:
        return
    text = None
    label = ""
    err = None
    try:
        if msg.document:
            doc = msg.document
            if doc.file_size and doc.file_size > MANUAL_MAX_FILE:
                err = "File too large (max 2 MB). Shorten or split it first. Buffer unchanged."
            else:
                f = await doc.get_file()
                data = bytes(await f.download_as_bytearray())
                if len(data) > MANUAL_MAX_FILE:
                    err = "File too large (max 2 MB). Buffer unchanged."
                elif b"\x00" in data:
                    err = "Binary file rejected (not text). Buffer unchanged."
                else:
                    try:
                        text = data.decode("utf-8")
                    except UnicodeDecodeError:
                        err = "File is not UTF-8 text. Buffer unchanged."
                    label = "### [file: " + str(doc.file_name) + "]\n"
        else:
            text = msg.text
    except Exception:
        logger.exception("manual_capture failed to read message/file")
        err = "Failed to read message/file. Buffer unchanged."
    if err is None and (text is None or not text.strip()):
        err = "Empty content, not saved."
    if err is not None:
        await msg.reply_text(err + "\n(manual_tools session " + sess["audit_id"] + " is still ACTIVE.)")
        raise ApplicationHandlerStop
    sess["chunks"].append(label + text)
    total = sum(len(c) for c in sess["chunks"])
    await msg.reply_text(
        "Chunk " + str(len(sess["chunks"])) + " saved to buffer (total " + format(total, ",") +
        " characters). NOT yet written to file.\n"
        "manual_tools session " + sess["audit_id"] + " ACTIVE. Finish: /done_manual " + sess["audit_id"] +
        " | Cancel: /cancel_manual")
    raise ApplicationHandlerStop


async def done_manual(update, context):
    import hashlib as _hl_mt
    chat_id = update.effective_chat.id
    if not context.args:
        await update.message.reply_text("Format: /done_manual audit_id")
        return
    aid = context.args[0]
    sess = pending_manual.get(chat_id)
    if not sess or sess["audit_id"] != aid:
        await update.message.reply_text("No active manual_tools session for " + aid + " in this chat.")
        return
    if not sess["chunks"]:
        await update.message.reply_text("Buffer is empty. Send tool output first, or /cancel_manual.")
        return
    if not os.path.isdir(os.path.join(AUDITS_DIR, aid)):
        pending_manual.pop(chat_id, None)
        await update.message.reply_text("Audit folder " + aid + " no longer exists. Session cancelled, no file written.")
        return
    body = "\n\n".join(sess["chunks"])
    try:
        with open(os.path.join(AUDITS_DIR, aid, "code.md"), "rb") as _cf:
            sha = _hl_mt.sha256(_cf.read()).hexdigest()
    except Exception:
        sha = "code.md unreadable"
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    header = ("**[ORIGINAL TOOL OUTPUT from user (manual, " + ts + "), NOT AI findings. "
              "Check against the code, the code wins. sha256 of code.md when sent: " + sha + "]**\n\n")
    try:
        _append_stage(aid, "manual_tools", header + body)
    except Exception:
        logger.exception("done_manual: writing manual_tools failed")
        await update.message.reply_text("Failed to write manual_tools.md. Buffer is KEPT, try /done_manual again.")
        return
    pending_manual.pop(chat_id, None)
    msg_out = ("manual_tools.md for " + aid + " saved (" + format(len(body), ",") + " characters added).\n"
               "Used automatically by /audit_review and other commands with a MANUAL TOOLS field.")
    if len(body) > 8000:
        msg_out += ("\n\nWARNING: content exceeds 8000 characters, AI context may be truncated. "
                    "Tip: send a compact list: TOOL | file:line | title | STATUS.")
    await update.message.reply_text(msg_out)


def _chat_lain(chat_id):
    return [n for n in _manual_other_active(chat_id) if n != "pending_chat"] + (
        ["pending_manual"] if chat_id in pending_manual else [])


async def chat_capture(update, context):
    from telegram.ext import ApplicationHandlerStop
    import catatan as _c
    import chat_koreksi as _k
    chat_id = update.effective_chat.id
    sesi = pending_chat.get(chat_id)
    if not sesi or update.message is None or _chat_lain(chat_id):
        return
    teks = (update.message.text or "").strip()
    if not teks:
        await update.message.reply_text("Chat accepts text only. For files: /done_chat first.")
        raise ApplicationHandlerStop
    if sesi["usul"] and teks.lower() in ("yes", "y", "no", "n"):
        usul, sidik = sesi["usul"]
        sesi["usul"] = None
        if teks.lower() in ("no", "n"):
            await update.message.reply_text("Not recorded.")
        else:
            try:
                if _k._sidik(sesi["folder"], sesi["tahap"]) != sidik:
                    raise _c.CatatanError("Code or stage result changed. Proposal cancelled.")
                n = _k.simpan(sesi["folder"], sesi["tahap"], usul)
                await update.message.reply_text("Recorded K" + str(n) + " (" + sesi["tahap"] + "), NOT FIXED YET")
            except _c.CatatanError as e:
                await update.message.reply_text(str(e))
        raise ApplicationHandlerStop
    if sesi["usul"]:
        sesi["usul"] = None
        await update.message.reply_text("Previous note proposal cancelled.")
    sesi["buf"].append(update.message.text)
    if len(sesi["buf"]) == 1:
        await update.message.reply_text("Buffered. Type /kirim when complete.")
    raise ApplicationHandlerStop


async def kirim_chat(update, context):
    import io as _io_k
    import catatan as _c
    import chat_koreksi as _k
    chat_id = update.effective_chat.id
    sesi = pending_chat.get(chat_id)
    if not sesi:
        await update.message.reply_text("No active chat. Start: /chat audit_id stage")
        return
    if sesi["sibuk"]:
        await update.message.reply_text("AI is still answering.")
        return
    if not sesi["buf"]:
        await update.message.reply_text("No messages yet.")
        return
    jumlah = len(sesi["buf"])
    pesan = "\n".join(sesi["buf"])
    sesi["sibuk"] = True
    try:
        await update.message.reply_text("Checking...")

        async def _panggil(sistem, prompt):
            return await call_hermes_api(sistem, prompt, audit_id=sesi["aid"], temperature=0.1)

        sidik = _k._sidik(sesi["folder"], sesi["tahap"])
        hasil, usul, panjang = await _k.proses(sesi["folder"], sesi["tahap"], chat_id, pesan, _panggil)
        del sesi["buf"][:jumlah]
        hasil = hasil + "\n\n[sent: all, " + str(panjang) + " characters]"
        if len(hasil) > 3500:
            await update.message.reply_document(
                document=_io_k.BytesIO(hasil.encode("utf-8")), filename="jawaban_chat.md")
        else:
            await update.message.reply_text(hasil)
        if usul:
            sesi["usul"] = (usul, sidik)
            lemah = usul["severity"] in ("High", "Critical") and not usul["tes"]
            await update.message.reply_text((
                "Record this? (yes/no)\n" + usul["ringkasan"] + "\nSeverity: " + usul["severity"]
                + (" [WEAK: no TEST yet]" if lemah else "")
                + "\nTEST: " + (usul["tes"] or "none yet") + "\nEvidence:\n" + usul["bukti"])[:3900])
    except _c.CatatanError as e:
        await update.message.reply_text(str(e) + "\nYour message is still saved.")
    except Exception:
        logger.exception("kirim_chat: failed")
        await update.message.reply_text("Failed. Check the server log.")
    finally:
        sesi["sibuk"] = False


async def done_chat(update, context):
    if pending_chat.pop(update.effective_chat.id, None):
        await update.message.reply_text("Chat closed. Notes and history saved.")
    else:
        await update.message.reply_text("No active chat.")


async def show_manual(update, context):
    import re as _re_sm
    import io as _io_sm
    if not context.args:
        await update.message.reply_text("Format: /show_manual audit_id")
        return
    aid = context.args[0]
    if (not _re_sm.fullmatch(r"[A-Za-z0-9_.-]+", aid)) or ".." in aid:
        await update.message.reply_text("Invalid audit_id (only letters, numbers, - _ .).")
        return
    if not os.path.isdir(os.path.join(AUDITS_DIR, aid)):
        await update.message.reply_text("Audit " + aid + " does not exist. Check /list. No folder was created.")
        return
    p = os.path.join(AUDITS_DIR, aid, "manual_tools.md")
    if not os.path.isfile(p):
        await update.message.reply_text("No manual_tools content yet for " + aid + ". Use /manual_tools " + aid + ".")
        return
    try:
        with open(p, "rb") as _f:
            data = _f.read()
    except Exception:
        logger.exception("show_manual: failed to read file")
        await update.message.reply_text("Failed to read manual_tools.md. File unchanged.")
        return
    if not data.decode("utf-8", errors="replace").strip():
        await update.message.reply_text("No manual_tools content yet for " + aid + " (empty file).")
        return
    if len(data) > 49 * 1024 * 1024:
        await update.message.reply_text("File too large to send via Telegram (" + format(len(data), ",") + " bytes). Get it from the server.")
        return
    bio = _io_sm.BytesIO(data)
    try:
        await update.message.reply_document(
            document=bio,
            filename="manual_tools_" + aid + ".md",
            caption=("manual_tools " + aid + ": " + format(len(data), ",") +
                     " bytes. ORIGINAL output of the user tool, not AI findings. Read-only, unchanged."))
    except Exception:
        logger.exception("show_manual: failed to send document")
        await update.message.reply_text("Failed to send file. Content on the server is unchanged.")


async def cancel_manual(update, context):
    chat_id = update.effective_chat.id
    sess = pending_manual.pop(chat_id, None)
    if not sess:
        await update.message.reply_text("No active manual_tools session.")
        return
    await update.message.reply_text("manual_tools session " + sess["audit_id"] + " cancelled. No file written.")
