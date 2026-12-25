from ai_client import CF_ACCOUNT_ID, OPENROUTER_MODEL_PRIMARY, call_hermes_api
from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner
from skill_prompts import HERMES_DIR, read_skill, SKILL_MARKER, get_skill_for_mode, read_soul, PREFILL_RULES, _prefill_hint, _contradiction_warnings, _P2_LOGGED, _session_contradiction_notes, _find_field_context, _ask_next_field, build_system_prompt, _save_prompt_snapshot


async def _generate_poc_retry_draft(aid, failed_names, sol_path, output):
    import re as _re
    with open(sol_path, "r", encoding="utf-8") as f:
        sol_content = f.read()

    test_bodies = []
    for name in failed_names:
        m = _re.search(
            r"function\s+" + _re.escape(name) + r"\s*\([^)]*\)[^{]*\{",
            sol_content
        )
        if not m:
            continue
        brace_start = m.end() - 1
        depth = 0
        i = brace_start
        body_end = None
        while i < len(sol_content):
            ch = sol_content[i]
            if ch == chr(123):
                depth += 1
            elif ch == chr(125):
                depth -= 1
                if depth == 0:
                    body_end = i + 1
                    break
            i += 1
        if body_end is not None:
            test_bodies.append(sol_content[m.start():body_end])

    all_contract_names = _re.findall(
        r"^contract\s+(\w+)", sol_content, _re.MULTILINE
    )
    referenced_names = set()
    for body in test_bodies:
        for cname in all_contract_names:
            if _re.search(r"\bnew\s+" + _re.escape(cname) + r"\s*\(", body):
                referenced_names.add(cname)

    supporting_contracts = []
    for cname in referenced_names:
        cm = _re.search(r"^contract\s+" + _re.escape(cname) + r"\b[^{]*\{", sol_content, _re.MULTILINE)
        if not cm:
            continue
        c_brace_start = cm.end() - 1
        c_depth = 0
        ci = c_brace_start
        c_body_end = None
        while ci < len(sol_content):
            cch = sol_content[ci]
            if cch == chr(123):
                c_depth += 1
            elif cch == chr(125):
                c_depth -= 1
                if c_depth == 0:
                    c_body_end = ci + 1
                    break
            ci += 1
        if c_body_end is not None:
            supporting_contracts.append(sol_content[cm.start():c_body_end])

    context_parts = []
    for stage_name, label in [
        ("fix", "APPLIED FIX"),
        ("verify", "VERIFIED FINDINGS"),
        ("fp_check", "FALSE-POSITIVE CHECK"),
        ("review_audit", "REVIEW AUDIT"),
        ("scope", "SCOPE"),
    ]:
        val = load_stage(aid, stage_name)
        if val:
            context_parts.append("### " + label + "\n" + val)
    context_block = "\n\n".join(context_parts) if context_parts else "(no additional stage data)"

    tests_block = "\n\n".join(
        "```solidity\n" + b + "\n```" for b in test_bodies
    )
    if supporting_contracts:
        tests_block += "\n\n### SUPPORTING CONTRACTS USED BY THE TEST\n\n" + "\n\n".join(
            "```solidity\n" + c + "\n```" for c in supporting_contracts
        )

    skill = read_skill("audit-poc-verify")
    soul = read_soul()
    system_prompt = soul + "\n\n" + skill
    has_fix_stage = bool(load_stage(aid, "fix"))
    if has_fix_stage:
        mode_instruction = (
            "WARNING: this audit has ALREADY BEEN FIXED. The exploit WILL revert. "
            "You MUST wrap the exploit action with vm.expectRevert(\'<error message from require>\') "
            "and must NOT expect the exploit to succeed. Fix the vm.roll logic to match."
        )
    else:
        mode_instruction = (
            "WARNING: this is the VERIFY stage (the original bug is NOT fixed yet). "
            "The exploit MUST succeed without reverting. DO NOT use vm.expectRevert on the main exploit action."
        )

    user_prompt = (
        f"MODE: PERBAIKI-POC-GAGAL\n\n"
        f"The test below FAILS with an 'unexpected revert' (not an ordinary "
        f"assertion) - so the PoC is probably designed wrong.\n\n"
        f"CONTEXT (ordered from strongest to weakest evidence):\n{context_block}\n\n"
        f"FAILING TEST FUNCTIONS:\n{tests_block}\n\n"
        f"FORGE ERROR OUTPUT (last 2500 chars):\n```\n{output[-2500:]}\n```\n\n"
        f"TASK: rewrite the failing test functions to match the actual contract behavior.\n"
        f"{mode_instruction}\n"
        f"Do not rename the test functions. Return ONLY the Solidity code of the "
        f"fixed functions in a code block, ready to paste back."
    )
    result = await call_hermes_api(system_prompt, user_prompt, audit_id=aid)
    return result
