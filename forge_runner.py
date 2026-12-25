import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
import logging

logger = logging.getLogger(__name__)

FOUNDRY_DIR = _paths.FOUNDRY_DIR

def _is_revert_in_scope(test_dir, test_func_name, fail_msg):
    try:
        body = None
        for fname in os.listdir(test_dir):
            if not fname.endswith(".sol"):
                continue
            with open(os.path.join(test_dir, fname), "r", encoding="utf-8", errors="ignore") as f:
                src = f.read()
            m = re.search(
                r"function\s+" + re.escape(test_func_name) + r"\s*\([^)]*\)[^{]*\{(.*?)\n    \}",
                src, re.DOTALL,
            )
            if m:
                body = m.group(1)
                break
        if body is None:
            return True

        expect_match = re.search(r"vm\.expectRevert\s*\(", body)
        if not expect_match:
            return True

        before_expect = body[: expect_match.start()]
        called_funcs = set(re.findall(r"\.(\w+)\s*\(", before_expect))
        precondition_calls = called_funcs

        fail_prefix = fail_msg.split(":")[0].strip()[:40]
        escaped = re.escape(fail_prefix)

        src_dir = os.path.join(FOUNDRY_DIR, "src")
        for fname in os.listdir(src_dir):
            if not fname.endswith(".sol"):
                continue
            with open(os.path.join(src_dir, fname), "r", encoding="utf-8", errors="ignore") as f:
                src = f.read()
            for func_match in re.finditer(r"function\s+(\w+)\s*\([^)]*\)[^{]*\{(.*?)\n    \}", src, re.DOTALL):
                fname_src, fbody = func_match.group(1), func_match.group(2)
                if re.search(r"require\s*\([^;]*" + escaped, fbody):
                    if fname_src in precondition_calls:
                        return False
        return True
    except Exception:
        logger.exception("Failed to run _is_revert_in_scope, falling back to in-scope")
        return True

_K1E_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

_K1E_HEAD = re.compile(r"^(Error|ParserError|DeclarationError|TypeError|SyntaxError|CompilerError)\b")

_K1E_STOP = re.compile(r"^(Warning|Compiling|Ran |Suite result)")

def k1e_extract_compile_detail(output, limit=3000, max_blocks=6, block_cap=700):
    try:
        text = _K1E_ANSI.sub("", output or "")
        blocks, cur = [], None
        for ln in text.splitlines():
            if _K1E_HEAD.match(ln):
                if cur is not None:
                    blocks.append(cur)
                cur = [ln]
            elif cur is not None:
                if ln.strip() == "" or _K1E_STOP.match(ln):
                    blocks.append(cur)
                    cur = None
                else:
                    cur.append(ln)
        if cur is not None:
            blocks.append(cur)
        real = []
        for b in blocks:
            s = "\n".join(b).strip()
            if re.fullmatch(r"Error:\s*Compiler run failed:?", s):
                continue
            real.append(s[:block_cap])
        if not real:
            return None
        out = "\n\n".join(real[:max_blocks])
        if len(real) > max_blocks:
            out += "\n\n(+" + str(len(real) - max_blocks) + " more errors, see the full output)"
        return out[:limit]
    except Exception:
        return None

