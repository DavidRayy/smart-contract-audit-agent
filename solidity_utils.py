import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
import glob
import re as _re_dupcheck

def _sanitize_finding_id(fid):
    if not fid:
        return None
    import re as _re
    safe = _re.sub(r"[^A-Za-z0-9_-]", "", fid)
    return safe[:40] if safe else None

def _sanitize_solidity_output(code):
    import re as _re
    try:
        uses_vm = _re.search(r'\bvm\.\w+', code) is not None
        has_forge_std_test = 'forge-std/Test.sol' in code
        has_test_inherit = _re.search(r'contract\s+\w+\s+is\s+[\w,\s]*\bTest\b', code) is not None
        has_stdcheats_inherit = _re.search(r'contract\s+\w+\s+is\s+[\w,\s]*\bStdCheats\b', code) is not None

        if uses_vm and not has_forge_std_test and not has_test_inherit and not has_stdcheats_inherit:
            import_matches = list(_re.finditer(r'^import\s.*?;\s*$', code, _re.MULTILINE))
            insert_text = 'import {Test} from "forge-std/Test.sol";'
            if import_matches:
                last_import_end = import_matches[-1].end()
                code = code[:last_import_end] + '\n' + insert_text + code[last_import_end:]
            else:
                pragma_match = _re.search(r'^pragma\s+solidity.*?;\s*$', code, _re.MULTILINE)
                if pragma_match:
                    insert_at = pragma_match.end()
                    code = code[:insert_at] + '\n' + insert_text + code[insert_at:]
                else:
                    code = insert_text + '\n' + code

            def _add_is_test(m):
                name = m.group(1)
                existing_is = m.group(2)
                if existing_is:
                    return f'contract {name} is {existing_is.strip()}, Test {{'
                return f'contract {name} is Test {{'
            code = _re.sub(
                r'contract\s+(\w+)(?:\s+is\s+([\w,\s]+))?\s*\{',
                _add_is_test,
                code,
                count=1
            )

        struct_mapping_pattern = _re.compile(
            r'(struct\s+(\w+)\s*\{[^}]*\}\s*\n\s*mapping\((\w+)\s*=>\s*\2\)\s*(?:public|external)\s+(\w+)\s*;)',
            _re.DOTALL
        )
        def _add_getter(m):
            full_decl = m.group(1)
            struct_name = m.group(2)
            key_type = m.group(3)
            var_name = m.group(4)
            getter_name = 'get' + var_name[0].upper() + var_name[1:]
            if _re.search(r'\bfunction\s+' + _re.escape(getter_name) + r'\s*\(', code):
                return full_decl
            getter_code = (
                f'\n\n    function {getter_name}({key_type} key) external view '
                f'returns ({struct_name} memory) {{\n'
                f'        return {var_name}[key];\n'
                f'    }}'
            )
            return full_decl + getter_code
        code = struct_mapping_pattern.sub(_add_getter, code)

        was_fixed = False

        def _fix_pola_a(m):
            return m.group(1) + '\n' + m.group(2)

        new_code = _re.sub(r'([a-z])(contract\s+\w+\s+is\b)', _fix_pola_a, code)
        new_code = _re.sub(r'([a-z])(function\s+\w+\s*\()', _fix_pola_a, new_code)
        if new_code != code:
            was_fixed = True
            code = new_code

        def _fix_pola_b(m):
            return m.group(1) + '\n        ' + m.group(3)

        new_code = _re.sub(
            r'(//[^\n]*?)(\s{2,})(uint\d*\s+\w+\s*=|bool\s+\w+\s*=|address\s+\w+\s*=)',
            _fix_pola_b,
            code
        )
        if new_code != code:
            was_fixed = True
            code = new_code

        return code, was_fixed
    except Exception:
        return code, False

def _dedupe_spdx_pragma_duplicates(blocks):
    seen_spdx = False
    seen_pragma = False
    cleaned = []
    for code in blocks:
        lines = code.split("\n")
        new_lines = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("// SPDX-License-Identifier"):
                if seen_spdx:
                    continue
                seen_spdx = True
            elif stripped.startswith("pragma solidity"):
                if seen_pragma:
                    continue
                seen_pragma = True
            new_lines.append(line)
        cleaned.append("\n".join(new_lines))
    return cleaned

def _find_unguarded_mock_functions(test_dir):
    all_handler_bodies = []
    all_sol_files = sorted(glob.glob(os.path.join(test_dir, "*.sol")))
    for fpath in all_sol_files:
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                content_f = f.read()
        except Exception:
            continue
        for m in re.finditer(r"function\s+handler_\w+\s*\([^)]*\)[^{]*\{", content_f):
            brace_start = m.end() - 1
            depth = 0
            i = brace_start
            body_end = None
            while i < len(content_f):
                ch = content_f[i]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        body_end = i
                        break
                i += 1
            if body_end is not None:
                all_handler_bodies.append(content_f[brace_start:body_end])
    combined_handler_text = chr(10).join(all_handler_bodies)

    warnings_found = []
    for fpath in all_sol_files:
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                content_f = f.read()
        except Exception:
            continue
        for cm in re.finditer(r"contract\s+(Mock\w*)\b[^{]*\{", content_f):
            contract_name = cm.group(1)
            c_brace_start = cm.end() - 1
            depth = 0
            i = c_brace_start
            c_body_end = None
            while i < len(content_f):
                ch = content_f[i]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        c_body_end = i
                        break
                i += 1
            if c_body_end is None:
                continue
            contract_body = content_f[c_brace_start:c_body_end]
            for fm in re.finditer(r"function\s+(\w+)\s*\([^)]*\)\s*(external|public)\b([^{]*)\{", contract_body):
                fname, _visibility, modifiers = fm.group(1), fm.group(2), fm.group(3)
                if "view" in modifiers or "pure" in modifiers:
                    continue
                called_in_handler = bool(re.search(r"\." + re.escape(fname) + r"\s*\(", combined_handler_text))
                if not called_in_handler:
                    warnings_found.append((contract_name, fname))
    return warnings_found

