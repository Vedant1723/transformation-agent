"""Samples that are not written out: "....", "…", "etc" and the like stand for more items of a list, more fields, or a long value such as
a digital signature. The field stays, without a value. What only says "and so on" is left out, so that the rest can be read.
"""
import re
from difflib import SequenceMatcher

LABEL = 'left out “....”, which stands for something that is not shown'
DOTS = r'(?:\.(?:[ \t]*\.)+|…(?:[ \t]*[.…])*)'
_RULE = r'(?:-{3,}|_{3,}|\*{3,}|~{3,})'
_MORE = r'(?:etc\b\.*|and so on\b\.*|so on\b\.*|and more\b\.*|more items\b\.*|more\b\.*)'
ONLY = re.compile(rf'\s*[\[(<{{]?\s*{DOTS}\s*[\])>}}]?\s*')
_TOKEN = re.compile(rf'("(?:\\.|[^"\\])*")|(\s+)|([{{}}\[\]:,])|((?:{DOTS}|{_RULE})(?![^\s"{{}}\[\]:,])|<\s*{DOTS}\s*>|{_MORE}(?=\s*[\]}},]))|([^\s"{{}}\[\]:,]+)', re.S | re.I)
# "signature": "MIIBIjANBg....   without the quote that ends it, on the last line of the value.
OPEN = re.compile(rf'(?m)^([ \t]*[{{,]?[ \t]*"[^"\n]{{1,80}}"[ \t]*:[ \t]*"[^"\n]{{0,4000}}?)(?<![.…])([.…]{{2,}}+|…)([ \t]*,?[ \t]*)$(?=\s*["}}\]])')


def closed_quotes(text):
    """The missing quote after a value that ends in dots, in the place of the last dot, so that nothing moves."""
    return OPEN.sub(lambda m: m[1] + m[2][:-1] + '"' + m[3], text) if '..' in text or '…' in text else text


def json_text(text):
    """JSON text without the signs for more. As a value they are an empty text, elsewhere nothing. The commas around them are put right."""
    tokens = [(found.lastindex, found[0]) for found in _TOKEN.finditer(text)]
    signs = [at for at, (kind, _) in enumerate(tokens) if kind != 2]
    for place, at in enumerate(signs):
        # {…} "...." ] is an item without a comma before it.
        if tokens[at][0] == 1 and ONLY.fullmatch(tokens[at][1][1:-1]) and not any(tokens[signs[beside]][1] == ':' for beside in (place - 1, place + 1) if 0 <= beside < len(signs)):
            tokens[at] = (4, tokens[at][1])
    if not any(kind == 4 for kind, _ in tokens):
        return text
    out, before, inside = [], '', []  # before: the last sign that counts. inside: the brackets that are open.
    for kind, said in tokens:
        if kind == 4:
            if before == ':':
                kind, said = 1, '""'
            elif before == 'word' and re.match(r'[A-Za-z]', said):
                kind = 5  # "one or more": part of a value without quotes.
            else:
                out.append((3, ','))
                continue
        out.append((kind, said))
        if kind != 2:
            before = said if kind == 3 else 'text' if kind == 1 else 'word'
    result, held, before = [], None, ''
    for kind, said in out:
        if kind == 2:
            result.append(said)
        elif said == ',' and kind == 3:
            held = len(result) if held is None else held
        else:
            opens = kind in (1, 5) or said in '{['
            if held is not None and opens and before not in ('', '{', '[', ':'):
                result.insert(held, ',')
            held = None
            result.append(said)
            before = said if kind == 3 else 'value'
    return ''.join(result)


def tidy(value):
    """A value without fields and items that are only dots. A text of dots is an empty one."""
    if isinstance(value, dict):
        return {key: tidy(child) for key, child in value.items() if not ONLY.fullmatch(str(key))}
    if isinstance(value, list):
        return [tidy(child) for child in value if not (isinstance(child, str) and ONLY.fullmatch(child)) and not (isinstance(child, dict) and child and all(ONLY.fullmatch(str(key)) for key in child))]
    return '' if isinstance(value, str) and ONLY.fullmatch(value) else value


def without_blanks(value):
    """A list without the empty objects that {....} leaves beside its written items."""
    if isinstance(value, dict):
        return {key: without_blanks(child) for key, child in value.items()}
    if isinstance(value, list):
        return [without_blanks(child) for child in value if child != {} or not any(value)]
    return value


# ---------------------------------------------------------------- XML

