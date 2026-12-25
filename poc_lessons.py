import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

POC_LESSONS_PATH = _paths.os.path.join(_paths.DATA_DIR, "poc_lessons.json")

POC_LESSONS_MAX = 30

POC_LESSONS_INJECT_N = 5

def _load_poc_lessons():
    if not os.path.exists(POC_LESSONS_PATH):
        return []
    try:
        with open(POC_LESSONS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        return []
    except Exception:
        logger.exception("Failed to read poc_lessons.json, treating it as empty.")
        return []

def _record_poc_lesson(audit_id, source, error_detail, context="poc", hint=""):
    try:
        snippet = (error_detail or "").strip()[:300]
        if not snippet:
            return
        sig = snippet[:60]
        lessons = _load_poc_lessons()
        for entry in lessons:
            if isinstance(entry, dict) and entry.get("error_snippet", "")[:60] == sig:
                return
        lessons.append({
            "timestamp": datetime.now().isoformat(),
            "audit_id": audit_id,
            "source": source,
            "error_snippet": snippet,
            "context": context,
            "hint": hint,
        })
        if len(lessons) > POC_LESSONS_MAX:
            lessons = lessons[-POC_LESSONS_MAX:]
        with open(POC_LESSONS_PATH, "w", encoding="utf-8") as f:
            json.dump(lessons, f, indent=2, ensure_ascii=False)
    except Exception:
        logger.exception("Failed to record the PoC lesson (non-fatal, continuing).")

def _build_poc_lessons_prompt_snippet():
    lessons = _load_poc_lessons()
    if not lessons:
        return ""
    recent = lessons[-POC_LESSONS_INJECT_N:]
    def _fmt_lesson(l):
        base = f"- {l.get('error_snippet', '')}"
        h = l.get("hint", "")
        if h:
            base += f" | DIAGNOSIS: {h}"
        return base
    lines = "\n".join(_fmt_lesson(l) for l in recent if isinstance(l, dict))
    return (
        "\n\nCOMPILE ERRORS SEEN IN EARLIER PoC DRAFTS "
        "(from various audits, DO NOT repeat them, avoid the patterns that caused them):\n" + lines + "\n"
    )
