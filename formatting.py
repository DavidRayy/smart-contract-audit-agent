import logging
import re


def _strip_internal_markers(text: str) -> str:
    import re as _re
    return _re.sub(r"^_\(processed via fallback[^)]*\)_\n\n", "", text)


def markdown_to_html(text: str) -> str:
    table_blocks = []
    def _store_table(table_text_raw):
        import textwrap
        rows = table_text_raw.split("\n")
        parsed_rows = []
        sep_indices = []
        for idx, row in enumerate(rows):
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            non_empty = [c for c in cells if c != ""]
            if non_empty and all(re.fullmatch(r":?-{1,}:?", c) for c in non_empty):
                sep_indices.append(idx)
            parsed_rows.append(cells)
        ncols = max(len(r) for r in parsed_rows) if parsed_rows else 0
        for r in parsed_rows:
            while len(r) < ncols:
                r.append("")
        MAX_COL_WIDTH = 24
        natural_widths = [0] * ncols
        for idx, r in enumerate(parsed_rows):
            if idx in sep_indices:
                continue
            for i in range(ncols):
                natural_widths[i] = max(natural_widths[i], len(r[i]))
        widths = [min(max(w, 3), MAX_COL_WIDTH) for w in natural_widths]
        out_lines = []
        for idx, r in enumerate(parsed_rows):
            if idx in sep_indices:
                line = "|" + "|".join("-" * (widths[i] + 2) for i in range(ncols)) + "|"
                out_lines.append(line)
                continue
            wrapped_cells = []
            for i in range(ncols):
                cell_text = r[i]
                if len(cell_text) <= widths[i]:
                    wrapped_cells.append([cell_text])
                else:
                    wrapped_cells.append(textwrap.wrap(cell_text, width=widths[i]) or [""])
            max_sublines = max(len(wc) for wc in wrapped_cells)
            for sub_i in range(max_sublines):
                parts = []
                for i in range(ncols):
                    wc = wrapped_cells[i]
                    piece = wc[sub_i] if sub_i < len(wc) else ""
                    parts.append(piece.ljust(widths[i]))
                out_lines.append("| " + " | ".join(parts) + " |")
        MAX_PRE_CHARS = 3000
        escaped_lines = [
            line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            for line in out_lines
        ]
        groups = []
        current = []
        current_len = 0
        for line in escaped_lines:
            line_len = len(line) + 1
            if current and current_len + line_len > MAX_PRE_CHARS:
                groups.append(current)
                current = []
                current_len = 0
            current.append(line)
            current_len += line_len
        if current:
            groups.append(current)
        placeholders = []
        for g in groups:
            html_block = "<pre>" + "\n".join(g) + "</pre>"
            table_blocks.append(html_block)
            placeholders.append(f"\x00TBL{len(table_blocks)-1}\x00")
        return "\n".join(placeholders)

    fence_blocks = []
    def _fence_html(part):
        code = part[3:-3]
        if "\n" in code:
            first_line, rest = code.split("\n", 1)
            if first_line.strip().isalnum() and len(first_line.strip()) < 20:
                code = rest
        code = code.strip("\n")
        code = code.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        MAXC = 3000
        if len(code) <= MAXC:
            return "<pre>" + code + "</pre>"
        groups, current, cur_len = [], [], 0
        for cline in code.split("\n"):
            n = len(cline) + 1
            if current and cur_len + n > MAXC:
                groups.append(current)
                current, cur_len = [], 0
            current.append(cline)
            cur_len += n
        if current:
            groups.append(current)
        return "\n".join("<pre>" + "\n".join(g) + "</pre>" for g in groups)
    _fparts = re.split(r'(```.*?```)', text, flags=re.DOTALL)
    _buf = []
    for _fp in _fparts:
        if len(_fp) >= 6 and _fp.startswith("```") and _fp.endswith("```"):
            fence_blocks.append(_fence_html(_fp))
            _buf.append(f"\x00FNC{len(fence_blocks)-1}\x00")
        else:
            _buf.append(_fp)
    text = "".join(_buf)
    lines = text.split("\n")
    in_table = False
    table_lines = []
    result_lines = []
    for line in lines:
        stripped = line.strip()
        if "|" in stripped and (stripped.startswith("|") or stripped.endswith("|")):
            in_table = True
            table_lines.append(line)
        elif in_table:
            table_text = "\n".join(table_lines)
            result_lines.append(_store_table(table_text))
            table_lines = []
            in_table = False
            result_lines.append(line)
        else:
            result_lines.append(line)
    if table_lines:
        table_text = "\n".join(table_lines)
        result_lines.append(_store_table(table_text))
    text = "\n".join(result_lines)

    parts = re.split(r'(```.*?```)', text, flags=re.DOTALL)
    out = []
    for part in parts:
        if part.startswith("```") and part.endswith("```"):
            code = part[3:-3]
            if "\n" in code:
                first_line, rest = code.split("\n", 1)
                if first_line.strip().isalnum() and len(first_line.strip()) < 20:
                    code = rest
            code = code.strip("\n")
            code = code.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            MAX_PRE_CHARS_CODE = 3000
            if len(code) <= MAX_PRE_CHARS_CODE:
                out.append(f"<pre>{code}</pre>")
            else:
                code_lines = code.split("\n")
                groups = []
                current = []
                current_len = 0
                for cline in code_lines:
                    cline_len = len(cline) + 1
                    if current and current_len + cline_len > MAX_PRE_CHARS_CODE:
                        groups.append(current)
                        current = []
                        current_len = 0
                    current.append(cline)
                    current_len += cline_len
                if current:
                    groups.append(current)
                for g in groups:
                    out.append("<pre>" + "\n".join(g) + "</pre>")
        else:
            escaped = part.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            code_spans = []
            def _store_code(m):
                code_spans.append(f"<code>{m.group(1)}</code>")
                return f"\x00CODE{len(code_spans)-1}\x00"
            escaped = re.sub(r"`([^`\x00]+?)`", _store_code, escaped)
            escaped = re.sub(r"(?<![\w*])\*\*(?=\S)(.+?)(?<=\S)\*\*(?![\w*])", r"<b>\1</b>", escaped)
            escaped = re.sub(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])", r"<i>\1</i>", escaped)
            escaped = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", escaped, flags=re.MULTILINE)
            for i, code_html in enumerate(code_spans):
                escaped = escaped.replace(f"\x00CODE{i}\x00", code_html)
            out.append(escaped)
    result = "".join(out)

    for i, html_block in enumerate(table_blocks):
        result = result.replace(f"\x00TBL{i}\x00", html_block)

    for i, html_block in enumerate(fence_blocks):
        result = result.replace(f"\x00FNC{i}\x00", html_block)
    return result


