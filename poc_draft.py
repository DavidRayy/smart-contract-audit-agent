import logging, os
import hermes_coverage_guard
from datetime import datetime
from ai_client import call_hermes_api
from audit_storage import audit_path
from forge_exec import run_forge_test
from poc_lessons import _record_poc_lesson, _build_poc_lessons_prompt_snippet
from code_checks import _detect_target_redefinition
from report_utils import _detect_poc_semantic_drift
from solidity_utils import _diagnose_compile_error, _extract_contract_name_from_code, _extract_solidity_from_draft_md

logger = logging.getLogger(__name__)

POC_STATIC_CHECKLIST = (
    "\n\nMANDATORY RULES (from bug patterns found repeatedly, DO NOT "
    "repeat them):\n"
    "1. Imports MUST be named imports: `import {Symbol} from \"path.sol\";` - NEVER "
    "use a plain import `import \"path.sol\";`, because it can collide with symbols "
    "from other imports (e.g. a custom interface vs an OpenZeppelin interface that "
    "are both named IERC20).\n"
    "2. If a function returns a struct (return type `SomeStruct memory`), DO NOT "
    "destructure it as a tuple like `(uint256 a, uint256 b) = fn()`. You MUST "
    "assign it to a struct variable first: `SomeStruct memory s = fn(); uint256 a = "
    "s.fieldA;`\n"
    "3. Contract/variable names MUST match exactly (case-sensitive) between the "
    "definition and every use - double-check before answering, avoid typos such as "
    "defining \"MaliciousToken\" but using \"MaliciousERC20\".\n"
    "4. You MUST end the answer with ONE COMPLETE Solidity code block inside a ```solidity ... ``` code fence (opened AND closed) - DO NOT only write a description/list of changes without code. If needed, SHORTEN the explanation so the complete code still fits.\n"
    "5. If a struct/enum is declared INSIDE a contract (not file-scope/top-level), DO NOT named-import it directly like `import {StructName} from \"path.sol\";` - this fails to compile (an error such as \"Expected identifier but got '('\"). Nested structs/enums MUST be accessed via `ContractName.StructName`.\n"
    "6. A test function NAME MUST really be proven by its BODY - if the name "
    "contains words such as \"SilentFail\", \"Revert\", \"Bypass\", etc, "
    "you MUST make sure the mock/assertion in the body simulates exactly that "
    "scenario (e.g. a mock that really does `return false`, not another mock that "
    "only fails due to insufficient balance). Before answering, check: do the "
    "function name and its logic really match?\n"
    "7. DO NOT use `vm.expectRevert()` WITHOUT an argument (generic). You MUST give "
    "the specific reason string matching the `require()` message in the target code "
    "under test, e.g. `vm.expectRevert(\"insufficient balance\")`. If the reason "
    "can really vary, explain why in a comment before the expectRevert line.\n"
    "8. When writing a NEW test function that copies the structure/pattern of "
    "ANOTHER test function in the same PoC, DO NOT inherit its precondition/setup "
    "(e.g. token/voting-power/balance/role) automatically. You MUST re-derive the "
    "preconditions from scratch for this test scenario - check: does the address "
    "used really have every prerequisite (balance, voting power, role) BEFORE the "
    "vm.expectRevert() line or the main assertion runs?\n"
    "9. The '=== LATEST FIXED CODE ===' section in the prompt contains the FINAL "
    "source code of the target contract - you MUST COPY the target contract "
    "definition EXACTLY (function names, parameter order, modifiers, require/revert "
    "messages, struct fields) as it appears there. DO NOT rewrite or paraphrase the "
    "target contract logic from memory or assumption, even if you think you know it "
    "from an earlier fix description - it may differ from the real source. Only "
    "ADDITIONAL mock/helper contracts (not the target) may be written by you if "
    "needed.\n"
    "10. You MUST import the target contract from the fixed .sol file (example: "
    "import {ContractName} from \"../src/ContractName.sol\";). It is STRICTLY "
    "FORBIDDEN to redefine the target contract inline in the PoC file. Mock tokens "
    "MUST implement EXACTLY the same interface the target contract uses.\n"
)


