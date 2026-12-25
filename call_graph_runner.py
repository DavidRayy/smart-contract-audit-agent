
import paths as _paths
import os
import re
import glob
import shutil
import subprocess
import tempfile

SLITHER_BIN = _paths.SLITHER_BIN
TIMEOUT_SECONDS = 60

_TOOLS_BIN_DIR = os.path.dirname(SLITHER_BIN)

OZ_CONTRACTS_DIR = _paths.os.path.join(_paths.FOUNDRY_DIR, "lib/openzeppelin-contracts/contracts/")
OZ_REMAP = "@openzeppelin/contracts/=" + OZ_CONTRACTS_DIR


def _write_temp_contract(code: str, tmpdir: str) -> str:
    filepath = os.path.join(tmpdir, "Contract.sol")
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(code)
    return filepath


_EDGE_RE = re.compile(r'"([^"]+)"\s*->\s*"([^"]+)"')
_CLUSTER_RE = re.compile(r'subgraph cluster_(\d+)_([^\s{]+)\s*\{')
MAX_SUMMARY_CHARS = 6000


def _psd_contracts(code: str) -> list:
    return re.findall(r"^\s*(?:abstract\s+)?contract\s+(\w+)", code, re.M)


def _pick_dot(dot_files: list) -> str:
    for f in sorted(dot_files):
        if f.endswith(".all_contracts.call-graph.dot"):
            return f
    return sorted(dot_files)[0]


def _parse_dot_to_summary(dot_content: str, psd_contracts=None) -> str:
    edges = _EDGE_RE.findall(dot_content)
    if not edges:
        return "Call graph: no function call relations found (the contract may have no external calls, or is too simple)."

    ids = dict(_CLUSTER_RE.findall(dot_content))
    psd = set(psd_contracts or []) or set(ids.values())

    def _split(raw):
        m = re.match(r"^(\d+)_(.*)$", raw, re.S)
        if m and m.group(1) in ids:
            return ids[m.group(1)], m.group(2)
        return None, raw

    cross, internal, builtin = {}, {}, {}
    n_lib = 0
    for a, b in edges:
        ca, fa = _split(a)
        cb, fb = _split(b)
        if ca is None or ca not in psd:
            n_lib += 1
            continue
        caller = f"{ca}.{fa}"
        if cb is None:
            tag = re.sub(r"\(.*\)$", "", fb)
            lst = builtin.setdefault(caller, [])
        elif cb == ca:
            tag = f"{cb}.{fb}"
            lst = internal.setdefault(caller, [])
        else:
            tag = f"{cb}.{fb}"
            lst = cross.setdefault(caller, [])
        if tag not in lst:
            lst.append(tag)

    lines = [
        f"Call graph (Slither all_contracts): {len(edges)} edge total, "
        f"{len(edges) - n_lib} from project contracts, {n_lib} internal OZ library edges not expanded."
    ]
    for title, grp in (
        ("[A] CROSS-CONTRACT calls from project contracts:", cross),
        ("[B] INTERNAL calls within project contracts:", internal),
        ("[C] Builtin/require/revert/assembly per project function:", builtin),
    ):
        lines.append(title)
        if not grp:
            lines.append("- (none)")
        for caller, callees in sorted(grp.items()):
            lines.append(f"- {caller} calls: {', '.join(sorted(callees))}")

    out = "\n".join(lines)
    if len(out) > MAX_SUMMARY_CHARS:
        out = out[:MAX_SUMMARY_CHARS] + "\n[TRUNCATED]"
    return out


def run_call_graph(code: str) -> dict:
    tmpdir = tempfile.mkdtemp(prefix="hermes_callgraph_")
    try:
        contract_path = _write_temp_contract(code, tmpdir)

        try:
            _env = os.environ.copy()
            _env["PATH"] = _TOOLS_BIN_DIR + os.pathsep + _env.get("PATH", "")
            result = subprocess.run(
                [SLITHER_BIN, contract_path, "--solc-remaps", OZ_REMAP, "--print", "call-graph"],
                cwd=tmpdir,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
                env=_env,
            )
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "summary": "CALL GRAPH FAILED TO RUN: timeout after "
                            f"{TIMEOUT_SECONDS} seconds — confidence lowered",
                "raw_output": "",
                "error": "timeout",
            }
        except FileNotFoundError:
            return {
                "success": False,
                "summary": "CALL GRAPH FAILED TO RUN: Slither binary not "
                            "found — confidence lowered",
                "raw_output": "",
                "error": "slither_not_found",
            }

        dot_files = glob.glob(os.path.join(tmpdir, "*.dot"))

        if not dot_files:
            stderr_clean = (result.stderr or "")[:200]
            return {
                "success": False,
                "summary": "CALL GRAPH FAILED TO RUN: no .dot file was "
                            f"produced — confidence lowered. Detail: {stderr_clean}",
                "raw_output": result.stderr or "",
                "error": "no_dot_file",
            }

        with open(_pick_dot(dot_files), "r", encoding="utf-8") as f:
            dot_content = f.read()

        summary = _parse_dot_to_summary(dot_content, _psd_contracts(code))

        return {
            "success": True,
            "summary": summary,
            "raw_output": dot_content,
            "error": None,
        }

    except Exception as exc:
        return {
            "success": False,
            "summary": f"CALL GRAPH FAILED TO RUN: {exc} — confidence lowered",
            "raw_output": "",
            "error": str(exc),
        }

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def run(code: str, audit_id: str) -> str:
    result = run_call_graph(code)
    return result["summary"]
