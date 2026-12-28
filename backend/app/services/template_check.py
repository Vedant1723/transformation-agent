"""What running a live template shows: a different made-up value goes into every input field, and where each comes out says what the template maps.

check() confirms with it what was read. trace() learns with it from a template that cannot be read."""
import logging
import re

import httpx
from lxml import etree

from app.core.observability import quietly
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from app.transformations.payload_generator import written_out
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_reader import fields_in


# With these the renderer itself cannot be used. Any other error is about the template and the values it got.
DOWN = (401, 403, 404, 429, 502, 503, 504)


def _parts(name):
    return [int(p) if p.isdigit() else p for p in re.findall(r'(?:\{[^}]*\})?[^.{}]+', name)]


def _tree(values):
    """{name: value} as the nested object it came from."""
    top = {}
    for name, value in values.items():
        node, parts = top, _parts(name)
        for part, after in zip(parts, parts[1:]):
            empty = [] if isinstance(after, int) else {}
            if isinstance(node, list):
                while len(node) <= part:
                    node.append(empty)
                node = node[part]
            else:
                node = node.setdefault(str(part), empty)
        if isinstance(node, list):
            node.append(value)
        elif isinstance(node, dict):
            node[str(parts[-1])] = value
    return top


def _xml(value, tag):
    node = etree.Element(tag)
    for name, child in (value.items() if isinstance(value, dict) else ()):
        if name.startswith('@'):
            node.set(name[1:], str(child))
            continue
        for item in child if isinstance(child, list) else [child]:
            node.append(_xml(item, name))
    if not isinstance(value, dict):
        node.text = str(value)
    return node


def _run(template, direction, source_format, target_format, values):
    """(format, {output field: (shape, text)}) of the template with these input values, or None when it cannot be run with them.

    Raises httpx.HTTPError when the renderer cannot be used."""
    apart = lambda top: {name.split('.', 1)[1]: v for name, v in values.items() if name.startswith(top + '.')}
    body = {name: v for name, v in values.items() if not name.startswith(('headers.', 'addProps.'))}
    try:
        tree = _tree(body)
        if source_format == 'XML':
            if len(tree) != 1:
                return None
            (tag, inner), = tree.items()
            tree = etree.tostring(_xml(inner, tag), encoding='unicode')
        # Made-up values do not suit every template, so one that cannot be rendered with them is no error. Whoever runs many says when the renderer is down.
        with quietly(logging.ERROR):
            rendered = FreeMarkerRuntimeClient().execute(correct_bare_references(template)[0], tree, direction, additionalProperties=apart('addProps'), headers=apart('headers'),
                                                         source_format=source_format, target_format=target_format)
        return fields_in(rendered['output'], target_format) if rendered.get('success') else None
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in DOWN and 'incompatible' not in str(exc):
            raise
        return None  # It answered: it is this template that it cannot run.
    except httpx.HTTPError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, etree.XMLSyntaxError):
        return None


def check(template, side):
    """'same' when every value comes out where the reader said, 'different' when one does not, None when this template cannot tell.

    Only made-up numbers are sent, never a saved sample."""
    values = {name: str(70_000_000 + 1313 * n) for n, name in enumerate(side['sources'], 1)}
    ran = _run(template, side['direction'], side['source_format'], side['target_format'], values)
    if not ran:
        return None
    found = False
    for target, source in side['fields'].items():
        text = ran[1].get(target, ('', ''))[1]
        came = {name for name, value in values.items() if value in text}
        if source in came or source.startswith('@'):
            found = found or source in came
        elif came:
            return 'different'
    return 'same' if found else None


def _compared(template, name):
    """The first text or number that the template compares this field with, such as 00 in <#if body.status == "00">."""
    last = re.escape(re.sub(r'^\{[^}]*\}', '', str(_parts(name)[-1])))
    value = r'(?:"([^"]*)"|\'([^\']*)\'|(\d+))'
    found = re.search(rf'\b{last}\b[^<>&|=]{{0,40}}==\s*{value}', template) or re.search(rf'<#switch\s[^>]*\b{last}\b[^>]*>[^<]*<#case\s+{value}', template)
    return next((v for v in found.groups() if v is not None), None) if found else None


def trace(template, direction, source_format, target_format, given):
    """{'fields', 'shape', 'format'} found by running the template: every input field gets a different made-up value, and what comes out shows where it went.

    `given` has the names and says what type each has; its values are not sent. The template runs twice when it compares fields with texts:
    once with those texts, for its main branch, and once without. None when nothing can be learned this way."""
    text = written_out(template)
    unique = {name: value if isinstance(value, bool) else type(value)(70_000_000 + 1313 * n) if isinstance(value, (int, float)) else str(70_000_000 + 1313 * n)
              for n, (name, value) in enumerate(given.items(), 1)}
    texts = {name: type(unique[name])(found) if isinstance(unique[name], int) and found.isdigit() else found
             for name, found in ((name, _compared(text, name)) for name in unique if not isinstance(unique[name], bool)) if found is not None}
    came, shape, fmt = {}, set(), target_format
    for compared in ([texts] if texts else []) + [{}]:
        ran = _run(template, direction, source_format, target_format, {**unique, **compared})
        if not ran:
            continue
        fmt = ran[0]
        tell = {name: str(value) for name, value in unique.items() if name not in compared and not isinstance(value, bool)}
        for target, (form, written) in ran[1].items():
            shape.add(form)
            # 70,001,313 is a number with separators; a shortened one still has its last digits.
            digits = re.sub(r'(?<=\d)[,\u00a0](?=\d{3})', '', written)
            names = {name for name, value in tell.items() if value in digits} or {name for name, value in tell.items() if len(digits) >= 6 and digits.isdigit() and value.endswith(digits)}
            if names:
                came.setdefault(target, set()).update(names)
    fields = {target: names.pop() for target, names in came.items() if len(names) == 1}
    if not fields or all(target == source or target.endswith('.' + source) or source.endswith('.' + target) for target, source in fields.items()) and len(fields) == len(shape) == len(given):
        return None  # Nothing came out, or everything as it went in.
    return {'fields': fields, 'shape': sorted(shape), 'format': fmt}
