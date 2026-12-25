
import re
import os
import json
import logging

logger = logging.getLogger(__name__)


def _analyze_semantic_diff(old_code, new_code):
    changes = {
        "modified_functions": [],
        "added_functions": [],
        "removed_functions": [],
        "modified_state_vars": [],
        "permission_changes": [],
        "new_require_statements": [],
        "transfer_pattern_changes": [],
    }
    
    def _extract_functions(code):
        funcs = {}
        pattern = re.compile(r'\bfunction\s+(\w+)\s*\(([^)]*)\)\s*([^{]*)\{', re.MULTILINE)
        for m in pattern.finditer(code):
            name = m.group(1)
            sig = m.group(2).strip()
            mods = m.group(3).strip()
            start = m.end() - 1
            depth = 0
            body_start = start
            for i in range(start, len(code)):
                if code[i] == '{':
                    depth += 1
                elif code[i] == '}':
                    depth -= 1
                    if depth == 0:
                        body = code[body_start:i+1]
                        funcs[name] = {"signature": sig, "modifiers": mods, "body": body}
                        break
        return funcs
    
    def _extract_state_vars(code):
        vars_dict = {}
        pattern = re.compile(r'\b(\w+)\s+(\w+)\s*;\s*$', re.MULTILINE)
        for m in pattern.finditer(code):
            vars_dict[m.group(2)] = m.group(1)
        return vars_dict
    
    def _normalize_body(body):
        body = re.sub(r'//.*$', '', body, flags=re.MULTILINE)
        body = re.sub(r'/\*.*?\*/', '', body, flags=re.DOTALL)
        body = re.sub(r'\s+', ' ', body).strip()
        return body
    
    old_funcs = _extract_functions(old_code)
    new_funcs = _extract_functions(new_code)
    old_vars = _extract_state_vars(old_code)
    new_vars = _extract_state_vars(new_code)
    
    for name in old_funcs:
        if name in new_funcs:
            old_body = _normalize_body(old_funcs[name]["body"])
            new_body = _normalize_body(new_funcs[name]["body"])
            if old_body != new_body:
                changes["modified_functions"].append({
                    "name": name,
                    "old_modifiers": old_funcs[name]["modifiers"],
                    "new_modifiers": new_funcs[name]["modifiers"],
                    "old_sig": old_funcs[name]["signature"],
                    "new_sig": new_funcs[name]["signature"],
                })
                old_body_lower = old_body.lower()
                new_body_lower = new_body.lower()
                if ('transfer(' in old_body_lower or 'transferfrom(' in old_body_lower) and \
                   ('safetransfer' in new_body_lower or '_safetransfer' in new_body_lower):
                    changes["transfer_pattern_changes"].append(name)
                old_requires = set(re.findall(r'require\s*\([^)]+\)', old_body))
                new_requires = set(re.findall(r'require\s*\([^)]+\)', new_body))
                added_requires = new_requires - old_requires
                if added_requires:
                    changes["new_require_statements"].append({
                        "function": name,
                        "added": list(added_requires)
                    })
                if old_funcs[name]["modifiers"] != new_funcs[name]["modifiers"]:
                    changes["permission_changes"].append({
                        "function": name,
                        "old": old_funcs[name]["modifiers"],
                        "new": new_funcs[name]["modifiers"]
                    })
    
    for name in new_funcs:
        if name not in old_funcs:
            changes["added_functions"].append(name)
    
    for name in old_funcs:
        if name not in new_funcs:
            changes["removed_functions"].append(name)
    
    for name in new_vars:
        if name not in old_vars:
            changes["modified_state_vars"].append({"name": name, "type": new_vars[name], "action": "added"})
        elif old_vars[name] != new_vars[name]:
            changes["modified_state_vars"].append({
                "name": name, "old_type": old_vars[name], "new_type": new_vars[name], "action": "modified"
            })
    
    return changes


