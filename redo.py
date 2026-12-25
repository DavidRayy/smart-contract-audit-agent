import hashlib, json, os, re
import catatan as c

LAPOR = ["fp_check", "verify", "fix", "report", "bounty"]
SESUDAH = {
    "scope": ["invariant_list", "invariant_test", "review", "gov_scope", "gov_audit",
              "opsec_scope", "opsec_audit", "combined_report"] + LAPOR,
    "invariant_list": ["invariant_test", "review"] + LAPOR,
    "invariant_test": ["review"] + LAPOR,
    "review": ["combined_report"] + LAPOR,
    "gov_scope": ["gov_audit", "opsec_scope", "opsec_audit", "combined_report"],
    "gov_audit": ["opsec_scope", "opsec_audit", "combined_report"],
    "opsec_scope": ["opsec_audit", "combined_report"],
    "opsec_audit": ["combined_report"],
}
KATA = ["reentrancy", "access control", "overflow", "underflow", "oracle",
        "front-run", "flash loan", "signature", "delegatecall"]

def bisa_redo(folder, tahap):
    tahap = c.tahap_resmi(tahap)
    if not os.path.isfile(os.path.join(folder, tahap + ".md")):
        raise c.CatatanError("Stage %s has no result yet" % tahap)
    if not any(x["status"] in ("BELUM DIFIX", "PERLU CEK") for x in c.dipakai(folder, tahap)):
        raise c.CatatanError("No notes need a redo in stage " + tahap)
    return tahap

def blok(folder, tahap):
    if tahap not in c.TAHAP:
        return "", []
    isi = c.dipakai(folder, tahap)
    if not isi:
        return "", []
    baris = ["K%d: %s | reason: %s | evidence: %s" % (
        x["nomor"], x["ringkasan"], x["alasan"], " ".join(x["bukti"].split())) for x in isi]
    teks = ("=== CORRECTION NOTES FOR THIS STAGE (approved by user) ===\n"
            "These are earlier analysis mistakes. Do not repeat them. They apply only to those claims.\n"
            "Still check against the CODE. If the CODE proves a note wrong, report it marked PREVIOUSLY REFUTED.\n"
            + "\n".join(baris)
            + "\n\nAt the end of your answer you MUST write one line per note:\n"
              "[[CATATAN]]\nK1: removed  (or)  K1: kept, because ...\n[[/CATATAN]]")
    return teks, [x["nomor"] for x in isi]

def periksa(hasil, folder, tahap, nomor):
    if not nomor:
        return hasil, []
    pola = r"\[\[CATATAN\]\](.*?)\[\[/CATATAN\]\]"
    jawab = "\n".join(re.findall(pola, hasil, re.S))
    bersih = re.sub(pola, "", hasil, flags=re.S).strip()
    baris = bersih.split("\n")
    ingat = []
    for x in c.dipakai(folder, tahap):
        n = x["nomor"]
        if n not in nomor:
            continue
        m = re.search(r"^\W*K%d\s*:\s*(.+)$" % n, jawab, re.M)
        if not m:
            ingat.append("K%d not answered by AI" % n)
        elif m.group(1).lower().startswith(("kept", "tetap")):
            ingat.append("K%d AI still reports: %s" % (n, m.group(1)[:300]))
        ids = re.findall(r"\b[A-Z][A-Z0-9]{0,5}(?:-[A-Z0-9]{1,6})+\b", x["ringkasan"])
        ada = [i for i in ids if re.search(r"\b%s\b" % i, bersih)]
        if ada:
            ingat.append("K%d: %s is still mentioned, check" % (n, ", ".join(ada)))
            continue
        nama = re.findall(r"function\s+(\w+)", x["bukti"])
        kata = [k for k in KATA if k in x["ringkasan"].lower()]
        for i in range(len(baris)):
            jendela = " ".join(baris[i:i + 3]).lower()
            kena = [f for f in nama if re.search(r"\b%s\b" % f.lower(), jendela)]
            if kena and any(k in jendela for k in kata):
                ingat.append("K%d: %s with a similar claim is still mentioned, check" % (n, kena[0]))
                break
    return bersih, ingat

def _hash(folder, tahap):
    p = os.path.join(folder, tahap + ".md")
    if not os.path.isfile(p):
        return None
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

def _muat_basi(folder):
    p = os.path.join(folder, "basi.json")
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        assert isinstance(data, dict)
        return data
    except Exception:
        raise c.CatatanError("basi.json is corrupt, not changed")

def selesai(folder, tahap, nomor):
    data = _muat_basi(folder)
    data.pop(tahap, None)
    if nomor:
        c.tandai_diulang(folder, tahap, nomor)
        for s in SESUDAH[tahap]:
            h = _hash(folder, s)
            if h:
                data[s] = {"hash": h, "karena": tahap}
    p = os.path.join(folder, "basi.json")
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(p + ".tmp", p)

def basi(folder):
    return sorted(s for s, v in _muat_basi(folder).items() if _hash(folder, s) == v["hash"])


def blok_laporan(folder):
    daftar = []
    for t in c.TAHAP:
        for x in c.dipakai(folder, t):
            daftar.append((t, x))
    if not daftar:
        return "", []
    try:
        sidik = c._sidik(c._kode(folder))
    except Exception:
        sidik = None
    baris = []
    for t, x in daftar:
        cap = " [CODE CHANGED]" if sidik and x["sidik"] != sidik else ""
        baris.append("%s/K%d | %s%s | %s | reason: %s | evidence: %s" % (
            t, x["nomor"], x["status"], cap, x["ringkasan"], x["alasan"],
            " ".join(x["bukti"].split())))
    teks = ("=== USER CORRECTION NOTES (all stages) ===\n"
            "The claims below were refuted by the user. Do not list them as findings in the client report.\n"
            "Still check against the CODE. If the CODE proves a note wrong, report it marked PREVIOUSLY REFUTED.\n"
            + "\n".join(baris))
    belum = ["%s/K%d" % (t, x["nomor"]) for t, x in daftar if x["status"] == "BELUM DIFIX"]
    return teks, belum

def periksa_laporan(hasil, folder):
    baris = hasil.split("\n")
    ingat = []
    for t in c.TAHAP:
        for x in c.dipakai(folder, t):
            lab = "%s/K%d" % (t, x["nomor"])
            ids = re.findall(r"\b[A-Z][A-Z0-9]{0,5}(?:-[A-Z0-9]{1,6})+\b", x["ringkasan"])
            ada = [i for i in ids if re.search(r"\b%s\b" % i, hasil)]
            if ada:
                ingat.append("%s: %s is still mentioned in the report, check" % (lab, ", ".join(ada)))
                continue
            nama = re.findall(r"function\s+(\w+)", x["bukti"])
            kata = [k for k in KATA if k in x["ringkasan"].lower()]
            for i in range(len(baris)):
                jendela = " ".join(baris[i:i + 3]).lower()
                kena = [f for f in nama if re.search(r"\b%s\b" % f.lower(), jendela)]
                if kena and any(k in jendela for k in kata):
                    ingat.append("%s: %s with a similar claim is still mentioned in the report, check" % (lab, kena[0]))
                    break
    return ingat
