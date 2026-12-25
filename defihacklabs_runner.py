
import paths as _paths
import re
import os

README_PATH = _paths.DEFIHACKLABS_README
MAX_RESULTS_PER_CATEGORY = 3

CATEGORY_KEYWORDS = {
    "access control": ["access control", "missing caller check", "unauthorized", "privilege"],
    "business logic": ["business logic"],
    "oracle manipulation": ["oracle", "price manipulation", "spot.price", "spot price"],
    "flash loan": ["flash loan", "flashloan"],
    "arithmetic": ["overflow", "underflow", "unit mismatch", "rounding"],
    "cross-chain": ["bridge", "cross-chain", "cross chain"],
    "reentrancy": ["reentran"],
    "insecure randomness": ["randomness", "rng", "predictable rng"],
    "proxy": ["uninitialized proxy", "proxy"],
    "signature": ["signature"],
    "input validation": ["input validation", "insufficient validation"],
    "unchecked external call": ["external call", "unchecked call", "unchecked return"],
    "overflow": ["overflow", "underflow"],
    "dos": ["denial of service", "denial-of-service", "griefing"],
    "governance": ["governance"],
}

ENTRY_PATTERN = re.compile(
    r"###\s+(\d{8})\s+(.+?)\s*-\s*(.+?)\n"
    r".*?Lost:\s*(.+?)\n"
    r".*?\[([^\]]+\.sol)\]\(([^)]+)\)",
    re.DOTALL,
)


def _parse_entries(readme_text: str) -> list[dict]:
    entries = []
    for match in ENTRY_PATTERN.finditer(readme_text):
        date, name, category_desc, lost, sol_name, sol_path = match.groups()
        entries.append({
            "date": date,
            "name": name.strip(),
            "category_desc": category_desc.strip(),
            "lost": lost.strip(),
            "sol_name": sol_name.strip(),
            "sol_path": sol_path.strip(),
        })
    return entries


def _match_category(entry: dict, keywords: list[str]) -> bool:
    text = (entry["category_desc"] + " " + entry["name"]).lower()
    return any(kw.lower() in text for kw in keywords)


def run(categories: list[str], audit_id: str) -> str:
    if not os.path.exists(README_PATH):
        return "DEFIHACKLABS FAILED: README.md not found on the server."

    if not categories:
        return "No categories from SCOPE to match - DeFiHackLabs references are empty."

    try:
        with open(README_PATH, "r", encoding="utf-8") as f:
            readme_text = f.read()
    except Exception as exc:
        return f"DEFIHACKLABS FAILED: {exc}"

    entries = _parse_entries(readme_text)
    if not entries:
        return "DEFIHACKLABS FAILED: parsing README.md produced no entries - the format may have changed, please recheck."

    lines = []
    for cat in categories:
        cat_key = cat.strip().lower()
        keywords = _keywords_for(cat_key)
        if not keywords:
            lines.append(f"[{cat}] No keyword mapping for this category.")
            continue

        matches = [e for e in entries if _match_category(e, keywords)]
        matches = matches[:MAX_RESULTS_PER_CATEGORY]

        if not matches:
            lines.append(f"[{cat}] No matching historical cases found.")
            continue

        lines.append(f"[{cat}] Found {len(matches)} relevant historical cases:")
        for m in matches:
            lines.append(
                f"  - {m['date']} {m['name']} ({m['category_desc']}), "
                f"Lost: {m['lost']}, PoC: {m['sol_path']}"
            )

    if not lines:
        return "No DeFiHackLabs search results for the given categories."

    return "DeFiHackLabs historical exploit references:\n" + "\n".join(lines)


