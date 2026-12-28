"""Conditions as data, checked and written as FreeMarker. Nobody can put FreeMarker of their own into them.

    {'target': 'status', 'branches': [branch, …], 'else': 'FAILED'}
    branch: {'field': 'responseCode', 'operator': 'eq', 'value': '00', 'then': 'SUCCESS'}

What is written can also come from a field: 'from': 'payer.phone' in a branch, and 'else_from' for the rest, with 'format' and 'else_format' for how it
is written. A branch can ask for more than one thing: 'also': [{'field', 'operator', 'value'}, …], all of them, or any one of them with 'any': True.
"""
import math
import re
from decimal import Decimal

OPERATORS = {'eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'not_in', 'exists', 'not_exists', 'starts'}
TEST = {'field', 'operator', 'value'}
BRANCH = TEST | {'then', 'from', 'format', 'also', 'any'}
RULE = {'target', 'branches', 'else', 'else_from', 'else_format'}
MOST_TESTS = 6


def tests(branch):
    """Everything that a branch asks for."""
    return [{k: branch[k] for k in TEST if k in branch}, *(branch.get('also') or [])]


def fields(rule):
    """Every input field that a rule asks for or writes, each once."""
    found = [name for branch in rule['branches'] for name in [*(test['field'] for test in tests(branch)), branch.get('from')]] + [rule.get('else_from')]
    return list(dict.fromkeys(name for name in found if name))


def renamed(rule, name_of):
    """The same rule with other names for its fields."""
    def one(test):
        return {**test, 'field': name_of(test['field'])}
    return {**rule, 'branches': [{**one(b), **({'from': name_of(b['from'])} if b.get('from') else {}), **({'also': [one(t) for t in b['also']]} if b.get('also') else {})} for b in rule['branches']],
            **({'else_from': name_of(rule['else_from'])} if rule.get('else_from') else {})}


def same_tests(one, other):
    asks = lambda rule: [([(t['field'], t['operator'], str(t.get('value', ''))) for t in tests(b)], bool(b.get('any'))) for b in rule['branches']]
    return asks(one) == asks(other)


def scalar(value):
    if isinstance(value, (dict, list)) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError('Condition values must be finite scalars.')


def check_test(test, sources=None):
    field, operator = test.get('field'), test.get('operator')
    if not isinstance(field, str) or not field or sources is not None and field not in sources:
        raise ValueError('Condition field must be an exact source leaf path.')
    if not isinstance(operator, str) or operator not in OPERATORS:
        raise ValueError('Unsupported condition operator.')
    if operator in ('exists', 'not_exists'):
        return
    if 'value' not in test:
        raise ValueError('Comparison branches require value.')
    value = test['value']
    if operator in ('in', 'not_in'):
        if not isinstance(value, list) or not 1 <= len(value) <= 50:
            raise ValueError('in/not_in requires 1 to 50 values.')
        for one in value:
            scalar(one)
        if any(one is None for one in value):
            raise ValueError('Use not_exists for missing values.')
    else:
        scalar(value)
        if value is None:
            raise ValueError('Use exists/not_exists for missing values.')
    if operator in ('gt', 'gte', 'lt', 'lte') and type(value) not in (int, float):
        raise ValueError('Numeric comparison operators require a numeric value.')


def check(rule, sources=None):
    """Raises ValueError for a rule that cannot be written."""
    branches = rule.get('branches')
    if not isinstance(branches, list) or not 1 <= len(branches) <= 10:
        raise ValueError('Provide 1 to 10 ordered branches per target.')
    for branch in branches:
        if not isinstance(branch, dict) or set(branch) - BRANCH or not {'field', 'operator'} <= set(branch) or not ('then' in branch or branch.get('from')):
            raise ValueError('Each branch requires field, operator and then; value is needed for comparisons.')
        also = branch.get('also') or []
        if not isinstance(also, list) or len(also) >= MOST_TESTS or any(not isinstance(one, dict) or set(one) - TEST for one in also):
            raise ValueError(f'A condition can ask for up to {MOST_TESTS} things.')
        for test in tests(branch):
            check_test(test, sources)
        scalar(branch.get('then'))
    scalar(rule.get('else'))
    for name in [branch.get('from') for branch in branches] + [rule.get('else_from')]:
        if name and (not isinstance(name, str) or sources is not None and name not in sources):
            raise ValueError('A condition can only write a field that the input has.')


def prepare(rules, sources, targets, fmt):
    prepared = {}
    for rule in rules:
        if set(rule) - RULE or not {'target', 'branches', 'else'} <= set(rule):
            raise ValueError('Each condition requires target, branches and else only.')
        target = rule['target']
        if not isinstance(target, str) or target not in targets:
            raise ValueError('Condition target must be an exact target leaf path.')
        path, sample = targets[target]
        if path in prepared:
            raise ValueError('Only one conditions entry is allowed per target.')
        check(rule, sources)
        for value, source in [(rule['else'], rule.get('else_from'))] + [(b.get('then'), b.get('from')) for b in rule['branches']]:
            if source:
                continue
            if fmt == 'ISO' and isinstance(value, str) and ('\n' in value or '\r' in value):
                raise ValueError('Textual ISO branch values must not contain line breaks.')
            if fmt == 'JSON' and value is not None:
                if isinstance(sample, bool) and not isinstance(value, bool):
                    raise ValueError('Boolean target branches require booleans or null.')
                if type(sample) in (int, float) and type(value) not in (int, float):
                    raise ValueError('Numeric target branches require numbers or null.')
                if isinstance(sample, str) and not isinstance(value, str):
                    raise ValueError('String target branches require strings or null.')
        prepared[path] = rule
    return prepared


def predicate(test, expression, literal, source_format, source_paths, numeric=None):
    """One comparison. A field that is missing or empty never fulfils one, except the one that asks for that.

    numeric: whether the input has a number in this field. FreeMarker writes 1500 as 1,500, so a number is never compared as a text."""
    def text(value):
        return str(value).lower() if isinstance(value, bool) else str(value)
    path = source_paths[test['field']]
    expr, op, number_here = expression(path), test['operator'], bool(numeric and numeric(test['field']))
    there = f'({expr})?has_content'
    if source_format == 'XML' and path[0] not in ('header', 'headers', 'addProps'):
        # An element that stands there with nothing in it is not there.
        there += f' && ({expr})?size == 1' + (f' && ({expr}?string)?has_content' if op in ('exists', 'not_exists') else '')
    if op == 'exists':
        return f'({there})'
    if op == 'not_exists':
        return f'!({there})'
    value = test['value']
    # 1,500 for a number and "1500" for a text: partners change between them, and both are 1500 here.
    left = expr + '?string' + ('?replace(",", "")' if number_here else '')
    if op in ('eq', 'ne') and number_here:
        value = text(value)
    if op in ('in', 'not_in'):
        found = '[' + ','.join(literal(text(v)) for v in value) + f']?seq_contains({left})'
        return f'({there} && ({"!(" + found + ")" if op == "not_in" else found}))'
    if op == 'starts':
        return f'({there} && {left}?starts_with({literal(text(value))}))'
    if type(value) in (int, float):
        there += f' && {left}?matches("[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?")'
        compare = {'eq': '==', 'ne': '!=', 'gt': 'gt', 'gte': 'gte', 'lt': 'lt', 'lte': 'lte'}[op]
        return f'({there} && ({left if number_here else expr}?number {compare} {format(Decimal(str(value)), "f")}))'
    return f'({there} && ({left}{" == " if op == "eq" else " != "}{literal(text(value))}))'


def whether(branch, expression, literal, source_format, source_paths, numeric=None):
    """Everything that a branch asks for, as one condition."""
    return (' || ' if branch.get('any') else ' && ').join(predicate(test, expression, literal, source_format, source_paths, numeric) for test in tests(branch))


def render(rule, expression, constant, literal, source_format, source_paths, sourced=None, numeric=None):
    """The value as FreeMarker. constant writes a fixed value, sourced a field: sourced(name, format)."""
    def written(value, source, conversion):
        return sourced(source, conversion) if source else constant(value)
    out = ''
    for index, branch in enumerate(rule['branches']):
        out += ('<#if ' if index == 0 else '<#elseif ') + whether(branch, expression, literal, source_format, source_paths, numeric) + '>' + written(branch.get('then'), branch.get('from'), branch.get('format'))
    return out + '<#else>' + written(rule.get('else'), rule.get('else_from'), rule.get('else_format')) + '</#if>'


# ---------------------------------------------------------------- what a rule gives, without running it

def _text(value):
    return str(value).lower() if isinstance(value, bool) else '' if value is None else str(value)


def _float(value):
    try:
        return float(_text(value))
    except ValueError:
        return None


def holds(test, value):
    """Is this comparison true for a field with this value? None and '' are a field that is not there."""
    operator, wanted, there = test['operator'], test.get('value'), value is not None and _text(value) != ''
    if operator in ('exists', 'not_exists'):
        return there == (operator == 'exists')
    if not there:
        return False
    if operator in ('in', 'not_in'):
        return (_text(value) in map(_text, wanted)) == (operator == 'in')
    if operator == 'starts':
        return _text(value).startswith(_text(wanted))
    one, two = _float(value), _float(wanted)
    if operator in ('eq', 'ne'):
        same = one == two if type(wanted) in (int, float) or type(value) in (int, float) and two is not None else _text(value) == _text(wanted)
        return same == (operator == 'eq')
    return one is not None and two is not None and {'gt': one > two, 'gte': one >= two, 'lt': one < two, 'lte': one <= two}[operator]


def chosen(rule, value_of):
    """(fixed value, field) that the rule writes for these values. value_of(field) is None for one that is not there."""
    for branch in rule['branches']:
        if (any if branch.get('any') else all)(holds(test, value_of(test['field'])) for test in tests(branch)):
            return branch.get('then'), branch.get('from')
    return rule.get('else'), rule.get('else_from')


SAYS = {'eq': 'is', 'ne': 'is not', 'gt': 'is more than', 'gte': 'is at least', 'lt': 'is less than', 'lte': 'is at most', 'in': 'is one of', 'not_in': 'is none of', 'exists': 'is there', 'not_exists': 'is missing', 'starts': 'starts with'}


def _show(value):
    return 'empty' if value in ('', None) else ', '.join(map(str, value)) if isinstance(value, list) else _text(value)


def _called(name):
    from app.transformations import http_status
    return 'HTTP status' if name == http_status.name() else re.sub(r'\{[^}]*\}', '', str(name)).split('.')[-1]


def asked_in_words(branch):
    """responseCode is 00 and amount is there."""
    return (' or ' if branch.get('any') else ' and ').join(f"{_called(test['field'])} {SAYS[test['operator']]}" + ('' if 'exists' in test['operator'] else ' ' + _show(test.get('value'))) for test in tests(branch))


def in_words(rule):
    """SUCCESS when responseCode is 00 and amount is there, otherwise FAILED. Or, simply: phone, or mobile when it is missing."""
    gives = lambda value, source: _called(source) if source else _show(value)
    only = rule['branches'][0]
    if len(rule['branches']) == 1 and only['operator'] == 'exists' and only.get('from') == only['field'] and not only.get('also'):
        return f"{_called(only['from'])}, or {gives(rule.get('else'), rule.get('else_from'))} when it is missing"
    first = only['operator'] == 'exists' and only.get('from') == only['field'] and not only.get('also') and len(rule['branches']) > 1
    parts = [f"{gives(b.get('then'), b.get('from'))} when {asked_in_words(b)}" for b in rule['branches'][first:]]
    return (f"{_called(only['from'])}. When it is missing: " if first else '') + ', '.join(parts) + f", otherwise {gives(rule.get('else'), rule.get('else_from'))}"
