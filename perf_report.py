import paths as _paths
import os
import json
import re
from datetime import datetime
from collections import defaultdict

AUDITS_DIR = _paths.os.path.join(_paths.DATA_DIR, "audits")
TOKEN_LOG_PATH = _paths.os.path.join(_paths.DATA_DIR, "token_usage.jsonl")
VALIDITY_LOG_PATH = _paths.os.path.join(_paths.DATA_DIR, "validity_log.jsonl")
PERF_REPORTS_DIR = _paths.os.path.join(_paths.DATA_DIR, "perf_reports")

SEVERITY_ID_PATTERN = re.compile(r'\b((?:FINDING|VUL|INFO)-\d+)\b')
SEVERITY_PATTERN = re.compile(r'\b(Critical|High|Medium|Low|Informational)\b', re.IGNORECASE)


def _entry_ts_after(entry, cutoff_timestamp):
    ts_raw = entry.get("ts")
    if not ts_raw:
        return True
    try:
        return datetime.fromisoformat(ts_raw).timestamp() >= cutoff_timestamp
    except Exception:
        return True

def _read_jsonl(path):
    entries = []
    if not os.path.exists(path):
        return entries
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
    return entries


def _get_token_summary(days=None):
    entries = _read_jsonl(TOKEN_LOG_PATH)
    if days is not None:
        cutoff = datetime.now().timestamp() - (days * 86400)
        entries = [e for e in entries if _entry_ts_after(e, cutoff)]
    total_prompt = sum(e.get("prompt_tokens", 0) for e in entries)
    total_completion = sum(e.get("completion_tokens", 0) for e in entries)
    total = sum(e.get("total_tokens", 0) for e in entries) or (total_prompt + total_completion)
    cf = [e for e in entries if e.get("provider") == "cloudflare"]
    nv = [e for e in entries if e.get("provider") == "nvidia"]
    cf_tok = sum(e.get("total_tokens", 0) or (e.get("prompt_tokens", 0) + e.get("completion_tokens", 0)) for e in cf)
    nv_tok = sum(e.get("total_tokens", 0) or (e.get("prompt_tokens", 0) + e.get("completion_tokens", 0)) for e in nv)
    return {
        "total_requests": len(entries),
        "total_tokens": total,
        "prompt_tokens": total_prompt,
        "completion_tokens": total_completion,
        "cloudflare_requests": len(cf),
        "cloudflare_tokens": cf_tok,
        "nvidia_requests": len(nv),
        "nvidia_tokens": nv_tok,
    }

def _get_validity_summary():
    entries = _read_jsonl(VALIDITY_LOG_PATH)
    if not entries:
        return {"total_audits": 0, "total_diajukan": 0, "total_tp": 0, "overall_rate": None, "recent": []}
    total_diajukan = sum(e.get("diajukan", 0) for e in entries)
    total_tp = sum(e.get("true_positive", 0) for e in entries)
    overall_rate = round(total_tp / total_diajukan * 100, 1) if total_diajukan > 0 else None
    recent = entries[-5:][::-1]
    return {
        "total_audits": len(entries),
        "total_diajukan": total_diajukan,
        "total_tp": total_tp,
        "overall_rate": overall_rate,
        "recent": recent,
    }


def _get_severity_distribution():
    counts = defaultdict(int)
    audits_scanned = 0
    if not os.path.exists(AUDITS_DIR):
        return dict(counts), audits_scanned
    for aid in os.listdir(AUDITS_DIR):
        review_path = os.path.join(AUDITS_DIR, aid, "review.md")
        if not os.path.exists(review_path):
            continue
        audits_scanned += 1
        try:
            with open(review_path, "r", encoding="utf-8") as f:
                review_text = f.read()
        except Exception:
            continue
        seen = set()
        for m in SEVERITY_ID_PATTERN.finditer(review_text):
            fid = m.group(1)
            if fid in seen:
                continue
            seen.add(fid)
            window = review_text[m.start():m.start() + 400]
            sev_m = SEVERITY_PATTERN.search(window)
            severity = sev_m.group(1).capitalize() if sev_m else "Unknown"
            counts[severity] += 1
    return dict(counts), audits_scanned


def _get_perf_summary(days=None):
    mode_durations = defaultdict(list)
    mode_status_counts = defaultdict(lambda: defaultdict(int))
    mode_error_reasons = defaultdict(lambda: defaultdict(int))
    total_calls = 0
    cutoff = None
    if days is not None:
        cutoff = datetime.now().timestamp() - (days * 86400)
    if not os.path.exists(AUDITS_DIR):
        return {}, 0
    for aid in os.listdir(AUDITS_DIR):
        perf_path = os.path.join(AUDITS_DIR, aid, "perf_log.json")
        entries = _read_jsonl(perf_path)
        for e in entries:
            if cutoff is not None and not _entry_ts_after(e, cutoff):
                continue
            mode = e.get("mode", "UNKNOWN")
            duration = e.get("duration_sec", 0)
            status = e.get("status", "unknown")
            mode_durations[mode].append(duration)
            mode_status_counts[mode][status] += 1
            if status == "error":
                reason = e.get("error_reason", "unknown")
                mode_error_reasons[mode][reason] += 1
            total_calls += 1
    mode_stats = {}
    for mode, durations in mode_durations.items():
        mode_stats[mode] = {
            "count": len(durations),
            "avg": round(sum(durations) / len(durations), 1) if durations else 0,
            "max": round(max(durations), 1) if durations else 0,
            "status_counts": dict(mode_status_counts[mode]),
            "error_reasons": dict(mode_error_reasons[mode]),
        }
    return mode_stats, total_calls

