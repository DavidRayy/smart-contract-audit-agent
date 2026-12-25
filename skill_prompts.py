import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
from datetime import datetime
from ai_client import CF_ACCOUNT_ID, OPENROUTER_MODEL_PRIMARY, call_hermes_api
from ai_judge import _ai_corroborate_finding, _suggest_fokus
from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner
from audit_helpers import _k1a2_extra_files, _rule_total_supply, _multisig_context_hint, _format_invariant_checklist, _extract_contract_name
from report_utils import _split_bounty_report_and_note, _clean_client_report, _extract_relevant, _suggest_success, _detect_poc_semantic_drift, _detect_unexpected_revert_fails, classify_poc_tests
from solidity_utils import _sanitize_finding_id, _sanitize_solidity_output, _dedupe_spdx_pragma_duplicates, _find_unguarded_mock_functions, _check_missing_target_contract, check_duplicate_functions, _detect_special_components, _diagnose_compile_error, _extract_contract_name_from_code, _extract_solidity_from_draft_md, _sanitize_code_prefix, _check_poc_markdown_contamination
from bot_state import pending_code, pending_sessions, pending_batch_confirm, pending_poc_negatif, pending_poc_retry_approval, pending_chat, pending_freeform_answer, pending_external, pending_verify_code, pending_delete_confirm, pending_manual
import logging

logger = logging.getLogger(__name__)


HERMES_DIR = _paths.HERMES_DIR


