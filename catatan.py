import fcntl, hashlib, json, os
from contextlib import contextmanager
from datetime import datetime

TAHAP = ["scope", "invariant_list", "invariant_test", "review",
         "gov_scope", "gov_audit", "opsec_scope", "opsec_audit"]
ALIAS = {"invariant_define": "invariant_list", "audit_invarianttest": "invariant_test",
         "invarianttest": "invariant_test", "audit_review": "review", "audit_scope": "scope"}

class CatatanError(Exception):
    pass

def tahap_resmi(nama):
    t = ALIAS.get(nama.strip().lower(), nama.strip().lower())
    if t not in TAHAP:
        raise CatatanError("Unknown stage. Options: " + ", ".join(TAHAP))
    return t

def _norm(s):
    return " ".join(s.split())

def _kode(folder):
    p = os.path.join(folder, "code.md")
    if not os.path.isfile(p):
        raise CatatanError("code.md does not exist")
    with open(p, encoding="utf-8") as f:
        return f.read()

def _sidik(kode):
    return hashlib.sha256(kode.encode("utf-8")).hexdigest()

def muat(folder):
    p = os.path.join(folder, "catatan.json")
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        assert isinstance(data, list)
        for c in data:
            assert {"tahap", "nomor", "ringkasan", "alasan", "bukti", "status", "sidik"} <= set(c)
    except Exception:
        raise CatatanError("catatan.json is corrupt, not changed")
    return data

def _simpan(folder, data):
    p = os.path.join(folder, "catatan.json")
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(p + ".tmp", p)

@contextmanager
def _kunci(folder):
    if not os.path.isdir(folder):
        raise CatatanError("Audit does not exist")
    with open(os.path.join(folder, ".catatan.lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield

def tambah(folder, tahap, ringkasan, alasan, bukti, severity="", tes=""):
    tahap = tahap_resmi(tahap)
    if not (_norm(ringkasan) and _norm(alasan)):
        raise CatatanError("Summary and reason are required")
    kode = _kode(folder)
    if len(_norm(bukti)) < 8 or _norm(bukti) not in _norm(kode):
        raise CatatanError("Evidence not found in code.md")
    with _kunci(folder):
        data = muat(folder)
        sama = [c for c in data if c["tahap"] == tahap]
        for c in sama:
            if c["status"] != "DICABUT" and _norm(c["ringkasan"]).lower() == _norm(ringkasan).lower():
                raise CatatanError("The same note already exists: K%d" % c["nomor"])
        nomor = max([c["nomor"] for c in sama], default=0) + 1
        lemah = severity.strip().lower() in ("high", "critical") and not _norm(tes)
        data.append({"tahap": tahap, "nomor": nomor, "ringkasan": _norm(ringkasan),
                     "alasan": alasan.strip(), "bukti": bukti.strip(),
                     "severity": severity.strip(), "tes": tes.strip(), "lemah": lemah,
                     "status": "BELUM DIFIX", "sidik": _sidik(kode),
                     "waktu": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        _simpan(folder, data)
    return nomor

def ubah_status(folder, tahap, nomor, status):
    tahap = tahap_resmi(tahap)
    with _kunci(folder):
        data = muat(folder)
        for c in data:
            if c["tahap"] == tahap and c["nomor"] == int(nomor):
                if status == "SUDAH DIFIX" and c["status"] != "PERLU CEK":
                    raise CatatanError("Only PERLU CEK notes can be marked SUDAH DIFIX")
                if status not in ("SUDAH DIFIX", "DICABUT"):
                    raise CatatanError("Invalid status")
                c["status"] = status
                _simpan(folder, data)
                return
        raise CatatanError("Note not found")

def tandai_diulang(folder, tahap, nomor_list):
    tahap = tahap_resmi(tahap)
    with _kunci(folder):
        data = muat(folder)
        for c in data:
            if c["tahap"] == tahap and c["nomor"] in nomor_list and c["status"] == "BELUM DIFIX":
                c["status"] = "PERLU CEK"
        _simpan(folder, data)

def dipakai(folder, tahap):
    tahap = tahap_resmi(tahap)
    return [c for c in muat(folder) if c["tahap"] == tahap and c["status"] != "DICABUT"]

def laporan(folder):
    data = muat(folder)
    if not data:
        return "The notebook is empty.\n"
    sidik = _sidik(_kode(folder))
    out = ["# Notebook"]
    for t in TAHAP:
        baris = [c for c in data if c["tahap"] == t]
        if not baris:
            continue
        out.append("\n## " + t.upper())
        for c in baris:
            cap = (" [LEMAH]" if c.get("lemah") else "") + \
                  (" [CODE CHANGED, check again]" if c["sidik"] != sidik else "")
            out.append("\nK%d | %s%s | %s\nAlasan: %s\nBukti:\n%s\nTes: %s" % (
                c["nomor"], c["status"], cap, c["ringkasan"], c["alasan"],
                c["bukti"], c.get("tes") or "none yet"))
    return "\n".join(out) + "\n"