_BETWEEN = re.compile(rf'(>)(\s*)(?:(?:\[\s*)?(?:{DOTS}|{_RULE})(?:\s*\])?\s*)+(?=<)')
_AFTER = re.compile(rf'(</[^<>]{{1,120}}>|/>)(\s*){_MORE}\s*(?=<)', re.I)
_TAG_OF_DOTS = re.compile(rf'<\s*/?\s*{DOTS}\s*/?\s*>')
_IN_TAG = re.compile(rf'(<[A-Za-z_][^<>"]{{0,200}}(?:"[^"<>]*"[^<>"]{{0,200}}){{0,30}}?)\s{DOTS}\s*(?=/?>)')
_ATTRIBUTE = re.compile(rf'(=\s*")\s*{DOTS}\s*(?=")')
_TAGS = re.compile(r'<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<(/?)([A-Za-z_][\w.:-]*)((?:\s(?:[^<>"\']|"[^"]*"|\'[^\']*\')*)?)>')
# Tags of web pages, which are not closed either. They are no message of a partner.
_PAGE = {'input', 'area', 'source', 'form', 'label', 'section', 'map', 'picture', 'svg', 'select', 'option', 'button', 'img', 'br', 'hr', 'link', 'meta', 'video', 'audio', 'nav', 'main', 'article', 'textarea', 'canvas', 'iframe', 'path', 'a'}
MOST = 8  # Tags that are put right in one sample. With more of them it is no sample of ours to repair.


def xml_text(text):
    """XML without the signs for more: between elements, as an element of their own, in a tag, or as all that an element holds."""
    if '..' not in text and '…' not in text and '. .' not in text and not re.search(rf'>\s*(?:{_RULE}|{_MORE})\s*<', text, re.I):
        return text
    text = _BETWEEN.sub(r'\1\2', _TAG_OF_DOTS.sub('', text))
    return _ATTRIBUTE.sub(r'\1', _IN_TAG.sub(r'\1', _AFTER.sub(r'\1\2', text)))


def _alike(one, other):
    one, other = (re.sub(r'[^a-z0-9]', '', n.lower()) for n in (one, other))
    return one == other or min(len(one), len(other)) > 4 and SequenceMatcher(None, one, other).ratio() >= .85


def close_tags(text):
    """(XML in which every element is closed, the names that were put right), or None when it is not clear how."""
    open_, never, out, at, fixed = [], [], [], 0, []
    tags = [m for m in _TAGS.finditer(text) if m[2]]
    if any(m[2] in _PAGE for m in tags):
        return None
    for m in tags:
        if not m[1]:
            if not m[3].rstrip().endswith('/'):
                open_.append(m)
            continue
        place = next((i for i in range(len(open_) - 1, -1, -1) if open_[i][2] == m[2]), None)
        if place is None:
            if not open_ or not _alike(open_[-1][2], m[2]):
                return None
            out.append((m.start(), m.end(), f'</{open_.pop()[2]}>'))  # </meternumber> for <meterNumber>
            fixed.append(m[2])
            continue
        never += [(one, m.start()) for one in reversed(open_[place + 1:])]
        del open_[place:]
    never += [(one, len(text)) for one in reversed(open_)]
    for one, end in never:
        value = re.compile(r'\s*[^\s<][^<]*').match(text, one.end())
        # An element with a value ends behind it, any other one where the element around it ends.
        place = one.end() + len(value[0].rstrip()) if value else end
        out.append((place, place, f'</{one[2]}>'))
        fixed.append(one[2])
    if len(fixed) > MOST:
        return None
    pieces = []
    for start, end, said in sorted(out, key=lambda piece: piece[0]):
        pieces += [text[at:start], said]
        at = end
    return ''.join(pieces) + text[at:], list(dict.fromkeys(fixed))


def cut_off(text, start, first):
    """Where an XML sample ends whose last tags are missing, or None when this is no sample. first: the end of its first tag."""
    end, leaves, value, last = first, 0, False, None
    for tag in _TAGS.finditer(text, first, first + 20_000):
        gap = text[end:tag.start()]
        said = gap.strip()
        if said and not (last and not last[1] and tag[1]) and not re.fullmatch(rf'(?:{DOTS}|\s)+', said):
            break
        if said and '\n\n' in gap:
            break
        leaves += bool(tag[1] and last and not last[1] and last[2] == tag[2])
        end, last = tag.end(), tag if tag[2] else last
    if leaves < 2:
        return None
    rest = re.compile(r'[ \t]*[^\s<][^<\n]*').match(text, end) if last is not None and not last[1] and not last[0].endswith('/>') else None
    return rest.end() if rest else end