def classify_forge_output(output, audit_id):
    if "Compiler run failed" in output or re.search(r"^Error \(", output, re.MULTILINE):
        m = re.search(r"(Error(?:\s*\(\d+\))?:.*)", output)
        detail = m.group(1).strip() if m else "Compiler error detected, see the full output."
        _k1e_d = k1e_extract_compile_detail(output)
        if _k1e_d:
            detail = _k1e_d
        return "COMPILE_ERROR", detail
    if "Unable to resolve imports" in output and "Ran " not in output:
        m = re.search(r"(Unable to resolve imports:.*?)(?:\n\n|\Z)", output, re.DOTALL)
        detail = m.group(1).strip() if m else "Imports could not be resolved, see the full output."
        return "COMPILE_ERROR", detail
    if "No tests found in project!" in output:
        return "COMPILE_ERROR", ("No tests found in project! - the main test file was probably "
                                   "not compiled or copied, even though the compiler run was successful "
                                   "for other files. Check foundry_runner/test/ that a *.t.sol file "
                                   "containing 'is Test' really exists.")

    fail_msgs = re.findall(r"\[FAIL: ([^\]]*)\]", output)
    if not fail_msgs:
        return "PASSED", ""

    fail_msg = fail_msgs[0]
    fail_func_match = re.search(r"\[FAIL: [^\]]*\]\s*(test_\w+)", output)
    fail_func_name = fail_func_match.group(1) if fail_func_match else None
    test_dir = os.path.join(FOUNDRY_DIR, "test")
    assertion_found = False
    if fail_msg.strip().lower().startswith("assertion failed"):
        assertion_found = True
    else:
        try:
            escaped = re.escape(fail_msg.split(":")[0].strip()[:20])
            for fname in os.listdir(test_dir):
                if not fname.endswith(".sol"):
                    continue
                with open(os.path.join(test_dir, fname), "r", encoding="utf-8", errors="ignore") as f:
                    src = f.read()
                search_target = src
                if fail_func_name:
                    m = re.search(
                        r"function\s+" + re.escape(fail_func_name) + r"\s*\([^)]*\)[^{]*\{(.*?)\n    \}",
                        src, re.DOTALL,
                    )
                    if m:
                        search_target = m.group(1)
                if re.search(r"assert\w*\s*\([^;]*" + escaped, search_target):
                    assertion_found = True
                    break
        except Exception:
            pass

    if assertion_found:
        return "ASSERTION_FAILED", fail_msg

    src_dir = os.path.join(FOUNDRY_DIR, "src")
    blocked_by_fix = False
    try:
        for fname in os.listdir(src_dir):
            if not fname.endswith(".sol"):
                continue
            with open(os.path.join(src_dir, fname), "r", encoding="utf-8", errors="ignore") as f:
                src = f.read()
            escaped = re.escape(fail_msg.split(":")[0].strip()[:40])
            if re.search(r"require\s*\([^;]*" + escaped, src):
                blocked_by_fix = True
                break
    except Exception:
        pass
    if blocked_by_fix:
        if fail_func_name and not _is_revert_in_scope(test_dir, fail_func_name, fail_msg):
            return "SETUP_REVERT_MISMATCH", (
                fail_msg + " -- WARNING: this revert probably happened OUTSIDE the "
                "intended vm.expectRevert() scope (e.g. a failure in a precondition "
                "such as propose()/vote() before the expectRevert line). This is NOT valid "
                "evidence that the fix works. You MUST check the test by hand before concluding."
            )
        return "BLOCKED_BY_FIX", fail_msg
    return "UNEXPECTED_REVERT", fail_msg

def _format_forge_status(res):
    category = res.get("category", "")
    detail = res.get("fail_detail", "")
    if res["ok"]:
        return "✅ PASSED", "All tests passed."
    if category == "COMPILE_ERROR":
        return "❌ COMPILE ERROR", f"The code failed to compile (not a test failure).\nDetail: {detail}"
    if category == "ASSERTION_FAILED":
        return "❌ TEST FAILED (assertion)", f"The attack scenario ran fully, but the final result did not match expectations.\nAssertion message: {detail}"
    if category == "UNEXPECTED_REVERT":
        return "⚠️ TEST FAILED (unexpected revert)", f"The scenario STOPPED midway (not at an assertion) -- the PoC needs fixing; there is no evidence yet whether the finding is valid.\nRevert message: {detail}"
    if category == "BLOCKED_BY_FIX":
        return "✅  BLOCKED BY FIX", f"The attack scenario stopped because the contract protection (require) worked -- this is VALID EVIDENCE that the fix blocks the exploit, not a broken PoC.\nRequire message: {detail}"
    return "❌ FAIL", f"Detail: {detail}"