def chunk_send(text, limit=3900):
    if len(text) <= limit:
        return [text]
    _tag = re.compile(r"</?(pre|b|i|code)>")
    def _open_tags(s):
        st = []
        for t in _tag.finditer(s):
            if t.group(0).startswith("</"):
                if st and st[-1] == t.group(1):
                    st.pop()
            else:
                st.append(t.group(1))
        return st
    chunks = []
    remaining = text
    while len(remaining) > limit:
        cut = -1
        search_end = limit
        while True:
            nl = remaining.rfind("\n", 0, search_end)
            if nl <= 0:
                break
            if not _open_tags(remaining[:nl]):
                cut = nl
                break
            search_end = nl
        if cut > 0:
            chunks.append(remaining[:cut])
            remaining = remaining[cut:].lstrip("\n")
            continue
        cut = max(limit - 40, limit // 2)
        head = remaining[:cut]
        lt = head.rfind("<")
        if lt > head.rfind(">"):
            head = head[:lt]
        amp = head.rfind("&")
        if amp != -1 and ";" not in head[amp:]:
            head = head[:amp]
        if not head:
            head = remaining[:cut]
        opened = _open_tags(head)
        chunks.append(head + "".join("</%s>" % x for x in reversed(opened)))
        remaining = "".join("<%s>" % x for x in opened) + remaining[len(head):]
    if remaining:
        chunks.append(remaining)
    return chunks or [text]


def html_balanced(s):
    stack = []
    for m in re.finditer(r"</?(pre|b|i|code)>", s):
        name = m.group(1)
        if m.group(0).startswith("</"):
            if not stack or stack[-1] != name:
                return False
            stack.pop()
        else:
            if name == "pre" and "pre" in stack:
                return False
            stack.append(name)
    return not stack


logger = logging.getLogger(__name__)

import re as _re_stripfmt


_TABLE_ROW_RE_STRIPFMT = _re_stripfmt.compile(r'^\s*\|(.+)\|\s*$')


_MD_EMPHASIS_RE_STRIPFMT = _re_stripfmt.compile(r'\*\*|\*|__|`')


def _clean_cell_stripfmt(s):
    s = _MD_EMPHASIS_RE_STRIPFMT.sub('', s)
    return s.strip()


def strip_audit_style_formatting(text):
    if not text:
        return text
    lines = text.split("\n")
    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if not _TABLE_ROW_RE_STRIPFMT.match(line):
            out.append(line)
            i += 1
            continue
        block = []
        while i < n and _TABLE_ROW_RE_STRIPFMT.match(lines[i]):
            block.append(lines[i])
            i += 1
        if len(block) < 2:
            out.extend(block)
            continue
        header_cells = [_clean_cell_stripfmt(c) for c in block[0].strip().strip('|').split('|')]
        is_sep = bool(_re_stripfmt.match(r'^[\s\-:|]+$', block[1].strip()))
        data_rows = block[2:] if is_sep else block[1:]
        narrative = []
        for row in data_rows:
            cells = [_clean_cell_stripfmt(c) for c in row.strip().strip('|').split('|')]
            parts = []
            for h, v in zip(header_cells, cells):
                if h and v and v not in ('-', '\u2014'):
                    parts.append(h + " " + v)
            if parts:
                narrative.append("- " + "; ".join(parts) + ".")
        out.append("(The data below is summarized as narrative, NOT a table:)")
        out.extend(narrative)
    return "\n".join(out)


async def safe_reply_html(message, text):
    import html as _h
    if not text or not text.strip():
        return
    if html_balanced(text):
        try:
            await message.reply_text(text, parse_mode="HTML")
            return
        except Exception as e:
            if not any(c.__name__ == "BadRequest" for c in type(e).__mro__):
                raise
            logger.warning("PATCH1 fallback plain: Telegram menolak HTML: " + str(e)[:200])
    else:
        logger.warning("PATCH1 fallback plain: unbalanced HTML (len=" + str(len(text)) + ")")
    plain = _h.unescape(re.sub(r"</?(?:pre|b|i|code)>", "", text))
    if not plain.strip():
        plain = "(kosong)"
    for i in range(0, len(plain), 4000):
        await message.reply_text(plain[i:i + 4000])