async def _ai_crosscheck_poc_intent(poc_text_original, extracted_code, audit_id, drift_reason):
    system_prompt = (
        "You are an independent reviewer. Compare the two Foundry (Solidity) PoC versions "
        "below - the OLD version and the NEW version (automatically updated). Your ONLY "
        "task is to judge whether the NEW version still tests EXACTLY the same exploit/"
        "security scenario as the OLD version, or whether its assertion/expectRevert has "
        "been weakened/removed/changed in meaning. Answer in the format: 'SAME' or "
        "'DIFFERENT', followed by a 1-2 sentence reason."
    )
    user_prompt = (
        "Automatic detection flagged: " + drift_reason + "\n\n"
        "=== OLD PoC ===\n" + poc_text_original[:6000] + "\n\n"
        "=== NEW PoC ===\n" + extracted_code[:6000]
    )
    result = await call_hermes_api(system_prompt, user_prompt, audit_id)
    return result


async def _generate_poc_draft(audit_id, clean_code, mismatches):
    MAX_RETRY = 2
    created = []
    for poc_file, missing in mismatches.items():
        try:
            poc_path = os.path.join(audit_path(audit_id), poc_file)
            with open(poc_path, "r", encoding="utf-8") as f:
                poc_text = f.read()
            is_attack_style = "expectRevert" not in poc_text
            style_note = (
                "attack-style (WITHOUT vm.expectRevert() on the exploit action)"
                if is_attack_style
                else "verify-fix-style (WITH vm.expectRevert() before the exploit action)"
            )
            system_prompt = (
                "You help update an outdated Foundry (Solidity) PoC file "
                "because the contract code changed during the fix. Update the PoC as "
                "little as possible to match the new code (renamed functions/"
                "parameters), WITHOUT changing the type of test. This PoC is of type: "
                + style_note + ". Keep this type no matter what. "
                "Answer ONLY in this format: short title, then the list of changes "
                "(bullet list), then the complete updated code block inside a "
                "```solidity ... ``` code fence."
            
                + POC_STATIC_CHECKLIST
                + _build_poc_lessons_prompt_snippet()
            )
            user_prompt = (
                "BUG_ID/AUDIT: " + audit_id + "\n"
                "Functions called by the old PoC that no longer exist in the new code: "
                + ", ".join(sorted(missing)[:8]) + "\n\n"
                "=== OLD PoC (" + poc_file + ") ===\n" + poc_text[:6000] + "\n\n"
                "=== LATEST FIXED CODE ===\n" + clean_code[:8000]
            )
            ai_result = await call_hermes_api(system_prompt, user_prompt, audit_id)
            if ai_result.startswith("[ERROR]"):
                logger.error(f"Stage 5 failed to generate draft for {poc_file}: {ai_result}")
                continue

            _semantic_changes = hermes_coverage_guard._analyze_semantic_diff(poc_text, clean_code)
            _old_tests = hermes_coverage_guard._extract_tests_from_poc(poc_text)
            _test_mapping = hermes_coverage_guard._map_changes_to_tests(_semantic_changes, _old_tests)
            _required_tests = _test_mapping.get("required_tests", [])
            if _test_mapping.get("reasoning"):
                logger.info(f"[LAPIS 1] {audit_id}/{poc_file}: " + " | ".join(_test_mapping["reasoning"][:5]))
            if not _test_mapping.get("critical_high_coverage", True):
                logger.warning(f"[LAPIS 1] {audit_id}/{poc_file}: WARNING - Critical/High bug kehilangan test coverage!")

            compile_ok = False
            compile_note = ""
            attempt = 0
            current_ai_result = ai_result
            current_user_prompt = user_prompt
            while attempt <= MAX_RETRY:
                extracted_code = _extract_solidity_from_draft_md(current_ai_result)
                if not extracted_code:
                    _record_poc_lesson(audit_id, "tahap5_no_code", "The AI did not include a complete ```solidity``` code block (the answer probably ran out of room in the description before writing the code).")
                    compile_note = f"No solidity code block found in the AI answer (attempt {attempt + 1})."
                    if attempt == MAX_RETRY:
                        compile_note += " - FAILED after maximum retries, compile check skipped."
                        break
                    retry_prompt = (
                        current_user_prompt
                        + "\n\n=== PREVIOUS ANSWER DID NOT INCLUDE A CODE BLOCK ==="
                        + "\nYour previous answer did not contain complete code in a ```solidity ... ``` code fence. "
                        "SHORTEN the explanation/list of changes, and you MUST include the COMPLETE Solidity code "
                        "inside a ```solidity ... ``` fence through to the end of the answer."
                    )
                    retry_result = await call_hermes_api(system_prompt, retry_prompt, audit_id)
                    if retry_result.startswith("[ERROR]"):
                        compile_note += " (AI retry failed, stopped)"
                        break
                    current_ai_result = retry_result
                    current_user_prompt = retry_prompt
                    attempt += 1
                    continue
                _redef_reason = _detect_target_redefinition(extracted_code, clean_code)
                if _redef_reason:
                    _record_poc_lesson(audit_id, "tahap5_redefinition", _redef_reason)
                    compile_note = f"Validation FAILED (attempt {attempt + 1}): {_redef_reason}"
                    if attempt == MAX_RETRY:
                        break
                    retry_prompt = (
                        current_user_prompt
                        + "\n\n=== PREVIOUS ANSWER VIOLATED RULE 9 (TARGET CONTRACT REDEFINITION) ===\n"
                        + _redef_reason
                        + "\n\nCOPY the target contract definition EXACTLY from the LATEST FIXED CODE "
                        "section above, DO NOT rewrite it from memory. Answer in the same "
                        "format as before."
                    )
                    retry_result = await call_hermes_api(system_prompt, retry_prompt, audit_id)
                    if retry_result.startswith("[ERROR]"):
                        compile_note += " (AI retry failed, stopped)"
                        break
                    current_ai_result = retry_result
                    current_user_prompt = retry_prompt
                    attempt += 1
                    continue
                try:
                    with open(poc_path, "w", encoding="utf-8") as f:
                        f.write(extracted_code)
                    match_contract = _extract_contract_name_from_code(extracted_code)
                    check_res = run_forge_test(audit_id, match_contract=match_contract)
                finally:
                    with open(poc_path, "w", encoding="utf-8") as f:
                        f.write(poc_text)
                category = check_res.get("category")
                if category == "COMPILE_ERROR":
                    fail_detail = check_res.get("fail_detail") or "Compile error details not detected."
                    _diag_hint = _diagnose_compile_error(fail_detail)
                    _record_poc_lesson(audit_id, "tahap5", fail_detail, hint=_diag_hint)
                    compile_note = f"Compile FAILED after {attempt + 1} attempts. Last error: {fail_detail}"
                    if attempt == MAX_RETRY:
                        break
                    retry_prompt = (
                        current_user_prompt
                        + "\n\n=== PREVIOUS ANSWER FAILED TO COMPILE, COMPILER ERROR ===\n"
                        + fail_detail
                        + "\n\nFix the code above so it compiles, DO NOT repeat "
                        "the same mistake. Answer in the same format as before."
                    )
                    retry_result = await call_hermes_api(system_prompt, retry_prompt, audit_id)
                    if retry_result.startswith("[ERROR]"):
                        compile_note += " (AI retry failed, stopped)"
                        break
                    current_ai_result = retry_result
                    current_user_prompt = retry_prompt
                    attempt += 1
                    continue
                elif category is None and check_res.get("error"):
                    compile_note = f"Compile check could not run (infra): {check_res.get('error')}"
                    break
                else:
                    compile_ok = True
                    compile_note = f"Passed compile check (attempt {attempt + 1})."
                    _drift_reason = _detect_poc_semantic_drift(poc_text, extracted_code)
                    if _drift_reason:
                        compile_note += f" \u26a0\ufe0f WARNING: assertion may have been weakened ({_drift_reason}). Running AI cross-check..."
                        _crosscheck_result = await _ai_crosscheck_poc_intent(poc_text, extracted_code, audit_id, _drift_reason)
                        compile_note += f"\n\nAI cross-check result:\n{_crosscheck_result}"
                    break
            ai_result = current_ai_result
            _new_tests = hermes_coverage_guard._extract_tests_from_poc(extracted_code)
            _preservation = hermes_coverage_guard._check_test_preservation(_old_tests, _new_tests, _required_tests)
            
            _coverage_report = (
                f"\n\n**Coverage Analysis (Layers 1-2):**\n"
                f"- Old tests: {len(_old_tests)} | New tests: {len(_new_tests)} | "
                f"Preserved: {len(_preservation['preserved'])} | Missing: {len(_preservation['missing'])}\n"
                f"- Coverage drop: {_preservation['coverage_drop_pct']:.1f}% | "
                f"expectRevert drop: {_preservation['revert_drop_pct']:.1f}%\n"
                f"- Critical/High coverage: {'OK' if _test_mapping.get('critical_high_coverage') else 'WARNING'}\n"
            )
            if _preservation['missing']:
                _coverage_report += f"- MISSING tests: {', '.join(_preservation['missing'])}\n"
            if _preservation['missing_required']:
                _coverage_report += f"- MANDATORY tests missing: {', '.join(_preservation['missing_required'])}\n"
            if _preservation['added']:
                _coverage_report += f"- NEW tests: {', '.join(_preservation['added'])}\n"
            
            if _preservation['should_reject']:
                _coverage_warning = (
                    "\n\nCOVERAGE GUARD TRIGGERED - "
                    "This draft significantly WEAKENS the testing. "
                    "Reason: " + " | ".join(_preservation['reject_reasons']) +
                    "\n\nRECOMMENDATION: Reject this draft. The original version ("
                    + poc_file + ") is kept. "
                    "Run /run_poc " + audit_id + " with the original version."
                )
                compile_note += _coverage_warning
                logger.warning(f"[LAPIS 2] {audit_id}/{poc_file}: COVERAGE GUARD TRIGGERED - " +
                    " | ".join(_preservation['reject_reasons']))
            else:
                _coverage_report += "- Coverage guard: PASSED\n"
            
            compile_note += _coverage_report


            base_name = poc_file[:-4] if poc_file.endswith(".sol") else poc_file
            draft_name = base_name + "_draft.md"
            draft_path = os.path.join(audit_path(audit_id), draft_name)
            status_line = (
                "\u2705 Passed automatic compile check. " + compile_note
                if compile_ok
                else "\u26a0\ufe0f Automatic compile check FAILED after retry - manual review REQUIRED before approval. " + compile_note
            )
            md_content = (
                "# PoC Update Draft: " + poc_file + "\n\n"
                "**PoC type (preserved):** " + style_note + "\n\n"
                "**Compile-check:** " + status_line + "\n\n"
                "**Status:** DRAFT - not applied yet. Review the content below, then "
                "run `/approve_poc_draft " + audit_id + "` to overwrite "
                + poc_file + " with this version, or ignore this draft if "
                "it is not suitable.\n\n---\n\n" + ai_result + "\n"
            )
            with open(draft_path, "w", encoding="utf-8") as f:
                f.write(md_content)
            created.append(draft_name)
        except Exception:
            logger.exception(f"Stage 5: failed to generate draft for {poc_file}")
            continue
    return created


