import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

AUDITS_DIR = _paths.os.path.join(_paths.DATA_DIR, "audits")

def get_owner(aid):
    owner_file = os.path.join(AUDITS_DIR, aid, ".owner")
    if os.path.exists(owner_file):
        with open(owner_file, "r", encoding="utf-8") as f:
            content_owner = f.read().strip()
            return int(content_owner) if content_owner else None
    return None

def set_owner(aid, chat_id):
    owner_file = os.path.join(AUDITS_DIR, aid, ".owner")
    with open(owner_file, "w", encoding="utf-8") as f:
        f.write(str(chat_id))

def audit_path(audit_id):
    p = os.path.join(AUDITS_DIR, audit_id)
    os.makedirs(p, exist_ok=True)
    return p

def save_stage(audit_id, stage, content):
    _p = os.path.join(audit_path(audit_id), f"{stage}.md")
    try:
        if os.path.exists(_p):
            with open(_p, "r", encoding="utf-8") as _f:
                _old = _f.read()
            if _old != content:
                _h = os.path.join(audit_path(audit_id), ".history")
                os.makedirs(_h, exist_ok=True)
                shutil.copy2(_p, os.path.join(_h, f"{stage}.{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.md"))
    except Exception:
        logger.exception("N-1: stage backup failed (writing anyway)")
    with open(_p, "w", encoding="utf-8") as f:
        f.write(content)

def _append_stage(audit_id, stage, new_content):
    existing = load_stage(audit_id, stage)
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    marker = f"\n\n---\n**[Addition {timestamp}]**\n\n"
    if existing:
        combined = existing + marker + new_content
    else:
        combined = new_content
    save_stage(audit_id, stage, combined)

def _append_fix_stage_dedup(audit_id, bug_id, new_content):
    existing = load_stage(audit_id, "fix")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    bug_tag = bug_id if bug_id else "UNKNOWN"
    marker = f"\n\n---\n**[BUG_ID: {bug_tag}] [Addition {timestamp}]**\n\n"
    if not existing:
        save_stage(audit_id, "fix", new_content)
        return
    entry_pattern = re.compile(
        r'\n\n---\n\*\*\[BUG_ID:\s*([^\]]+)\]\s*\[(?:Addition|Tambahan)[^\]]*\]\*\*\n\n'
    )
    parts = entry_pattern.split(existing)
    kept = [parts[0]] if parts[0].strip() else []
    for i in range(1, len(parts), 2):
        entry_bug_id = parts[i].strip()
        entry_content = parts[i + 1] if i + 1 < len(parts) else ""
        if entry_bug_id != bug_tag:
            kept.append(f"\n\n---\n**[BUG_ID: {entry_bug_id}] [Addition]**\n\n{entry_content}")
    combined = "".join(kept) + marker + new_content
    save_stage(audit_id, "fix", combined)

def load_stage(audit_id, stage):
    fp = os.path.join(audit_path(audit_id), f"{stage}.md")
    if not os.path.exists(fp):
        return None
    with open(fp, "r", encoding="utf-8") as f:
        return f.read()
