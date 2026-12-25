
import os
import json
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class FieldKind(Enum):
    AUTO = "auto"
    AUTO_CONFIRM = "auto_confirm"
    MANUAL_REQUIRED = "manual_required"
    MANUAL_OPTIONAL = "manual_optional"


@dataclass
class FieldSpec:
    name: str
    kind: FieldKind
    prompt_text: str = ""
    presets: list = field(default_factory=list)
    default: str = ""


COMMON_2A = {
    "MODE": FieldSpec("MODE", FieldKind.AUTO),
    "KLIEN_SUMBER": FieldSpec("KLIEN_SUMBER", FieldKind.AUTO_CONFIRM,
        default="my own code"),
    "VERSI_COMMIT": FieldSpec("VERSI_COMMIT", FieldKind.AUTO,
        default="NOT SPECIFIED"),
    "UKURAN_KODE": FieldSpec("UKURAN_KODE", FieldKind.AUTO),
    "TARGET_CHAIN": FieldSpec("TARGET_CHAIN", FieldKind.AUTO_CONFIRM,
        default="Ethereum mainnet"),
    "KOMPONEN_KHUSUS": FieldSpec("KOMPONEN_KHUSUS", FieldKind.MANUAL_REQUIRED,
        prompt_text="Any special components? (proxy/upgradeable, cross-chain/bridge, "
                     "governance module). Type 'none' if there is none.",
        presets=["none", "proxy/upgradeable", "cross-chain/bridge", "governance module"]),
    "MODEL_AI": FieldSpec("MODEL_AI", FieldKind.AUTO, default="Kimi K2.6"),
    "PRE_AUDIT_SUMMARY": FieldSpec("PRE_AUDIT_SUMMARY", FieldKind.AUTO,
        default="not run yet"),
    "ADERYN_SUMMARY": FieldSpec("ADERYN_SUMMARY", FieldKind.AUTO,
        default="not run yet"),
}