def _map_changes_to_tests(changes, existing_tests):
    required = set()
    reasoning = []
    critical_high_covered = True
    
    for func_change in changes["modified_functions"]:
        func_name = func_change["name"]
        for test_name, test_body in existing_tests.items():
            if func_name in test_body:
                required.add(test_name)
                reasoning.append(f"Body of function '{func_name}' changed -> test '{test_name}' is REQUIRED")
        if func_name in changes["transfer_pattern_changes"]:
            for test_name, test_body in existing_tests.items():
                if any(kw in test_body.lower() for kw in ['transfer', 'token', 'withdraw', 'deposit']):
                    required.add(test_name)
                    reasoning.append(f"Transfer pattern changed in '{func_name}' -> token test '{test_name}' is REQUIRED")
        for req_info in changes["new_require_statements"]:
            if req_info["function"] == func_name:
                for test_name, test_body in existing_tests.items():
                    if func_name in test_body:
                        required.add(test_name)
                        reasoning.append(f"New require in '{func_name}' -> test '{test_name}' MUST be verified")
    
    for new_func in changes["added_functions"]:
        reasoning.append(f"New function '{new_func}' -> needs a new test (AI generates it)")
    
    for rem_func in changes["removed_functions"]:
        for test_name, test_body in existing_tests.items():
            if rem_func in test_body and test_name not in required:
                reasoning.append(f"Function '{rem_func}' removed -> test '{test_name}' may need an update")
    
    for var_change in changes["modified_state_vars"]:
        var_name = var_change["name"]
        for test_name, test_body in existing_tests.items():
            if var_name in test_body:
                required.add(test_name)
                reasoning.append(f"State variable '{var_name}' changed -> test '{test_name}' is REQUIRED")
    
    bug_pattern = re.compile(r'[RC]-\d+')
    bug_ids_in_tests = {}
    for test_name, test_body in existing_tests.items():
        bugs = set(bug_pattern.findall(test_body))
        for bug in bugs:
            if bug not in bug_ids_in_tests:
                bug_ids_in_tests[bug] = []
            bug_ids_in_tests[bug].append(test_name)
    
    critical_high_bugs = [b for b in bug_ids_in_tests if any(sev in b for sev in ['C-', 'R-01', 'R-02', 'R-05'])]
    for bug in critical_high_bugs:
        has_test = any(t in required for t in bug_ids_in_tests.get(bug, []))
        if not has_test:
            critical_high_covered = False
            reasoning.append(f"WARNING: Bug {bug} (Critical/High) kehilangan test coverage!")
    
    return {
        "required_tests": sorted(required),
        "reasoning": reasoning,
        "critical_high_coverage": critical_high_covered,
        "bug_test_mapping": bug_ids_in_tests,
    }


def _check_test_preservation(old_tests, new_tests, required_tests):
    old_names = set(old_tests.keys())
    new_names = set(new_tests.keys())
    
    preserved = sorted(old_names & new_names)
    missing = sorted(old_names - new_names)
    added = sorted(new_names - old_names)
    
    missing_required = [t for t in required_tests if t in missing]
    
    if len(old_names) == 0:
        coverage_drop = 0.0
    else:
        coverage_drop = (len(missing) / len(old_names)) * 100
    
    should_reject = False
    reject_reasons = []
    
    if missing_required:
        should_reject = True
        reject_reasons.append(f"Required tests are missing: {', '.join(missing_required)}")
    
    if coverage_drop > 20:
        should_reject = True
        reject_reasons.append(f"Coverage drop {coverage_drop:.1f}% > threshold 20%")
    
    old_reverts = sum(1 for body in old_tests.values() if 'expectRevert' in body)
    new_reverts = sum(1 for body in new_tests.values() if 'expectRevert' in body)
    if old_reverts > 0:
        revert_drop = ((old_reverts - new_reverts) / old_reverts) * 100
        if revert_drop > 20:
            should_reject = True
            reject_reasons.append(f"expectRevert drop {revert_drop:.1f}% > threshold 20%")
    else:
        revert_drop = 0.0
    
    return {
        "preserved": preserved,
        "missing": missing,
        "added": added,
        "missing_required": missing_required,
        "coverage_drop_pct": coverage_drop,
        "revert_drop_pct": revert_drop,
        "should_reject": should_reject,
        "reject_reasons": reject_reasons,
    }


def _extract_tests_from_poc(poc_text):
    tests = {}
    pattern = re.compile(r'\bfunction\s+(test_\w+)\s*\(', re.MULTILINE)
    for m in pattern.finditer(poc_text):
        name = m.group(1)
        start = m.start()
        brace_idx = poc_text.find('{', m.end())
        if brace_idx == -1:
            continue
        depth = 0
        for i in range(brace_idx, len(poc_text)):
            if poc_text[i] == '{':
                depth += 1
            elif poc_text[i] == '}':
                depth -= 1
                if depth == 0:
                    tests[name] = poc_text[start:i+1]
                    break
    return tests



def _log_decision(audit_id, decision_type, details, audit_path_func):
    trail_file = os.path.join(audit_path_func(audit_id), "audit_trail.json")
    entry = {
        "timestamp": __import__('datetime').datetime.now().isoformat(),
        "audit_id": audit_id,
        "decision_type": decision_type,
        "details": details
    }
    trail = []
    if os.path.exists(trail_file):
        try:
            with open(trail_file, 'r', encoding='utf-8') as f:
                trail = json.load(f)
        except Exception:
            trail = []
    trail.append(entry)
    try:
        with open(trail_file, 'w', encoding='utf-8') as f:
            json.dump(trail, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"[LAPIS 4] Failed to write audit_trail: {e}")


def _check_coverage_trend(audit_id, audit_path_func):
    trail_file = os.path.join(audit_path_func(audit_id), "audit_trail.json")
    if not os.path.exists(trail_file):
        return None
    try:
        with open(trail_file, 'r', encoding='utf-8') as f:
            trail = json.load(f)
    except Exception:
        return None
    
    rejects = [e for e in trail if e.get("decision_type") == "reject_poc_draft"]
    if len(rejects) >= 3:
        return f"WARNING: {len(rejects)}x consecutive rejects for {audit_id} — the threshold may need tuning!"
    return None