_SEP = re.compile(r"^\s*\|[\s:|\-]*-{3,}[\s:|\-]*$")
_SIGNIF = ("tinggi", "kritis", "prioritas", "sedang", "high", "critical", "priority", "medium")
_MARKUP = re.compile(r"[*`_]+")
_PAREN = re.compile(r"\([^)]*\)")
_PREFIX = re.compile(r"^\s*SC\s*\d+\s*(?::\s*\d{4})?\s*[:\-.]?\s*", re.IGNORECASE)
_NUM = re.compile(r"^(?:\d+|[Ss][Cc]\d{1,2}(?::\d{4})?|[A-Za-z]{2,6})$")
_ALIAS = [
    (r"access control", "access control"),
    (r"business logic", "business logic"),
    (r"oracle", "oracle manipulation"),
    (r"flash\s*loan", "flash loan"),
    (r"input validation", "input validation"),
    (r"external call", "unchecked external call"),
    (r"overflow|underflow", "overflow"),
    (r"arithmetic|rounding|precision", "arithmetic"),
    (r"cross[- ]?chain|bridge", "cross-chain"),
    (r"reentran", "reentrancy"),
    (r"random", "insecure randomness"),
    (r"proxy|upgrad", "proxy"),
    (r"signature", "signature"),
    (r"\bdos\b|denial|griefing", "dos"),
    (r"governance|\bgov\b", "governance"),
]


def _clean_name(raw):
    s = _MARKUP.sub("", raw)
    s = _PAREN.sub(" ", s)
    s = _PREFIX.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def _keywords_for(cat_key):
    keys = [cat_key] if cat_key in CATEGORY_KEYWORDS else []
    for pat, key in _ALIAS:
        if key in CATEGORY_KEYWORDS and key not in keys and re.search(pat, cat_key):
            keys.append(key)
    out = []
    for k in keys:
        for w in CATEGORY_KEYWORDS[k]:
            if w not in out:
                out.append(w)
    return out


def _extract_categories_raw(scope_text: str) -> list[str]:
    if not isinstance(scope_text, str):
        return []
    lines = scope_text.splitlines()
    has_head = any(l.lstrip().startswith("#") and "owasp" in l.lower() for l in lines)
    active = not has_head
    found = []
    for n, line in enumerate(lines):
        s = line.strip()
        if s.startswith("#"):
            if has_head:
                active = "owasp" in s.lower()
            continue
        if not active or not s.startswith("|"):
            continue
        if _SEP.match(s):
            if found and found[-1][0] == n - 1:
                found.pop()
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 3:
            continue
        if not _NUM.match(_MARKUP.sub("", cells[0]).strip()):
            continue
        name = _clean_name(cells[1])
        if name and any(k in cells[2].lower() for k in _SIGNIF):
            found.append((n, name))
    out, seen = [], set()
    for _, name in found:
        if name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


_CAT_HEADER_WORDS = frozenset((
    "kategori", "category", "categories", "nama kategori", "category name",
    "kategori owasp", "owasp category", "kategori risiko", "risk category",
    "no", "no.", "#", "nama", "name", "status", "relevansi", "relevance",
))
_CAT_MARKER_RE = re.compile(r"klaim[-_ ]*dihapus", re.I)
_CAT_MAXLEN = 80


def _cat_norm(s):
    s = s.replace("\r", " ").replace(chr(160), " ")
    s = re.sub(r"[*`_~]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _cat_valid(name):
    if not isinstance(name, str):
        return False
    n = _cat_norm(name)
    if not n or len(n) > _CAT_MAXLEN:
        return False
    if _CAT_MARKER_RE.search(name) or _CAT_MARKER_RE.search(n):
        return False
    if n.lower().rstrip(":") in _CAT_HEADER_WORDS:
        return False
    if not re.search(r"[A-Za-z]{2,}", n):
        return False
    if re.fullmatch(r"\[[^\]]*\]", n):
        return False
    return True


def _filter_categories(cats):
    out, seen = [], set()
    for c in cats or []:
        if not _cat_valid(c):
            continue
        n = _cat_norm(c)
        k = n.lower()
        if k not in seen:
            seen.add(k)
            out.append(n)
    return out


def extract_categories_from_scope(scope_text: str) -> list[str]:
    return _filter_categories(_extract_categories_raw(scope_text))