def _check_missing_target_contract(test_dir):
    all_sol_files = sorted(glob.glob(os.path.join(test_dir, "*.sol")))
    for fpath in all_sol_files:
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                content_f = f.read()
        except Exception:
            continue
        if re.search(r"\btargetContract\s*\(", content_f):
            return False
    return True

def check_duplicate_functions(sol_path: str) -> list:
    with open(sol_path, "r", encoding="utf-8") as f:
        content = f.read()
    pattern = _re_dupcheck.compile(r'^\s*function\s+(\w+)\s*\(([^)]*)\)', _re_dupcheck.MULTILINE)
    seen = {}
    duplicates = []
    for match in pattern.finditer(content):
        name = match.group(1)
        params = match.group(2)
        param_types = _re_dupcheck.findall(r'(\w+(?:\[\])?)\s+\w+', params)
        signature = f"{name}({','.join(param_types)})"
        line_no = content[:match.start()].count("\n") + 1
        if signature in seen:
            duplicates.append((signature, seen[signature], line_no))
        else:
            seen[signature] = line_no
    return duplicates

def _detect_special_components(code: str) -> str:
    if not code:
        return ""
    hits = []
    proxy_kw = ["delegatecall", "Initializable", "UUPSUpgradeable",
                "TransparentUpgradeableProxy", "_getImplementation", "upgradeTo("]
    bridge_kw = ["bridge", "crossChain", "CCIP", "LayerZero", "relayer", "L1Sender", "L2Sender"]
    gov_kw = ["propose(", "quorum", "Governor", "votingPeriod", "castVote"]
    code_lower = code.lower()
    found_proxy = [k for k in proxy_kw if k.lower() in code_lower]
    found_bridge = [k for k in bridge_kw if k.lower() in code_lower]
    found_gov = [k for k in gov_kw if k.lower() in code_lower]
    if found_proxy:
        hits.append("proxy/upgradeable (found: " + ", ".join(found_proxy[:3]) + ")")
    if found_bridge:
        hits.append("cross-chain/bridge (found: " + ", ".join(found_bridge[:3]) + ")")
    if found_gov:
        hits.append("governance module (found: " + ", ".join(found_gov[:3]) + ")")
    if not hits:
        return ("\U0001F50E Auto-detect from code: no sign of special "
                 "components (not a deep analysis, still confirm manually).\n\n")
    return ("\U0001F50E Auto-detect from code (not a deep analysis, still "
             "confirm manually): possibly present: " + "; ".join(hits) + ".\n\n")

def _diagnose_compile_error(fail_detail):
    fd = (fail_detail or "").lower()
    if "expected identifier but got '('" in fd or "(2314)" in fd:
        return ("Possibly a named import of a struct/enum nested inside "
                "another contract (must be ContractName.StructName, not "
                "imported directly from the file) - check the import lines at the top of the file.")
    return ""

def _extract_contract_name_from_code(code):
    m = re.search(r"\bcontract\s+(\w+)\s+is\b", code)
    if m:
        return m.group(1)
    m = re.search(r"\bcontract\s+(\w+)\b", code)
    return m.group(1) if m else None

def _extract_solidity_from_draft_md(md_text):
    match = re.search(r'```solidity\s*\n(.*?)```', md_text, re.DOTALL)
    if not match:
        return None
    return match.group(1).strip() + "\n"

def _sanitize_code_prefix(text):
    if not text:
        return text, False
    lines = text.split("\n")
    stripped_any = False
    while lines:
        first = lines[0].strip()
        if not first:
            lines.pop(0)
            continue
        if re.fullmatch(r"[A-Za-z][A-Za-z.\s]{0,40}:", first):
            lines.pop(0)
            stripped_any = True
            continue
        break
    return "\n".join(lines), stripped_any

def _check_poc_markdown_contamination(code: str):
    warnings = []
    if "```" in code:
        warnings.append("Contains markdown code fences (```) - the code must be pure Solidity without wrappers.")
    stripped = code.lstrip()
    if stripped.startswith("#"):
        warnings.append("The first line starts with '#' (markdown heading) - send a version without headings or prose.")
    spdx_count = code.count("SPDX-License-Identifier")
    pragma_count = code.count("pragma solidity")
    if spdx_count > 1:
        warnings.append(f"Found {spdx_count}x SPDX-License-Identifier - looks like a merged file that was not cleaned.")
    if pragma_count > 1:
        warnings.append(f"Found {pragma_count}x pragma solidity - looks like a merged file that was not cleaned.")
    return warnings
