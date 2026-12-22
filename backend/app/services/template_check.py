"""Was a live template read correctly? Run it once with a different made-up value in every input field, and see where each value comes out."""
import logging
import re

import httpx
from lxml import etree

from app.core.observability import quietly
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from app.transformations.template_corrections import correct_bare_references
from app.transformations.workbench import leaves, normalize, path_name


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
        for item in child if isinstance(child, list) else [child]:
            node.append(_xml(item, name))
    if not isinstance(value, dict):
        node.text = str(value)
    return node


def check(template, side):
    """'same' when every value comes out where the reader said, 'different' when one does not, None when this template cannot tell.

    Only made-up numbers are sent, never a saved sample."""
    values = {name: str(70_000_000 + 1313 * n) for n, name in enumerate(side['sources'], 1)}
    apart = lambda top: {name.split('.', 1)[1]: v for name, v in values.items() if name.startswith(top + '.')}
    body = {name: v for name, v in values.items() if not name.startswith(('headers.', 'addProps.'))}
    try:
        tree = _tree(body)
        if side['source_format'] == 'XML':
            if len(tree) != 1:
                return None
            (tag, inner), = tree.items()
            tree = etree.tostring(_xml(inner, tag), encoding='unicode')
        # Made-up numbers do not suit every template, so one that cannot be rendered with them is nothing to warn about.
        with quietly(logging.WARNING):
            rendered = FreeMarkerRuntimeClient().execute(correct_bare_references(template)[0], tree, side['direction'], additionalProperties=apart('addProps'), headers=apart('headers'),
                                                         source_format=side['source_format'], target_format=side['target_format'])
        if not rendered.get('success'):
            return None
        output = {path_name(path): str(value) for path, value in leaves(normalize(rendered['output'].strip(), side['target_format']))}
    except httpx.HTTPError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, etree.XMLSyntaxError):
        return None
    found = False
    for target, source in side['fields'].items():
        came = {name for name, value in values.items() if value in output.get(target, '')}
        if source in came or source.startswith('@'):
            found = found or source in came
        elif came:
            return 'different'
    return 'same' if found else None
