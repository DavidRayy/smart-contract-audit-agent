import asyncio
import logging
import re

from ai_client import call_hermes_api

logger = logging.getLogger(__name__)

async def _ai_corroborate_finding(kind_label, context_window, question_hint, audit_id=None, kode_text=None):
    try:
        system_prompt = (
            "You are a senior smart contract auditor. Answer with ONLY one "
            "word: CONFIRMED or NOT_CONFIRMED. Do not add any explanation."
        )
        code_section = ""
        code_instruction = ""
        if kode_text:
            code_section = (
                "\n\n=== ORIGINAL CONTRACT CODE (primary source, MUST be used for "
                "verification, DO NOT just trust the report narrative) ===\n"
                f"{kode_text[:12000]}\n=== END OF CONTRACT CODE ==="
            )
            code_instruction = (
                " MANDATORY RULE: ignore whether the report narrative above is written "
                "concretely or generically - that is IRRELEVANT. The answer is decided "
                "ONLY by facts in the ORIGINAL CONTRACT CODE. Distinguish: (a) a real "
                "exploitable bug or gap vs (b) a legitimate design decision or trade-off "
                "even if debatable (e.g. authorization limited to one specific role "
                "is a STANDARD PATTERN, not automatically a bug, as long as the code consistently "
                "enforces it). Answer CONFIRMED only if the code itself, read "
                "line by line, shows a real exploitable gap. Answer "
                "NOT_CONFIRMED if the code already enforces adequate protection for "
                "the case discussed, even if the design can be criticized in other ways."
            )
        user_prompt = (
            f"Below is an excerpt of a smart contract audit report about '{kind_label}':\n\n"
            f"{context_window}"
            f"{code_section}\n\n"
            f"{question_hint}{code_instruction} Answer with ONLY one word: "
            "CONFIRMED or NOT_CONFIRMED."
        )
        _tasks = [
            call_hermes_api(system_prompt, user_prompt, audit_id, temperature=0.0)
            for _ in range(3)
        ]
        _raw_results = await asyncio.gather(*_tasks, return_exceptions=True)
        _votes = []
        for _idx, _r in enumerate(_raw_results):
            if isinstance(_r, Exception):
                logger.warning(f"[{kind_label}_ai_confirm] attempt {_idx+1}/3 EXCEPTION: {_r}")
                raise _r
            _v = "CONFIRMED" in _r.upper() and "NOT_CONFIRMED" not in _r.upper()
            _votes.append(_v)
            logger.info(f"[{kind_label}_ai_confirm] attempt {_idx+1}/3 -> {_v}")
        confirmed = sum(_votes) >= 2
        logger.info(f"[{kind_label}_ai_confirm] votes={_votes} FINAL ai_confirmed={confirmed} kode_included={bool(kode_text)}")
        return confirmed
    except Exception as e:
        logger.warning(f"AI-confirm {kind_label} failed, falling back to regex/keyword-only: {e}")
        return None

async def _suggest_fokus(scope_text, inv_text, audit_id=None, kode_text=None):
    combined = (scope_text or "") + " " + (inv_text or "")
    low = combined.lower()
    violated = len(re.findall(r"violated", low))

    if "treasury" in low and ("withdraw" in low or "drain" in low):
        _treasury_mentions = list(re.finditer(r"treasury|withdraw|drain", low))
        _treasury_window = "\n---\n".join(
            low[max(0, m.start() - 300):m.end() + 300] for m in _treasury_mentions[:5]
        )
        _confirmed = await _ai_corroborate_finding(
            "treasury/withdraw",
            _treasury_window,
            "Based on the ORIGINAL CONTRACT CODE above (not the writing style): does the "
            "treasury/withdraw function in question really have a gap that lets "
            "funds be accessed or withdrawn illegitimately by a party that should not "
            "be able to? Answer NOT_CONFIRMED if the code already restricts access correctly.",
            audit_id,
      kode_text,
        )
        if _confirmed is not False:
            return "business logic (treasury/withdraw function detected + " + str(violated) + " invariant VIOLATED, double-checked via AI second opinion)"

    _reentrancy_mentions = list(re.finditer(r"reentranc\w*", low))
    _reentrancy_corroborated = False
    for _m in _reentrancy_mentions:
        _window = low[max(0, _m.start() - 200):_m.end() + 200]
        if re.search(r"violated|bug confirmed|test\w*.{0,20}fail", _window):
            _reentrancy_corroborated = True
            break
    if _reentrancy_corroborated:
        _confirm_window = "\n---\n".join(
            low[max(0, m.start() - 300):m.end() + 300] for m in _reentrancy_mentions
        )
        _confirmed = await _ai_corroborate_finding(
            "reentrancy",
            _confirm_window,
            "Based on the ORIGINAL CONTRACT CODE above: is there an external call "
            "(external call/raw call/transfer) that happens BEFORE state is updated, "
            "without a guard (reentrancy guard/checks-effects-interactions), so that "
            "reentrancy is exploitable? Answer NOT_CONFIRMED if state is updated "
            "before the external call, or an adequate guard exists.",
            audit_id,
      kode_text,
        )
        if _confirmed is not False:
            return "reentrancy (CONFIRMED reentrancy indication - VIOLATED/FAIL/BUG CONFIRMED nearby, double-checked via AI second opinion)"

    if "access control" in low or "onlyowner" in low or "role" in low:
        _ac_mentions = list(re.finditer(r"access control|onlyowner|role", low))
        _ac_window = "\n---\n".join(
            low[max(0, m.start() - 300):m.end() + 300] for m in _ac_mentions[:5]
        )
        _confirmed = await _ai_corroborate_finding(
            "access control",
            _ac_window,
            "Based on the ORIGINAL CONTRACT CODE above: is there a sensitive function (changes "
            "important state, transfers funds, admin action) that has NO access "
            "restriction at all, or one that can be bypassed or has wrong logic? Answer "
            "NOT_CONFIRMED if every sensitive function has a require/modifier "
            "that consistently enforces access control - even if it is limited "
            "to a single role or address (a legitimate design pattern, not automatically a gap).",
            audit_id,
      kode_text,
        )
        if _confirmed is not False:
            return "access control (access control pattern detected in scope, double-checked via AI second opinion)"

    if violated > 0:
        _viol_mentions = list(re.finditer(r"violated", low))
        _viol_window = "\n---\n".join(
            low[max(0, m.start() - 300):m.end() + 300] for m in _viol_mentions[:5]
        )
        _confirmed = await _ai_corroborate_finding(
            "business logic",
            _viol_window,
            "Based on the ORIGINAL CONTRACT CODE above: is the logic marked VIOLATED "
            "STILL in the current code as a genuinely exploitable bug "
            "(wrong state machine, missing or wrong guard), OR is it VIOLATED for "
            "another reason (the test harness itself, already fixed in the code, or a "
            "known issue deliberately documented separately, not a new bug to be "
            "reported again)? Answer NOT_CONFIRMED if the current code does not show "
            "broken logic for this specific case.",
            audit_id,
      kode_text,
        )
        if _confirmed is not False:
            return "business logic (" + str(violated) + " invariant VIOLATED detected, double-checked via AI second-opinion)"

    return "whole contract (no specific signal detected/confirmed)"
