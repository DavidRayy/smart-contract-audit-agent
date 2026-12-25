from audit_storage import AUDITS_DIR, audit_path, load_stage, save_stage, _append_stage, _append_fix_stage_dedup, get_owner, set_owner


import os

ADMIN_CHAT_IDS = {int(x) for x in os.environ.get("ADMIN_CHAT_IDS", "").split(",") if x.strip().lstrip("-").isdigit()}


def is_authorized(aid, chat_id):
    if chat_id in ADMIN_CHAT_IDS:
        return True
    owner = get_owner(aid)
    if owner is None:
        return True
    return owner == chat_id