def read_skill(n):
    try:
        with open(os.path.join(HERMES_DIR, "skills", f"{n}.md"), "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"Error: {str(e)}"


SKILL_MARKER = "\u2550" * 71


def get_skill_for_mode(skill_filename, mode):
    full = read_skill(skill_filename)
    if full.startswith("Error:") or SKILL_MARKER not in full:
        return full
    blocks = full.split(SKILL_MARKER)
    preamble = blocks[0]

    def _is_header(b):
        s = b.strip()
        return bool(s) and "\n" not in s and len(s) <= 120

    pat = re.compile(r"^MODE\s+" + re.escape(mode) + r"(?![\w-])")
    idx = next((i for i in range(1, len(blocks)) if pat.match(blocks[i].strip())), None)
    if idx is None:
        logger.warning(f"get_skill_for_mode: section 'MODE {mode}' not found in {skill_filename}.md - falling back to the full skill.")
        return full

    def _span(i):
        out = [i]
        j = i + 1
        while j < len(blocks) and not _is_header(blocks[j]):
            out.append(j)
            j += 1
        return out

    sel = set(_span(idx))
    if sel == {idx} and _is_header(blocks[idx]):
        logger.warning(f"get_skill_for_mode: section 'MODE {mode}' in {skill_filename}.md is empty (title only) - falling back to the full skill.")
        return full
    for k in range(1, len(blocks)):
        if _is_header(blocks[k]) and re.match(r"^(?:(?:ATURAN\s+)?UMUM|GENERAL)\b", blocks[k].strip()):
            sel.update(_span(k))
    return preamble + "".join(SKILL_MARKER + blocks[k] for k in sorted(sel))


def read_soul():
    try:
        with open(os.path.join(HERMES_DIR, "SOUL.md"), "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"Error: {str(e)}"


PREFILL_RULES = {"TOTAL_SUPPLY": _rule_total_supply}


def _prefill_hint(audit_id):
    lines = []
    for item, rule in PREFILL_RULES.items():
        try:
            r = rule(audit_id)
        except Exception:
            r = None
        if r:
            lines.append(f"{item}={r[0]} (source: {r[1]})")
    if not lines:
        return ""
    return "Suggestion from the code (not automatic, copy or edit):\n" + "\n".join(lines) + "\n\n"


def _contradiction_warnings(audit_id, parsed):
    out = []
    for item, rule in PREFILL_RULES.items():
        if item not in parsed:
            continue
        try:
            r = rule(audit_id)
        except Exception:
            r = None
        if not r:
            continue
        digits = re.sub(r"[^0-9]", "", parsed[item])
        if not digits:
            continue
        if digits != r[0]:
            out.append(f"\u26a0\ufe0f {item}={parsed[item]} differs from the code ({r[1]} = {r[0]}). "
                       f"Your answer is still saved. Please re-check. May be a false positive if only the format differs (e.g. 200K).")
    return out


_P2_LOGGED = set()


def _session_contradiction_notes(session):
    notes = []
    for item, rule in PREFILL_RULES.items():
        try:
            if session._last_source(item) == "manual":
                val = session.values.get(item)
                if isinstance(val, str):
                    digits = re.sub(r"[^0-9]", "", val)
                    if digits:
                        r = rule(session.audit_id)
                        if r and digits == r[0]:
                            continue
                        if r:
                            notes.append(
                                f"SYSTEM NOTE: {item} entered by the user ({val}) differs from the code "
                                f"({r[1]} = {r[0]}). For facts about the code, the code wins. "
                                f"It may only be a format difference (e.g. 200K = 200000); compare before using the user's number."
                            )
                            _k = (session.audit_id, item, val)
                            if _k not in _P2_LOGGED:
                                _P2_LOGGED.add(_k)
                                logger.warning(f"P2: {item} manual={val} differs from the code {r[0]} (audit {session.audit_id})")
        except Exception:
            continue
    return notes


async def _find_field_context(session, field_name):
    if field_name == "KOMPONEN_KHUSUS":
        code_for_detect = session.values.get("KODE", "") or ""
        return _detect_special_components(code_for_detect)
    if field_name == "FOKUS":
        scope_text = load_stage(session.audit_id, "scope") or ""
        inv_text = load_stage(session.audit_id, "invariant_list") or ""
        kode_text = session.values.get("KODE", "") or ""
        if scope_text or inv_text:
            saran = await _suggest_fokus(scope_text, inv_text, audit_id=session.audit_id, kode_text=kode_text)
            hint = "🔎 Suggestion (simple heuristic from Scope & Invariant, manual confirmation still required):" + chr(10)
            hint += f"-> {saran}"
            return hint
        return ""
    if field_name == "SUCCESS_CRITERIA":
        inv_text = load_stage(session.audit_id, "invariant_list") or ""
        fuzz_text = load_stage(session.audit_id, "fuzz_result") or ""
        if inv_text or fuzz_text:
            saran = _suggest_success(inv_text, fuzz_text)
            hint = "🔎 Suggestion (simple heuristic from Invariant & Fuzz, manual confirmation still required):" + chr(10)
            hint += f"-> {saran}"
            return hint
        return ""
    if field_name == "GOV_MARKET_DATA_INPUT":
        return _prefill_hint(session.audit_id)
    if field_name == "JAWABAN_5_PERTANYAAN_OPSEC":
        return _multisig_context_hint(session)
    if session.mode != "FIX" or field_name != "PREFERENSI_FIX":
        return ""
    bug_id = session.values.get("BUG_ID", "").strip()
    if not bug_id:
        return ""
    fp_text = load_stage(session.audit_id, "fp_check") or ""
    row_pattern = re.compile(
        r'\|\s*' + re.escape(bug_id) + r'[^\|]*\|\s*([^\|]+?)\s*\|\s*([^\|]+?)\s*\|\s*([^\|]+?)\s*\|'
    )
    m = row_pattern.search(fp_text)
    lines = []
    if m:
        severity_awal, verdict, severity_final = m.group(1).strip(" *"), m.group(2).strip(" *"), m.group(3).strip(" *")
        lines.append(f"FP-CHECK summary for {bug_id}: Severity {severity_awal} -> {severity_final}. Verdict: {verdict}")
    verify_text = load_stage(session.audit_id, "verify") or ""
    is_verified = bool(re.search(re.escape(bug_id) + r'\b', verify_text))
    lines.append(f"Status VERIFY: {'Verified (see verify.md)' if is_verified else 'Not verified yet'}")
    severity_final_lc = (m.group(3).strip(" *") if m else "").lower()
    is_high_sev = any(k in severity_final_lc for k in ("critical", "high"))
    if not is_verified:
        lines.append("Suggestion: consider /verify_external before fixing, "
                      "so you do not fix a bug that is not proven real.")
    elif is_high_sev:
        lines.append("Suggestion: high severity does NOT automatically mean a redesign is needed. "
                      "Check first: 'if only this spot is patched, is there still another way "
                      "to perform the SAME exploit via a different path?' If yes -> the root cause "
                      "is likely structural and a redesign fits better. If not -> a minimal change "
                      "is probably enough despite the high severity.")
    else:
        lines.append("Suggestion: a 'minimal change' is probably enough (severity is not high), "
                      "but still check whether the root cause is narrow or deeper than it looks.")

    root_cause_text = session.values.get("ROOT_CAUSE", "") or ""
    current_code = session.values.get("CURRENT_CODE", "") or ""
    if root_cause_text and current_code:
        candidates = set(re.findall(r'\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(', root_cause_text))
        skip_words = {"if", "require", "for", "while", "return", "function", "emit"}
        wide_pattern_names = []
        for name in candidates:
            if name.lower() in skip_words or len(name) < 3:
                continue
            occurrences = len(re.findall(r'\b' + re.escape(name) + r'\b', current_code))
            if occurrences > 3:
                wide_pattern_names.append((name, occurrences))
        if wide_pattern_names:
            names_str = ", ".join(f"{n} ({c}x)" for n, c in wide_pattern_names[:3])
            lines.append(f"⚠️ Simple pattern detection (not a deep analysis, may be a false positive): "
                          f"name/pattern {names_str} appears many times in the code -- "
                          f"the root cause may not be in just one spot, check before choosing minimal-change.")

    if root_cause_text:
        try:
            ai_system = read_soul() + (
                "\n\nYour task now: give a SHORT (at most 4 sentences) "
                "and CONCRETE analysis (not a generic template) to help the auditor decide "
                "whether the fix for this bug only needs a 'minimal change' or a 'redesign'. "
                "Focus on: (1) whether this root cause is one narrow spot or potentially "
                "structural/repeated elsewhere, (2) your concrete recommendation "
                "(minimal-change or redesign) with a short reason. "
                "IMPORTANT: Before concluding, check whether the ROOT_CAUSE "
                "below already contains a CONCRETE fix/recommendation from the audit team "
                "(usually marked by a heading such as 'Fix ...' or 'For R-XX'). "
                "If it DOES, your task is to EVALUATE that solution (whether "
                "it closes the root cause or still leaves a gap) -- NOT to invent "
                "a new solution from scratch. If there is NO explicit solution in ROOT_CAUSE, "
                "only then may you propose your own approach. "
                "No small talk, go straight to the analysis."
            )
            ai_user = (
                f"BUG_ID: {bug_id}\n\nROOT_CAUSE (excerpt from verify/fp_check/review):\n"
                f"{root_cause_text[:8500]}\n\n"
                f"Status summary: {' | '.join(lines)}"
            )
            ai_result = await call_hermes_api(ai_system, ai_user, audit_id=session.audit_id)
            if ai_result and "[ERROR]" not in ai_result:
                lines.append(f"\n\U0001F916 AI analysis:\n{ai_result.strip()}")
        except Exception as _e:
            pass

    if not lines:
        return ""
    return "\n".join(lines) + "\n\n"


async def _ask_next_field(update, chat_id):
    entry = pending_sessions[chat_id]
    missing = entry["missing"]
    idx = entry["idx"]
    fs = missing[idx]
    context_block = await _find_field_context(entry["session"], fs.name)
    from hermes_hybrid import build_question
    text = f"[{idx+1}/{len(missing)}] {context_block}{build_question(fs)}"
    if fs.presets:
        text += "\n\nQuick options (type one, or answer freely):\n" + \
                "\n".join(f"- {p}" for p in fs.presets)
    await update.message.reply_text(text)


def build_system_prompt(soul, skill, mode):
    anchor = (
        f"=== ACTIVE MODE FOR THIS TASK: {mode} ===\n"
        f"Do ONLY MODE {mode}. Follow the section 'MODE {mode}' above if present.\n"
        "If the ROLE, default disposition, mode list, or PRE-AUDIT rules above "
        "conflict with this mode, the ACTIVE MODE wins.\n"
        "Do not write reports for other modes. Do not summarize phase status.\n"
        "=== END OF MODE MARKER ==="
    )
    from datetime import timedelta, timezone
    _now = datetime.now(timezone(timedelta(hours=7)))
    _hari = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[_now.weekday()]
    _bulan = ("January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December")[_now.month - 1]
    _iso = f"{_now.year}-{_now.month:02d}-{_now.day:02d}"
    date_line = (
        f"TODAY'S DATE (UTC+7): {_hari}, {_now.day} {_bulan} {_now.year} "
        f"({_iso}). Use this date for report dates. "
        "Do not guess the year."
    )
    return soul + "\n\n" + skill + "\n\n" + date_line + "\n\n" + anchor


def _save_prompt_snapshot(audit_id, mode, system_prompt, prompt):
    try:
        d = os.path.join(audit_path(audit_id), "prompts")
        os.makedirs(d, exist_ok=True)
        try:
            os.chmod(d, 0o700)
        except Exception:
            pass
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(mode))[:40] or "MODE"
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        fp = os.path.join(d, f"{safe}_{ts}.md")
        body = (f"# PROMPT SNAPSHOT\nmode: {mode}\naudit: {audit_id}\nwaktu: {ts}\n\n"
                f"## SYSTEM PROMPT\n\n{system_prompt}\n\n## PROMPT\n\n{prompt}\n")
        fd = os.open(fp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:
            f.write(body)
        logger.info(f"1a: prompt snapshot {fp} ({len(body)} characters)")
    except Exception:
        logger.warning("1a: saving prompt snapshot failed (continuing)", exc_info=True)