def generate_perf_report(days=None):
    os.makedirs(PERF_REPORTS_DIR, exist_ok=True)
    now = datetime.now()
    timestamp_str = now.strftime("%Y%m%d_%H%M%S")
    report_path = os.path.join(PERF_REPORTS_DIR, f"perf_report_{timestamp_str}.md")
    token_summary = _get_token_summary(days=days)
    validity_summary = _get_validity_summary()
    severity_counts, audits_with_review = _get_severity_distribution()
    mode_stats, total_perf_calls = _get_perf_summary(days=days)
    total_audits_folder = len(os.listdir(AUDITS_DIR)) if os.path.exists(AUDITS_DIR) else 0

    period_label = f"Last {days} days" if days is not None else "All-Time"

    status_counts_global = defaultdict(int)
    for stats in mode_stats.values():
        for status, count in stats["status_counts"].items():
            status_counts_global[status] += count

    lines = []
    lines.append("# HERMES v6 - Performance & Quality Report")
    lines.append("")
    lines.append(f"**Generated:** {now.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"**Execution and token data period:** {period_label}")
    lines.append(f"**Audit folders detected:** {total_audits_folder}")
    lines.append(f"**Audits with a REVIEW-AUDIT result:** {audits_with_review}")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## Summary and Recommendations")
    lines.append("")
    if total_perf_calls == 0 and token_summary["total_requests"] == 0:
        lines.append("No execution data recorded for this period.")
    else:
        error_rate = round(status_counts_global.get("error", 0) / total_perf_calls * 100, 1) if total_perf_calls > 0 else 0
        fallback_rate = round(status_counts_global.get("fallback", 0) / total_perf_calls * 100, 1) if total_perf_calls > 0 else 0
        lines.append(f"- Total AI calls recorded (via perf_log): {total_perf_calls}")
        lines.append(f"- Error rate: {error_rate}% | Fallback rate: {fallback_rate}%")
        if validity_summary["overall_rate"] is not None:
            lines.append(f"- Overall validity rate (all-time): {validity_summary['overall_rate']}%")
        if error_rate > 20:
            lines.append(f"- \u26a0\ufe0f Error rate above 20% ({error_rate}%) \u2014 check the Cloudflare/NVIDIA logs for the cause.")
        if fallback_rate > 30:
            lines.append(f"- \u26a0\ufe0f Fallback rate above 30% ({fallback_rate}%) \u2014 the Cloudflare quota may be running out often.")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## Audit Quality")
    lines.append("")
    if severity_counts:
        lines.append("**Severity distribution (from all review.md, all-time):**")
        for sev in ["Critical", "High", "Medium", "Low", "Informational", "Unknown"]:
            if sev in severity_counts:
                lines.append(f"- {sev}: {severity_counts[sev]}")
    else:
        lines.append("No severity data yet (no review.md in any audit).")
    lines.append("")
    lines.append("**Validity Rate (from /log_validity, all-time):**")
    if validity_summary["total_audits"] > 0:
        lines.append(f"- Overall: {validity_summary['total_tp']}/{validity_summary['total_diajukan']} "
                      f"true positive ({validity_summary['overall_rate']}%)")
        lines.append(f"- Total audits recorded: {validity_summary['total_audits']}")
        lines.append("")
        lines.append("Last 5 entries:")
        for e in validity_summary["recent"]:
            lines.append(f"  - {e.get('audit_id', '?')}: {e.get('true_positive', '?')}/{e.get('diajukan', '?')} "
                          f"({e.get('validity_rate', '?')}%)")
    else:
        lines.append("No data recorded yet. Use /log_validity after VERIFY is done.")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## Technical")
    lines.append("")
    lines.append(f"**Execution Duration and Status per Mode ({period_label}):**")
    if mode_stats:
        for mode, stats in sorted(mode_stats.items()):
            lines.append(f"- {mode}: {stats['count']} runs | average {stats['avg']}s | max {stats['max']}s")
            sc = stats["status_counts"]
            sc_str = " | ".join(f"{k}: {v}" for k, v in sorted(sc.items()))
            lines.append(f"  - Status: {sc_str}")
            if stats["error_reasons"]:
                er_str = " | ".join(f"{k}: {v}" for k, v in sorted(stats["error_reasons"].items()))
                lines.append(f"  - Error categories: {er_str}")
    else:
        lines.append("No duration data recorded for this period.")
    lines.append("")
    lines.append("**Token Usage:**")
    lines.append(f"- Total: {token_summary['total_requests']} request | {token_summary['total_tokens']:,} token")
    lines.append(f"  - Input: {token_summary['prompt_tokens']:,} | Output: {token_summary['completion_tokens']:,}")
    lines.append(f"- Cloudflare: {token_summary['cloudflare_requests']} req | {token_summary['cloudflare_tokens']:,} tok")
    lines.append(f"- NVIDIA: {token_summary['nvidia_requests']} req | {token_summary['nvidia_tokens']:,} tok")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## Footer")
    lines.append("")
    if days is not None:
        lines.append(f"This report covers execution and token data for the last {days} days. "
                      f"Validity Rate and Severity Distribution remain all-time (their data sources have no reliable timestamps).")
    else:
        lines.append("This report is a point-in-time snapshot covering ALL historical data (all-time).")
    lines.append(f"Raw log locations: `token_usage.jsonl`, `validity_log.jsonl`, "
                  f"`audits/<id>/perf_log.json`, `audits/<id>/review.md`")
    lines.append("")
    content = "\n".join(lines)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(content)
    return report_path