async def _generate_poc_negatif_draft(audit_id, clean_code, diff_review_text, description):
    poc_path = os.path.join(audit_path(audit_id), "verify_poc.sol")
    if not os.path.exists(poc_path):
        return None, None
    with open(poc_path, "r", encoding="utf-8") as f:
        poc_text = f.read()
    system_prompt = (
        "You help create 1 NEW Foundry (Solidity) test function to "
        "prove or disprove a specific finding from DIFF-REVIEW (a regression or potential "
        "bug from a code redesign). This PoC must be HONEST: if the described scenario "
        "really is exploitable, prove it all the way WITHOUT vm.expectRevert() on the "
        "exploit action (attack-style). If the scenario turns out to be blocked/safe, "
        "write a test that proves it with vm.expectRevert() BEFORE the action that "
        "should be blocked (verify-fix-style). Do not assume the result before writing - "
        "write a test that really exercises the scenario exactly as described. "
        "The function MUST be compatible with the existing contract structure "
        "(use the same state/setUp, do not redefine them). "
        "Answer ONLY in this format: short title, short explanation of why this test is "
        "attack-style or verify-fix-style, then 1 code block with the test function "
        "(function test_... external/public { ... }) inside a "
        "```solidity ... ``` code fence - DO NOT include a contract wrapper, imports, or "
        "other functions, ONLY 1 single test function ready to paste."
    
        + POC_STATIC_CHECKLIST
                + _build_poc_lessons_prompt_snippet()
    )
    user_prompt = (
        f"AUDIT: {audit_id}\n\n"
        f"FINDING TO BE PROVEN (from user):\n{description}\n\n"
        f"DIFF-REVIEW RESULT (finding context):\n{(diff_review_text or '')[:5000]}\n\n"
        f"=== LATEST FIXED CODE ===\n{clean_code[:8000]}\n\n"
        f"=== EXISTING verify_poc.sol (for structural consistency) ===\n{poc_text[:6000]}"
    )
    ai_result = await call_hermes_api(system_prompt, user_prompt, audit_id)
    if ai_result.startswith("[ERROR]"):
        logger.error(f"Stage 7 failed to generate negative PoC draft for {audit_id}: {ai_result}")
        return None, None
    MAX_RETRY_T7 = 2
    compile_ok = False
    compile_note = ""
    attempt = 0
    current_ai_result = ai_result
    current_user_prompt = user_prompt
    match_contract_t7 = _extract_contract_name_from_code(poc_text)
    while attempt <= MAX_RETRY_T7:
        extracted_func = _extract_solidity_from_draft_md(current_ai_result)
        if not extracted_func:
            _record_poc_lesson(audit_id, "tahap7_no_code", "The AI did not include a complete test function code block in the Stage 7 answer.")
            compile_note = f"No solidity code block found in the AI answer (attempt {attempt + 1})."
            if attempt == MAX_RETRY_T7:
                compile_note += " - FAILED after maximum retries, compile check skipped."
                break
            retry_prompt = (
                current_user_prompt
                + "\n\n=== PREVIOUS ANSWER DID NOT INCLUDE A CODE BLOCK ==="
                + "\nYou MUST include 1 complete test function inside a ```solidity ... ``` fence."
            )
            retry_result = await call_hermes_api(system_prompt, retry_prompt, audit_id)
            if retry_result.startswith("[ERROR]"):
                compile_note += " (AI retry failed, stopped)"
                break
            current_ai_result = retry_result
            current_user_prompt = retry_prompt
            attempt += 1
            continue
        last_brace_idx = poc_text.rfind("}")
        if last_brace_idx == -1:
            compile_note = "No closing brace found in verify_poc.sol, compile check skipped."
            break
        temp_poc_content = (
            poc_text[:last_brace_idx].rstrip() + "\n\n    " +
            extracted_func.strip() + "\n" + poc_text[last_brace_idx:]
        )
        try:
            with open(poc_path, "w", encoding="utf-8") as f:
                f.write(temp_poc_content)
            check_res = run_forge_test(audit_id, match_contract=match_contract_t7)
        finally:
            with open(poc_path, "w", encoding="utf-8") as f:
                f.write(poc_text)
        category = check_res.get("category")
        if category == "COMPILE_ERROR":
            fail_detail = check_res.get("fail_detail") or "Compile error details not detected."
            _record_poc_lesson(audit_id, "tahap7", fail_detail)
            compile_note = f"Compile FAILED after {attempt + 1} attempts. Last error: {fail_detail}"
            if attempt == MAX_RETRY_T7:
                break
            retry_prompt = (
                current_user_prompt
                + "\n\n=== PREVIOUS ANSWER FAILED TO COMPILE, COMPILER ERROR ===\n"
                + fail_detail
                + "\n\nFix the code above so it compiles, DO NOT repeat "
                "the same mistake. Answer in the same format as before."
            )
            retry_result = await call_hermes_api(system_prompt, retry_prompt, audit_id)
            if retry_result.startswith("[ERROR]"):
                compile_note += " (AI retry failed, stopped)"
                break
            current_ai_result = retry_result
            current_user_prompt = retry_prompt
            attempt += 1
            continue
        elif category is None and check_res.get("error"):
            compile_note = f"Compile check could not run (infra): {check_res.get('error')}"
            break
        else:
            compile_ok = True
            compile_note = f"Passed compile check (attempt {attempt + 1})."
            break
    ai_result = current_ai_result
    status_line_t7 = (
        "\u2705 Passed automatic compile check. " + compile_note
        if compile_ok
        else "\u26a0\ufe0f Automatic compile check FAILED after retry - manual review REQUIRED before approval. " + compile_note
    )
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    draft_name = f"poc_negatif_{ts}_draft.md"
    draft_path = os.path.join(audit_path(audit_id), draft_name)
    md_content = (
        f"# Negative PoC Draft (Stage 7) - {audit_id}\n\n"
        f"**Finding description:** {description}\n\n"
        f"**Compile-check:** {status_line_t7}\n\n"
        f"**Status:** DRAFT - not applied yet. Review the content below, then "
        f"run `/approve_poc_negatif {audit_id} {draft_name}` to insert "
        f"this function into verify_poc.sol, or ignore this draft if it is not suitable.\n\n"
        f"---\n\n{ai_result}\n"
    )
    with open(draft_path, "w", encoding="utf-8") as f:
        f.write(md_content)
    return draft_name, draft_path
