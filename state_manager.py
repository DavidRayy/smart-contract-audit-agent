import json
import os
import fcntl
import shutil
from datetime import datetime

AUDITS_ROOT = os.path.expanduser("~/hermes-telegram/audits")

REQUIRED_FINDING_FIELDS = {"status", "severity", "source_doc", "description"}
REQUIRED_INVARIANT_FIELDS = {"status", "decision", "approved_by", "reason"}
VALID_FINDING_STATUS = {"FIXED", "PARTIAL_FIX", "PROPOSED_NEW", "UNCONFIRMED", "REJECTED", "CONFIRMED_STILL_PRESENT"}
VALID_INVARIANT_STATUS = {"PASS", "FAIL_KNOWN_LIMITATION", "FAIL_UNRESOLVED"}


class StateLockError(Exception):
    pass


class StateValidationError(Exception):
    pass


def _audit_dir(audit_id):
    return os.path.join(AUDITS_ROOT, audit_id.lower())


def _state_path(audit_id):
    return os.path.join(_audit_dir(audit_id), "state.json")


def _log_path(audit_id):
    return os.path.join(_audit_dir(audit_id), "state_log.jsonl")


def _lock_path(audit_id):
    return os.path.join(_audit_dir(audit_id), ".state.lock")
def _acquire_lock(audit_id, timeout=10):
    os.makedirs(_audit_dir(audit_id), exist_ok=True)
    lock_file = open(_lock_path(audit_id), "w")
    start = datetime.now()
    while True:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock_file
        except BlockingIOError:
            if (datetime.now() - start).total_seconds() > timeout:
                lock_file.close()
                raise StateLockError(
                    "Could not get the state lock within %ss - another process is writing" % timeout
                )
            import time
            time.sleep(0.2)


def _release_lock(lock_file):
    fcntl.flock(lock_file, fcntl.LOCK_UN)
    lock_file.close()


def load_state(audit_id):
    path = _state_path(audit_id)
    if not os.path.exists(path):
        raise FileNotFoundError("state.json does not exist yet for audit_id=%s" % audit_id)
    with open(path, "r") as f:
        return json.load(f)


def _validate_state(state):
    if "findings" not in state or "invariants" not in state:
        raise StateValidationError("state.json must have the keys 'findings' and 'invariants'")
    for fid, f in state["findings"].items():
        missing = REQUIRED_FINDING_FIELDS - set(f.keys())
        if missing:
            raise StateValidationError("Finding %s kurang field: %s" % (fid, missing))
        if f["status"] not in VALID_FINDING_STATUS:
            raise StateValidationError("Finding %s has an invalid status: %s" % (fid, f["status"]))
    for iid, inv in state["invariants"].items():
        missing = REQUIRED_INVARIANT_FIELDS - set(inv.keys())
        if missing:
            raise StateValidationError("Invariant %s kurang field: %s" % (iid, missing))
        if inv["status"] not in VALID_INVARIANT_STATUS:
            raise StateValidationError("Invariant %s has an invalid status: %s" % (iid, inv["status"]))
    return True
def save_state(audit_id, state):
    _validate_state(state)
    audit_dir = _audit_dir(audit_id)
    os.makedirs(audit_dir, exist_ok=True)
    final_path = _state_path(audit_id)
    if os.path.exists(final_path):
        backup_name = final_path + ".bak_" + datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(final_path, backup_name)
    tmp_path = final_path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(state, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.rename(tmp_path, final_path)


def _append_log(audit_id, entry):
    with open(_log_path(audit_id), "a") as f:
        f.write(json.dumps(entry) + "\n")


def lock_state_decision(audit_id, category, key, value, approved_by, reason=""):
    lock_file = _acquire_lock(audit_id)
    try:
        state = load_state(audit_id)
        old_value = state.get(category, {}).get(key)
        state.setdefault(category, {})[key] = value
        save_state(audit_id, state)
        _append_log(audit_id, {
            "timestamp": datetime.now().isoformat(),
            "category": category,
            "key": key,
            "old_value": old_value,
            "new_value": value,
            "approved_by": approved_by,
            "reason": reason,
        })
        return state
    finally:
        _release_lock(lock_file)