MODE_FIELDS_2A = {
    "SCOPE": {
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "KODE": FieldSpec("KODE", FieldKind.AUTO),
        "CALL_GRAPH": FieldSpec("CALL_GRAPH", FieldKind.AUTO_CONFIRM, default="none yet"),
    },
    "INVARIANT-DEFINE": {
        "HASIL_SCOPE": FieldSpec("HASIL_SCOPE", FieldKind.AUTO, default="none yet"),
        "KODE": FieldSpec("KODE", FieldKind.AUTO),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "INVARIANT_DARI_SAYA": FieldSpec("INVARIANT_DARI_SAYA", FieldKind.MANUAL_OPTIONAL,
            prompt_text="Any invariants you have already defined yourself? "
                         "(type 'none' if not yet)"),
    },
    "REVIEW-AUDIT": {
        "KODE": FieldSpec("KODE", FieldKind.AUTO),
        "PETA_SCOPE_CALL_GRAPH": FieldSpec("PETA_SCOPE_CALL_GRAPH", FieldKind.AUTO,
            default="none yet"),
        "INVARIANT_LIST": FieldSpec("INVARIANT_LIST", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_TEST": FieldSpec("HASIL_INVARIANT_TEST", FieldKind.AUTO, default="none yet"),
        "DEFIHACKLABS_REFERENCE": FieldSpec("DEFIHACKLABS_REFERENCE", FieldKind.AUTO_CONFIRM,
            default="not run yet"),
        "FUZZ_RESULT": FieldSpec("FUZZ_RESULT", FieldKind.AUTO_CONFIRM,
            default="not run yet"),
        "INVARIANT_RUN_RESULT": FieldSpec("INVARIANT_RUN_RESULT", FieldKind.AUTO, default="none yet"),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "HASIL_GOV_SCOPE": FieldSpec("HASIL_GOV_SCOPE", FieldKind.AUTO, default="none yet"),
        "TEMUAN_GOV_AUDIT": FieldSpec("TEMUAN_GOV_AUDIT", FieldKind.AUTO, default="none yet"),
        "TEMUAN_OPSEC_SCOPE": FieldSpec("TEMUAN_OPSEC_SCOPE", FieldKind.AUTO, default="none yet"),
        "TEMUAN_OPSEC_AUDIT": FieldSpec("TEMUAN_OPSEC_AUDIT", FieldKind.AUTO, default="none yet"),
        "FOKUS": FieldSpec("FOKUS", FieldKind.MANUAL_REQUIRED,
            prompt_text="Fokus audit ke mana?",
            presets=["whole contract", "reentrancy", "access control",
                     "business logic", "oracle manipulation"]),
        "SUCCESS_CRITERIA": FieldSpec("SUCCESS_CRITERIA", FieldKind.MANUAL_REQUIRED,
            prompt_text="What are the success criteria for this audit?",
            presets=["no critical finding", "all invariants verified",
                     "all entry points traced"]),
    },
    "INVARIANT-TEST": {
        "KODE": FieldSpec("KODE", FieldKind.AUTO),
        "INVARIANT_LIST": FieldSpec("INVARIANT_LIST", FieldKind.AUTO, default="none yet"),
        "HASIL_SCOPE": FieldSpec("HASIL_SCOPE", FieldKind.AUTO, default="none yet"),
        "FOUNDRY_SETUP": FieldSpec("FOUNDRY_SETUP", FieldKind.AUTO_CONFIRM, default="none yet"),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
    },
    "FP-CHECK": {
        "TEMUAN_YANG_DIUJI": FieldSpec("TEMUAN_YANG_DIUJI", FieldKind.AUTO),
        "SECOND_OPINION": FieldSpec("SECOND_OPINION", FieldKind.AUTO_CONFIRM,
            default="none yet"),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
    },
    "VERIFY": {
        "TEMUAN_YANG_DIVERIFIKASI": FieldSpec("TEMUAN_YANG_DIVERIFIKASI",
            FieldKind.MANUAL_REQUIRED,
            prompt_text="Choose the finding ID to verify (see /list_findings)"),
        "MODEL_VERIFY": FieldSpec("MODEL_VERIFY", FieldKind.AUTO_CONFIRM, default="Kimi K2.6"),
    },
    "DIFF-REVIEW": {
        "BASE_VERSION": FieldSpec("BASE_VERSION", FieldKind.AUTO),
        "DIFF": FieldSpec("DIFF", FieldKind.AUTO),
        "FOKUS": FieldSpec("FOKUS", FieldKind.MANUAL_REQUIRED,
            prompt_text="Fokus diff review?",
            presets=["regression check", "fix validation", "new feature review"]),
    },
    "FIX": {
        "BUG_ID": FieldSpec("BUG_ID", FieldKind.MANUAL_REQUIRED,
            prompt_text="Which bug ID do you want to fix? (see /list_findings)"),
        "ROOT_CAUSE": FieldSpec("ROOT_CAUSE", FieldKind.AUTO),
        "CURRENT_CODE": FieldSpec("CURRENT_CODE", FieldKind.AUTO),
        "HASIL_SCOPE": FieldSpec("HASIL_SCOPE", FieldKind.AUTO, default="none yet"),
        "HASIL_VERIFY": FieldSpec("HASIL_VERIFY", FieldKind.AUTO, default="none yet"),
        "HASIL_RUN_FUZZ": FieldSpec("HASIL_RUN_FUZZ", FieldKind.AUTO, default="none yet"),
        "HASIL_FP_CHECK": FieldSpec("HASIL_FP_CHECK", FieldKind.AUTO, default="none yet"),
        "HASIL_POC_RESULT": FieldSpec("HASIL_POC_RESULT", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_DEFINE": FieldSpec("HASIL_INVARIANT_DEFINE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_TEST": FieldSpec("HASIL_INVARIANT_TEST", FieldKind.AUTO, default="none yet"),
        "HASIL_GOV_SCOPE": FieldSpec("HASIL_GOV_SCOPE", FieldKind.AUTO, default="none yet"),
        "TEMUAN_GOV_AUDIT": FieldSpec("TEMUAN_GOV_AUDIT", FieldKind.AUTO, default="none yet"),
        "TEMUAN_OPSEC_SCOPE": FieldSpec("TEMUAN_OPSEC_SCOPE", FieldKind.AUTO, default="none yet"),
        "TEMUAN_OPSEC_AUDIT": FieldSpec("TEMUAN_OPSEC_AUDIT", FieldKind.AUTO, default="none yet"),
        "PREFERENSI_FIX": FieldSpec("PREFERENSI_FIX", FieldKind.MANUAL_REQUIRED,
            prompt_text="Preferensi fix?",
            presets=["minimal change", "redesign", "your call"]),
    },
    "INVARIANT-VERIFY": {
        "INVARIANT_TEST_SEBELUMNYA": FieldSpec("INVARIANT_TEST_SEBELUMNYA", FieldKind.AUTO),
        "FIX_YANG_SUDAH_DIAPLIKASIKAN": FieldSpec("FIX_YANG_SUDAH_DIAPLIKASIKAN", FieldKind.AUTO),
        "SEMUA_KONTEKS_PRA_FIX": FieldSpec("SEMUA_KONTEKS_PRA_FIX", FieldKind.AUTO, default="none yet"),
    },
    "MONITOR": {
        "STATUS": FieldSpec("STATUS", FieldKind.MANUAL_REQUIRED,
            prompt_text="Current protocol status?",
            presets=["before deploy", "deployed", "about to upgrade"]),
        "TEMUAN_FINAL": FieldSpec("TEMUAN_FINAL", FieldKind.AUTO),
        "TEMPLATE_B_SUDAH_DIJALANKAN": FieldSpec("TEMPLATE_B_SUDAH_DIJALANKAN", FieldKind.AUTO,
            default="no"),
    },
    "CLIENT-REPORT": {
        "SEMUA_TEMUAN_FINAL": FieldSpec("SEMUA_TEMUAN_FINAL", FieldKind.AUTO),
        "STATUS_STATIC_ANALYSIS": FieldSpec("STATUS_STATIC_ANALYSIS", FieldKind.AUTO,
            default="not run yet"),
        "STATUS_INVARIANT_TEST": FieldSpec("STATUS_INVARIANT_TEST", FieldKind.AUTO,
            default="no"),
        "TEMPLATE_B": FieldSpec("TEMPLATE_B", FieldKind.AUTO, default="not relevant"),
        "STATE_FINDINGS_LIST": FieldSpec("STATE_FINDINGS_LIST", FieldKind.AUTO),
        "STATE_SEVERITY_BREAKDOWN": FieldSpec("STATE_SEVERITY_BREAKDOWN", FieldKind.AUTO),
        "STATE_INVARIANTS_LIST": FieldSpec("STATE_INVARIANTS_LIST", FieldKind.AUTO),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "TUJUAN_LAPORAN": FieldSpec("TUJUAN_LAPORAN", FieldKind.MANUAL_REQUIRED,
            prompt_text="What is this report for?",
            presets=["real client", "portfolio", "internal record"]),
        "TARGET_AUDIENS": FieldSpec("TARGET_AUDIENS", FieldKind.MANUAL_REQUIRED,
            prompt_text="Who is the target audience of the report?",
            presets=["technical only", "mixed technical/non-technical", "investor-board"]),
    },
    "BOUNTY-SUBMIT": {
        "SEMUA_TEMUAN_FINAL": FieldSpec("SEMUA_TEMUAN_FINAL", FieldKind.AUTO),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "PLATFORM": FieldSpec("PLATFORM", FieldKind.MANUAL_REQUIRED,
            prompt_text="Platform submit ke mana?",
            presets=["Immunefi", "Sherlock", "Code4rena", "Cantina", "generic"]),
        "TEMUAN": FieldSpec("TEMUAN", FieldKind.MANUAL_REQUIRED,
            prompt_text="Which finding ID do you want to submit? (must have passed VERIFY)"),
        "POC_SUDAH_DIEKSEKUSI": FieldSpec("POC_SUDAH_DIEKSEKUSI", FieldKind.MANUAL_REQUIRED,
            prompt_text="Has the PoC been executed? If not, it MUST be executed "
                         "before continuing. Answer: 'yes, result: ...' or 'not yet'"),
    },
    "GENERATE": {
        "REQUIREMENT": FieldSpec("REQUIREMENT", FieldKind.AUTO_CONFIRM,
            prompt_text="What are the requirements for the code to generate?",
            default="NO REQUIREMENT SAVED"),
    },
}

COMMON_2B = {
    "MODE": FieldSpec("MODE", FieldKind.AUTO),
    "PROTOKOL": FieldSpec("PROTOKOL", FieldKind.AUTO_CONFIRM),
    "TVL_TREASURY": FieldSpec("TVL_TREASURY", FieldKind.AUTO_CONFIRM, default="unknown"),
    "TOKEN_GOVERNANCE": FieldSpec("TOKEN_GOVERNANCE", FieldKind.AUTO_CONFIRM),
    "MODEL": FieldSpec("MODEL", FieldKind.AUTO, default="Kimi K2.6"),
    "TEMPLATE_A_SUDAH_DIJALANKAN": FieldSpec("TEMPLATE_A_SUDAH_DIJALANKAN", FieldKind.AUTO,
        default="no"),
    "TRIGGER_TEMPLATE_B": FieldSpec("TRIGGER_TEMPLATE_B", FieldKind.MANUAL_REQUIRED,
        prompt_text="Which Template B trigger? (governance module / large TVL / "
                     "multisig-KMS / bridge / explicitly requested)",
        presets=["governance module", "large TVL", "multisig-KMS", "bridge", "explicitly requested"]),
    "PRE_AUDIT_SUMMARY": FieldSpec("PRE_AUDIT_SUMMARY", FieldKind.AUTO,
        default="not run yet"),
    "ADERYN_SUMMARY": FieldSpec("ADERYN_SUMMARY", FieldKind.AUTO,
        default="not run yet"),
}

MODE_FIELDS_2B = {
    "GOV-SCOPE": {
        "HASIL_SCOPE": FieldSpec("HASIL_SCOPE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_DEFINE": FieldSpec("HASIL_INVARIANT_DEFINE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_TEST": FieldSpec("HASIL_INVARIANT_TEST", FieldKind.AUTO, default="none yet"),
        "HASIL_RUN_FUZZ": FieldSpec("HASIL_RUN_FUZZ", FieldKind.AUTO, default="none yet"),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "STRUKTUR_GOVERNANCE": FieldSpec("STRUKTUR_GOVERNANCE", FieldKind.AUTO_CONFIRM,
            default="Sesuai konteks HASIL_SCOPE di atas",
            prompt_text="Does the governance structure (quorum, timelock, voting power source) match the context above? (Type YES or correct it)"),
        "TREASURY_ASET_GOVERNABLE": FieldSpec("TREASURY_ASET_GOVERNABLE", FieldKind.AUTO_CONFIRM,
            default="Sesuai konteks HASIL_SCOPE di atas",
            prompt_text="Do the assets controllable via governance match the context above? (Type YES or correct it)"),
        "EXECUTION_RESISTANCE": FieldSpec("EXECUTION_RESISTANCE", FieldKind.AUTO_CONFIRM,
            default="Sesuai konteks HASIL_SCOPE di atas",
            prompt_text="Does the Security Council / emergency veto / guardian match the context above? (Type YES or correct it)"),
    },
    "GOV-AUDIT": {
        "HASIL_SCOPE": FieldSpec("HASIL_SCOPE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_DEFINE": FieldSpec("HASIL_INVARIANT_DEFINE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_TEST": FieldSpec("HASIL_INVARIANT_TEST", FieldKind.AUTO, default="none yet"),
        "HASIL_RUN_FUZZ": FieldSpec("HASIL_RUN_FUZZ", FieldKind.AUTO, default="none yet"),
        "HASIL_GOV_SCOPE": FieldSpec("HASIL_GOV_SCOPE", FieldKind.AUTO, default="none yet"),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "GOV_MARKET_DATA_INPUT": FieldSpec("GOV_MARKET_DATA_INPUT", FieldKind.MANUAL_REQUIRED,
            prompt_text="Market data is REQUIRED (once per audit, reused in later "
                         "runs). Format: HARGA_TOKEN=0.5, MARKET_CAP=1000000, TVL=500000, "
                         "LIQUIDITY_DEPTH=200000, SLIPPAGE_ESTIMATE=5%, QUORUM=4%, TIMELOCK=48h, "
                         "VOTER_PARTICIPATION=10%, TOTAL_SUPPLY=10000000, TREASURY_VALUE=2000000\n"
                         "(one line, comma-separated, all 10 items are required)"),
        "HARGA_TOKEN": FieldSpec("HARGA_TOKEN", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "MARKET_CAP": FieldSpec("MARKET_CAP", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "TVL": FieldSpec("TVL", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "LIQUIDITY_DEPTH": FieldSpec("LIQUIDITY_DEPTH", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "SLIPPAGE_ESTIMATE": FieldSpec("SLIPPAGE_ESTIMATE", FieldKind.AUTO_CONFIRM, default="20% (asumsi)"),
        "QUORUM": FieldSpec("QUORUM", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "TIMELOCK": FieldSpec("TIMELOCK", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "VOTER_PARTICIPATION": FieldSpec("VOTER_PARTICIPATION", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "TOTAL_SUPPLY": FieldSpec("TOTAL_SUPPLY", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "TREASURY_VALUE": FieldSpec("TREASURY_VALUE", FieldKind.AUTO_CONFIRM, default="ESTIMASI"),
        "TRIGGER_TEMPLATE_B": FieldSpec("TRIGGER_TEMPLATE_B", FieldKind.MANUAL_REQUIRED,
            prompt_text="Does the Template B trigger match the context above? (Type YES or correct it)"),
        "FLASH_LOAN_FEASIBILITY": FieldSpec("FLASH_LOAN_FEASIBILITY", FieldKind.MANUAL_REQUIRED,
            prompt_text="How is voting power obtained? State: balance-weighted or one address one vote; snapshot or no snapshot; can it be obtained instantly or not. If you don't know, type unknown."),
    },
    "OPSEC-SCOPE": {
        "HASIL_SCOPE": FieldSpec("HASIL_SCOPE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_DEFINE": FieldSpec("HASIL_INVARIANT_DEFINE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_TEST": FieldSpec("HASIL_INVARIANT_TEST", FieldKind.AUTO, default="none yet"),
        "HASIL_RUN_FUZZ": FieldSpec("HASIL_RUN_FUZZ", FieldKind.AUTO, default="none yet"),
        "HASIL_GOV_SCOPE": FieldSpec("HASIL_GOV_SCOPE", FieldKind.AUTO, default="none yet"),
        "TEMUAN_GOV_AUDIT": FieldSpec("TEMUAN_GOV_AUDIT", FieldKind.AUTO, default="none yet"),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "INFRASTRUKTUR_OFF_CHAIN": FieldSpec("INFRASTRUKTUR_OFF_CHAIN", FieldKind.MANUAL_REQUIRED,
            prompt_text="Infrastruktur off-chain (RPC, cloud provider, bridge relayer, oracle)?"),
        "MULTISIG_CONFIG": FieldSpec("MULTISIG_CONFIG", FieldKind.MANUAL_REQUIRED,
            prompt_text="Konfigurasi multisig (m-of-n, threshold, signer independence)?"),
        "FRONTEND_DNS": FieldSpec("FRONTEND_DNS", FieldKind.MANUAL_OPTIONAL,
            prompt_text="DNSSEC, registry lock, CSP? (type 'unknown' if you don't know)"),
    },
    "OPSEC-AUDIT": {
        "HASIL_SCOPE": FieldSpec("HASIL_SCOPE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_DEFINE": FieldSpec("HASIL_INVARIANT_DEFINE", FieldKind.AUTO, default="none yet"),
        "HASIL_INVARIANT_TEST": FieldSpec("HASIL_INVARIANT_TEST", FieldKind.AUTO, default="none yet"),
        "HASIL_RUN_FUZZ": FieldSpec("HASIL_RUN_FUZZ", FieldKind.AUTO, default="none yet"),
        "HASIL_GOV_SCOPE": FieldSpec("HASIL_GOV_SCOPE", FieldKind.AUTO, default="none yet"),
        "TEMUAN_GOV_AUDIT": FieldSpec("TEMUAN_GOV_AUDIT", FieldKind.AUTO, default="none yet"),
        "TEMUAN_OPSEC_SCOPE": FieldSpec("TEMUAN_OPSEC_SCOPE", FieldKind.AUTO, default="none yet"),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "JAWABAN_5_PERTANYAAN_OPSEC": FieldSpec("JAWABAN_5_PERTANYAAN_OPSEC",
            FieldKind.MANUAL_REQUIRED,
            prompt_text="Answer 5 opsec questions (signer count/threshold, signer independence, "
                         "hardware/hot wallet, KMS access, out-of-band confirmation). "
                         "If you don't know or prefer not to answer, type 'UNVERIFIED' -> "
                         "the worst case will be assumed."),
        "ADMIN_FUNCTION_INVENTORY": FieldSpec("ADMIN_FUNCTION_INVENTORY", FieldKind.MANUAL_OPTIONAL,
            prompt_text="List of admin functions + max damage class? (optional)"),
        "MATURITY_LEVEL": FieldSpec("MATURITY_LEVEL", FieldKind.MANUAL_OPTIONAL,
            prompt_text="Maturity level (1-4) if already assessed? (optional)",
            presets=["Level 1", "Level 2", "Level 3", "Level 4", "not assessed yet"]),
    },
    "COMBINED-REPORT": {
        "TEMUAN_TEMPLATE_A": FieldSpec("TEMUAN_TEMPLATE_A", FieldKind.AUTO, default="none yet"),
        "TEMUAN_GOV_AUDIT": FieldSpec("TEMUAN_GOV_AUDIT", FieldKind.AUTO),
        "TEMUAN_OPSEC_AUDIT": FieldSpec("TEMUAN_OPSEC_AUDIT", FieldKind.AUTO),
        "MATURITY_LEVEL": FieldSpec("MATURITY_LEVEL", FieldKind.AUTO, default="not assessed yet"),
        "MANUAL_TOOLS": FieldSpec("MANUAL_TOOLS", FieldKind.AUTO, default="none yet"),
        "UNTUK_DIRUJUK_CLIENT_REPORT": FieldSpec("UNTUK_DIRUJUK_CLIENT_REPORT",
            FieldKind.MANUAL_REQUIRED,
            prompt_text="Referenced in CLIENT-REPORT Template A, or sent separately to the client?",
            presets=["referenced in Template A", "sent separately to client"]),
    },
}

OUTPUT_FIELD = FieldSpec("OUTPUT", FieldKind.MANUAL_REQUIRED,
    prompt_text="Desired output?",
    presets=["code only", "code + explanation", "full report",
             "PoC Foundry executable", "invariant test code"])


class SessionState(Enum):
    DRAFT = "DRAFT"
    COLLECTING = "COLLECTING"
    AWAITING_BATCH_CONFIRM = "AWAITING_BATCH_CONFIRM"
    READY = "READY"
    SENT = "SENT"


@dataclass
class HermesSession:
    audit_id: str
    mode: str
    template: str = "2A"
    storage_path: str = "audits"
    values: dict = field(default_factory=dict)
    state: SessionState = SessionState.DRAFT
    _log: list = field(default_factory=list)
    _empty_log: list = field(default_factory=list)
    _check_hook: object = None

    def _spec_for_mode(self) -> dict:
        if self.template == "2A":
            spec = dict(COMMON_2A)
            spec.update(MODE_FIELDS_2A.get(self.mode, {}))
            spec["OUTPUT"] = OUTPUT_FIELD
        else:
            spec = dict(COMMON_2B)
            spec.update(MODE_FIELDS_2B.get(self.mode, {}))
        return spec

    def _stage_file(self, stage_name: str) -> str:
        return os.path.join(self.storage_path, self.audit_id, f"{stage_name}.md")

    def _read_stage(self, stage_name: str) -> Optional[str]:
        path = self._stage_file(stage_name)
        if os.path.exists(path):
            with open(path, "r") as f:
                return f.read()
        return None

    def _static_analysis_state(self):
        from static_analysis_state import load_status
        code = self._read_stage("code") or ""
        audit_dir = os.path.join(self.storage_path, self.audit_id)
        return load_status(audit_dir, code)

    def _git_commit(self, repo_path: str) -> str:
        try:
            out = subprocess.run(
                ["git", "-C", repo_path, "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, timeout=5
            )
            return out.stdout.strip() or "NOT SPECIFIED"
        except Exception:
            return "NOT SPECIFIED"

    def autofill_from_storage(self, repo_path: Optional[str] = None):
        spec = self._spec_for_mode()
        for key, fs in spec.items():
            if fs.kind not in (FieldKind.AUTO, FieldKind.AUTO_CONFIRM):
                continue
            value = None
            if key == "MODE":
                value = self.mode
            elif key == "VERSI_COMMIT" and repo_path:
                value = self._git_commit(repo_path)
            elif key == "UKURAN_KODE":
                kode = self._read_stage("code")
                value = f"{len(kode.splitlines())} lines" if kode else "unknown"
            elif key in ("KODE", "CURRENT_CODE"):
                value = self._read_stage("code") or ""
            elif key == "REQUIREMENT":
                value = self._read_stage("code") or ""
            elif key in ("HASIL_SCOPE", "PETA_SCOPE_CALL_GRAPH"):
                value = self._read_stage("scope")
            elif key == "HASIL_INVARIANT_DEFINE":
                value = self._read_stage("invariant_list")
            elif key == "HASIL_INVARIANT_TEST":
                value = self._read_stage("invariant_test")
            elif key == "HASIL_RUN_FUZZ":
                inv_run = self._read_stage("invariant_run_result")
                value = inv_run if inv_run else self._read_stage("fuzz_result")
            elif key == "TVL_TREASURY":
                value = self._read_stage("tvl_treasury")
            elif key == "TOKEN_GOVERNANCE":
                value = self._read_stage("token_governance")
            elif key == "HASIL_GOV_SCOPE":
                value = self._read_stage("gov_scope")
            elif key == "TEMUAN_GOV_AUDIT":
                value = self._read_stage("gov_audit")
            elif key == "TEMUAN_OPSEC_AUDIT":
                value = self._read_stage("opsec_audit")
            elif key == "TEMUAN_OPSEC_SCOPE":
                value = self._read_stage("opsec_scope")
            elif key == "INVARIANT_LIST":
                value = self._read_stage("invariant_list")
            elif key == "PRE_AUDIT_SUMMARY":
                from static_analysis_state import tool_summary
                value = tool_summary(self._static_analysis_state(), "slither")
            elif key == "ADERYN_SUMMARY":
                from static_analysis_state import tool_summary
                value = tool_summary(self._static_analysis_state(), "aderyn")
            elif key == "DEFIHACKLABS_REFERENCE":
                value = self._read_stage("defihacklabs_reference")
            elif key == "CALL_GRAPH":
                value = self._read_stage("call_graph")
            elif key == "SEMUA_TEMUAN_FINAL":
                scope = self._read_stage("scope") or ""
                inv_def = self._read_stage("invariant_list") or ""
                gov_scope = self._read_stage("gov_scope") or ""
                gov_audit = self._read_stage("gov_audit") or ""
                opsec_scope = self._read_stage("opsec_scope") or ""
                opsec_audit = self._read_stage("opsec_audit") or ""
                inv_verify = self._read_stage("invariant_verify") or ""
                review = self._read_stage("review") or ""
                inv_run = self._read_stage("invariant_run_result") or ""
                inv_fuzz = "" if inv_run else (self._read_stage("fuzz_result") or "")
                inv_test = "" if (inv_run or inv_fuzz) else (self._read_stage("invariant_test") or "")
                verify = self._read_stage("verify") or ""
                fp_check = self._read_stage("fp_check") or ""
                fix = self._read_stage("fix") or ""
                poc_result = self._read_stage("poc_result") or ""
                diff_review = self._read_stage("diff_review") or ""
                value = "\n\n".join(p for p in [scope, inv_def, review, inv_run, inv_fuzz, inv_test, verify, fp_check, fix, poc_result, diff_review, gov_scope, gov_audit, opsec_scope, opsec_audit, inv_verify] if p).strip()
            elif key == "TEMUAN_YANG_DIUJI":
                review = self._read_stage("review") or ""
                inv_test = self._read_invariant_evidence()
                value = (review + "\n\n" + inv_test).strip()
            elif key == "TEMUAN_FINAL":
                review = self._read_stage("review") or ""
                inv_verify = self._read_stage("invariant_verify")
                inv_test = self._read_invariant_evidence()
                terbaru = inv_verify if inv_verify else inv_test
                value = (review + "\n\n" + terbaru).strip()
            elif key == "STATUS_STATIC_ANALYSIS":
                from static_analysis_state import overall_status
                value = overall_status(self._static_analysis_state())
            elif key == "STATUS_INVARIANT_TEST":
                inv_run = self._read_stage("invariant_run_result")
                inv_fuzz = self._read_stage("fuzz_result")
                inv_test = self._read_stage("invariant_test")
                if inv_run:
                    value = "already run (real execution via forge invariant test, not an AI prediction):\n" + inv_run
                elif inv_fuzz:
                    value = "already run (real execution via forge fuzz, not an AI prediction):\n" + inv_fuzz
                elif inv_test:
                    value = "already run (AI-ONLY, no real forge test execution yet)"
                else:
                    value = None
            elif key == "TEMPLATE_B":
                gov = (self._read_stage("gov_scope") or self._read_stage("gov_audit")
                       or self._read_stage("opsec_scope") or self._read_stage("opsec_audit"))
                value = "already run" if gov else "not relevant"
            elif key == "TEMPLATE_B_SUDAH_DIJALANKAN":
                gov2 = (self._read_stage("gov_scope") or self._read_stage("gov_audit")
                        or self._read_stage("opsec_scope") or self._read_stage("opsec_audit"))
                value = "yes" if gov2 else "no"
            elif key == "INVARIANT_TEST_SEBELUMNYA":
                value = self._read_invariant_evidence()
            elif key == "FIX_YANG_SUDAH_DIAPLIKASIKAN":
                value = self._read_stage("fix")
            elif key == "SEMUA_KONTEKS_PRA_FIX":
                scope = self._read_stage("scope") or ""
                inv_def = self._read_stage("invariant_list") or ""
                inv_run = self._read_stage("invariant_run_result") or ""
                inv_fuzz = "" if inv_run else (self._read_stage("fuzz_result") or "")
                inv_test = "" if (inv_run or inv_fuzz) else (self._read_stage("invariant_test") or "")
                gov_scope = self._read_stage("gov_scope") or ""
                gov_audit = self._read_stage("gov_audit") or ""
                opsec_scope = self._read_stage("opsec_scope") or ""
                opsec_audit = self._read_stage("opsec_audit") or ""
                review = self._read_stage("review") or ""
                verify = self._read_stage("verify") or ""
                fp_check = self._read_stage("fp_check") or ""
                poc_result = self._read_stage("poc_result") or ""
                value = "\n\n".join(p for p in [scope, inv_def, inv_test, inv_fuzz, inv_run, gov_scope, gov_audit, opsec_scope, opsec_audit, review, verify, fp_check, poc_result] if p).strip()
            elif key == "ROOT_CAUSE":
                value = self._read_stage("review")
            elif key == "HASIL_VERIFY":
                value = self._read_stage("verify")
            elif key == "HASIL_FP_CHECK":
                value = self._read_stage("fp_check")
            elif key == "HASIL_POC_RESULT":
                value = self._read_stage("poc_result")
            elif key == "TEMUAN_TEMPLATE_A":
                review = self._read_stage("review") or ""
                inv_test = self._read_invariant_evidence()
                verify = self._read_stage("verify") or ""
                fix = self._read_stage("fix") or ""
                gabung = "\n\n".join(p for p in [review, inv_test, verify, fix] if p).strip()
                value = gabung if gabung else "none yet"
            elif key == "TEMUAN_GOV_AUDIT":
                value = self._read_stage("gov_audit")
            elif key == "TEMUAN_OPSEC_AUDIT":
                value = self._read_stage("opsec_audit")
            elif key == "TEMPLATE_A_SUDAH_DIJALANKAN":
                review = self._read_stage("review")
                scope = self._read_stage("scope")
                value = "yes" if (review or scope) else "no"
            elif key == "HASIL_GOV_SCOPE":
                value = self._read_stage("gov_scope")
            elif key in ("HARGA_TOKEN", "MARKET_CAP", "TVL", "LIQUIDITY_DEPTH",
                         "SLIPPAGE_ESTIMATE", "QUORUM", "TIMELOCK",
                         "VOTER_PARTICIPATION", "TOTAL_SUPPLY", "TREASURY_VALUE"):
                raw = self._read_stage("gov_market_data")
                if raw:
                    parsed = {}
                    for part in raw.replace("\n", ",").split(","):
                        if "=" in part:
                            k, v = part.split("=", 1)
                            parsed[k.strip().upper()] = v.strip()
                    value = parsed.get(key)
                else:
                    value = None
            elif key == "STATE_FINDINGS_LIST":
                try:
                    import state_manager as _sm
                    _state = _sm.load_state(self.audit_id)
                    _findings = _state.get("findings", {})
                    if not _findings:
                        value = "NO FINDINGS RECORDED IN STATE MANAGER"
                    else:
                        blocks = []
                        for fid, fdata in sorted(_findings.items()):
                            blocks.append(
                                "### " + fid + "\n"
                                "- Status: " + str(fdata.get("status","?")) + "\n"
                                "- Severity: " + str(fdata.get("severity","?")) + "\n"
                                "- Source: " + str(fdata.get("source_doc","?")) + "\n"
                                "- Description (MUST be used verbatim/near-verbatim, DO NOT rewrite it): "
                                + str(fdata.get("description", "NO DESCRIPTION RECORDED"))
                            )
                        value = "\n\n".join(blocks)
                except Exception as _e:
                    value = "ERROR loading findings from state manager: " + str(_e)
            elif key == "STATE_SEVERITY_BREAKDOWN":
                try:
                    import state_manager as _sm
                    from collections import Counter as _Counter
                    _state = _sm.load_state(self.audit_id)
                    _findings = _state.get("findings", {})
                    if not _findings:
                        value = "NO FINDINGS RECORDED IN STATE MANAGER"
                    else:
                        _counts = _Counter(
                            str(fdata.get("severity", "Unknown"))
                            for fdata in _findings.values()
                        )
                        _order = ["Critical", "High", "Medium", "Low", "Info"]
                        _lines = []
                        for _sev in _order:
                            _lines.append(_sev + ": " + str(_counts.get(_sev, 0)))
                        for _sev, _n in _counts.items():
                            if _sev not in _order:
                                _lines.append(_sev + ": " + str(_n))
                        value = (
                            "THESE NUMBERS MUST BE USED EXACTLY (calculated automatically by the "
                            "state manager, DO NOT recalculate manually):\n"
                            + "\n".join(_lines)
                            + "\nTotal: " + str(sum(_counts.values()))
                        )
                except Exception as _e:
                    value = "ERROR menghitung severity breakdown: " + str(_e)
            elif key == "STATE_INVARIANTS_LIST":
                try:
                    import state_manager as _sm
                    _state = _sm.load_state(self.audit_id)
                    _invs = _state.get("invariants", {})
                    if not _invs:
                        value = "NO INVARIANTS RECORDED IN STATE MANAGER"
                    else:
                        lines = ["| ID | Status | Decision | Approved By |", "|---|---|---|---|"]
                        for iid, idata in sorted(_invs.items()):
                            lines.append("| " + iid + " | " + str(idata.get("status","?")) + " | " + str(idata.get("decision","?")) + " | " + str(idata.get("approved_by","?")) + " |")
                        value = "\n".join(lines)
                except Exception as _e:
                    value = "ERROR loading invariants from state manager: " + str(_e)
            elif key == "PROTOKOL":
                value = self._read_stage("code")
            else:
                value = self._read_stage(key.lower())
            if value:
                self.set_field(key, value, source="auto")
            elif fs.default:
                self.set_field(key, fs.default, source="auto_default")

    def set_field(self, key: str, value: str, source: str = "manual"):
        self.values[key] = value
        self._log.append((key, source, time.time()))

    def get_missing_required(self) -> list:
        spec = self._spec_for_mode()
        missing = []
        for key, fs in spec.items():
            if fs.kind == FieldKind.MANUAL_REQUIRED and not self.values.get(key):
                missing.append(fs)
        self.state = SessionState.COLLECTING if missing else SessionState.READY
        return missing

    _SRC_LABEL = {"manual": "manual", "auto": "auto", "auto_default": "default"}

    def _last_source(self, key):
        for k, src, _ts in reversed(self._log):
            if k == key:
                return src
        return None

    def _auto_confirm_tag(self, key, val_str):
        src = self._last_source(key)
        if src is not None:
            return "[" + self._SRC_LABEL.get(src, str(src)) + "]"
        return "[empty]" if val_str == "(empty)" else "[source not recorded]"

    def get_auto_confirm_summary(self) -> str:
        spec = self._spec_for_mode()
        lines = []
        MAX_PREVIEW_LEN = 200
        for key, fs in spec.items():
            if fs.kind == FieldKind.AUTO_CONFIRM:
                val = self.values.get(key, fs.default or "(empty)")
                val_str = str(val)
                tag = self._auto_confirm_tag(key, val_str)
                if len(val_str) > MAX_PREVIEW_LEN:
                    head = chr(10).join(val_str.splitlines()[:3])[:MAX_PREVIEW_LEN]
                    lines.append(key + " " + tag + ": (" + str(len(val_str)) + " characters, full content in file CONFIRMATION_SUMMARY.md) starts: " + head)
                else:
                    lines.append(key + " " + tag + ": " + val_str)
        return chr(10).join(lines)

    def get_auto_confirm_long(self) -> dict:
        spec = self._spec_for_mode()
        out = {}
        for key, fs in spec.items():
            if fs.kind == FieldKind.AUTO_CONFIRM:
                val_str = str(self.values.get(key, fs.default or "(empty)"))
                if len(val_str) > 200:
                    out[key + " " + self._auto_confirm_tag(key, val_str)] = val_str
        return out

    def is_ready(self) -> bool:
        return len(self.get_missing_required()) == 0

    def render_prompt(self) -> str:
        if not self.is_ready():
            raise ValueError(f"Not ready to send. Empty fields: "
                              f"{[f.name for f in self.get_missing_required()]}")
        v = self.values
        self._empty_log = []
        try:
            _spec = self._spec_for_mode()
        except Exception:
            _spec = None
        _MARK = {
            FieldKind.MANUAL_OPTIONAL: "[NOT FILLED BY USER - optional]",
            FieldKind.MANUAL_REQUIRED: "[NOT FILLED BY USER]",
            FieldKind.AUTO: "[NO SYSTEM DATA YET]",
            FieldKind.AUTO_CONFIRM: "[NO SYSTEM DATA YET]",
        }

        def get(k):
            val = v.get(k)
            if val is None or (isinstance(val, str) and val.strip() == ""):
                try:
                    if _spec is None:
                        mark = "[EMPTY]"
                    else:
                        fs = _spec.get(k)
                        mark = _MARK.get(fs.kind, "[EMPTY]") if fs is not None else "[UNKNOWN FIELD]"
                except Exception:
                    mark = "[EMPTY]"
                self._empty_log.append((k, "empty", time.time()))
                return mark
            return val
        if self.template == "2A":
            lines = [
                f"MODE: {self.mode}",
                f"KLIEN/SUMBER: {get('KLIEN_SUMBER')}",
                f"VERSI/COMMIT: {get('VERSI_COMMIT')}",
                f"UKURAN KODE: {get('UKURAN_KODE')}",
                f"TARGET CHAIN: {get('TARGET_CHAIN')}",
                f"KOMPONEN KHUSUS: {get('KOMPONEN_KHUSUS')}",
                f"MODEL AI: {get('MODEL_AI')}",
                f"STATIC ANALYSIS (Slither): {get('PRE_AUDIT_SUMMARY')}",
                f"STATIC ANALYSIS (Aderyn): {get('ADERYN_SUMMARY')}",
                "",
            ]
            mode_fields = MODE_FIELDS_2A.get(self.mode, {})
            for key in mode_fields:
                label = key.replace("_", " ")
                lines.append(f"{label}: {get(key)}")
            lines.append(f"\nOUTPUT YANG DIINGINKAN: {get('OUTPUT')}")
            if self._empty_log:
                lines.append("\nSYSTEM NOTE: text in [ ] is a system marker for an empty field, NOT an answer or statement from the user. Do not quote it as the user's answer.")
        else:
            lines = [
                f"MODE: {self.mode}",
                f"PROTOKOL: {get('PROTOKOL')}",
                f"TVL/TREASURY: {get('TVL_TREASURY')}",
                f"TOKEN GOVERNANCE: {get('TOKEN_GOVERNANCE')}",
                f"MODEL: {get('MODEL')}",
                f"TEMPLATE A SUDAH DIJALANKAN?: {get('TEMPLATE_A_SUDAH_DIJALANKAN')}",
                f"TRIGGER TEMPLATE B: {get('TRIGGER_TEMPLATE_B')}",
                f"STATIC ANALYSIS (Slither): {get('PRE_AUDIT_SUMMARY')}",
                f"STATIC ANALYSIS (Aderyn): {get('ADERYN_SUMMARY')}",
                "",
            ]
            mode_fields = MODE_FIELDS_2B.get(self.mode, {})
            for key in mode_fields:
                label = key.replace("_", " ")
                lines.append(f"{label}: {get(key)}")
            if self._empty_log:
                lines.append("\nSYSTEM NOTE: text in [ ] is a system marker for an empty field, NOT an answer or statement from the user. Do not quote it as the user's answer.")
            if getattr(self, "_check_hook", None):
                try:
                    for _n in (self._check_hook(self) or []):
                        lines.append("\n" + _n)
                except Exception:
                    pass
            if "SCOPE" in self.mode:
                lines.append(
                    "\nFINAL REMINDER (MANDATORY): your output for "
                    "this mode MUST be a mapping/scope, NOT a full audit. "
                    "DO NOT create an ID/Severity/Capital-cost table, DO NOT create "
                    "a combined risk level conclusion, DO NOT create prioritized "
                    "recommendations - even if the reference data above contains "
                    "that kind of format. Follow the MAPPING style only."
                )
        self.state = SessionState.SENT
        return "\n".join(lines)

    def save_audit_trail(self):
        path = os.path.join(self.storage_path, self.audit_id, "field_log.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            for key, source, ts in self._log:
                f.write(json.dumps({"field": key, "source": source, "ts": ts}) + "\n")
            _seen = set()
            for _k, _src, _t in getattr(self, "_empty_log", []):
                if _k in _seen:
                    continue
                _seen.add(_k)
                f.write(json.dumps({"field": _k, "source": _src, "ts": _t}) + "\n")


ESCAPE_HINT_TEXT = "unknown"
_ESCAPE_MARKERS = ("don't know", "UNVERIFIED", "unknown", "N/A")
_GOV_ITEMS = ["HARGA_TOKEN", "MARKET_CAP", "TVL", "LIQUIDITY_DEPTH",
              "SLIPPAGE_ESTIMATE", "QUORUM", "TIMELOCK",
              "VOTER_PARTICIPATION", "TOTAL_SUPPLY", "TREASURY_VALUE"]

def build_question(fs) -> str:
    if fs.name == "GOV_MARKET_DATA_INPUT":
        lines = ["You MUST fill in market data (once per audit). One per line, "
                 "format NAME=value. If unknown, write unknown. "
                 "Do not use commas inside values."]
        lines += [f"{k}=" for k in _GOV_ITEMS]
        return "\n".join(lines)
    base = (fs.prompt_text or "").replace(" (Type YES or correct it)", "") \
                                 .replace("(Type YES or correct it)", "").strip()
    if fs.kind != FieldKind.MANUAL_REQUIRED:
        return base
    if any(m in base for m in _ESCAPE_MARKERS):
        return base
    return base + "\nAnswer with the content. If you don't know, type: " + ESCAPE_HINT_TEXT
