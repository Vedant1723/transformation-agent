"""An exam for app.freemarker: thousands of small templates go through the real FreeMarker and through ours, and both have to write the same, or both have to stop.

    python local-app/freemarker_exam.py            a fresh exam, against the renderer at JAVA_RUNTIME_URL (default http://127.0.0.1:8097)
    python local-app/freemarker_exam.py --keep     the same, and what the real one said becomes backend/tests/freemarker_exam.json, for the tests
    python local-app/freemarker_exam.py --seed 7   other random templates

The renderer is local-app/renderer. It has the FreeMarker that Sculpt has, so what is learned here holds there.
"""
import argparse
import json
import os
import random
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'backend'))
from app.freemarker import builtins, language, parse  # noqa: E402
from app.freemarker.run import run  # noqa: E402

KEPT = HERE.parent / 'backend' / 'tests' / 'freemarker_exam.json'
WRITTEN = HERE / 'freemarker_exam_cases.txt'
INPUT = {'s': 'Jane Doe', 'n': 1500, 'f': 10.5, 'b': True, 'nul': None, 'e': '', 'l': ['a', 'b', 'c'], 'nl': [3, 1, 2], 'o': {'x': '1', 'y': 2, 'in': {'d': 'deep'}}, 'r': [{'k': 'b', 'v': 2, 's': ['x']}, {'k': 'a', 'v': 1, 's': []}], 'd': '24/12/2026 10:11:12', 'p': '0712345678', 'neg': -7,
         'big': 123456789012, 'q': 'a "q" </b> & \'x\' ]]> \n', 'sp': '  pad  ', 'one': ['z'], 'none': [], 'mix': [1, 'x'], 'num': '12.50', 'csv': 'a, b,,c', 'long': 'The quick brown fox jumps over it', 't': 'true'}
BODY = '<#assign b=JsonUtils.getJsonAsMap(input)>'
SHOW = ('<#assign q=(%s)><#if q?is_boolean>${q?c}<#elseif q?is_sequence>[<#list q as z><#if z?is_hash || z?is_sequence>H<#elseif z?is_boolean>${z?c}<#else>${z}</#if>;</#list>]<#elseif q?is_date_like>${q?string("yyyy-MM-dd HH:mm:ss")}<#elseif q?is_hash>{${q?keys?join(",")}}<#else>${q}</#if>')
VALUES = ['b.s', 'b.n', 'b.f', 'b.neg', 'b.b', 'b.nope', 'b.e', 'b.l', 'b.nl', 'b.mix', 'b.o', 'b.r', 'b.none', 'b.num', 'b.t', 'b.q', 'b.long', 'b.csv', 'b.d?datetime("dd/MM/yyyy HH:mm:ss")', 'b.d?date("dd/MM/yyyy")', 'b.p', '1766540472000']
GIVEN = ['', '', '', '("a")', '(2)', '("a","b")', '(1,3)', '(3,"-")', '(", ")', '("k")', '(", ","none")', '("yyyy-MM-dd")', '("UTC")', '("UTF-8")', '(b.f)', '(x -> x)', '("[aeiou]","*","r")', '("JANE","x","i")', '(1,"one",2,"two","other")', '("0.00")', '(1500)']
ATOMS = ['b.s', 'b.n', 'b.f', 'b.neg', 'b.b', 'b.nope', 'b.e', 'b.l', 'b.nl', 'b.o', 'b.r', 'b.num', 'b.nul', 'b.o.x', 'b.o.y', 'b.o.in.d', 'b.o.nope', 'b.nope.x', 'b.l[0]', 'b.l[5]', 'b.r[0].k', 'b["s"]', '1', '2.5', '"x"', '"00"', 'true', 'false', '""', '[1,2]', '0', '"a${b.n}"', 'b.nope!"d"', '(b.nope.x)!"d"', 'b.nope??', 'b.s?has_content', 'b.nope!', '1..3']
AFTER = ['?size', '?length', '?upper_case', '?c', '?number', '?has_content', '?trim', '?first', '?last', '?string("0.00")', '?string("yes","no")', '?then("y","n")', '?join("-")', '?contains("a")', '?replace("a","b")', '?split(" ")', '?substring(1)', '?is_string', '?keys', '?reverse', '?sort', '?round', '?json_string', '?map(q -> q)', '?filter(q -> q != "a")', '?index_of("a")',
         '?left_pad(9,"0")', '?default("dd")', '??', '!"z"', '!', '[0]', '.x', '?abs', '?boolean', '?switch(1,"one","other")', '?seq_contains("a")', '?min', '[0..1]', '[1..]']
SIGNS = ['+', '-', '*', '/', '%', '==', '!=', '<=', '>=', '&&', '||', 'lt', 'gt', 'gte', 'lte', '+', '==', '&&', '||']
BITS = ['a', 'b ', '${1}', '\n', '\n', '\n', '  ', '\t', ' ', '\n  ', '<#assign q=1>', '<#-- c -->', '<@m/>', '<@m2>x</@m2>', '<#setting locale="en_US">', '<#noparse>z\n</#noparse>', '\r\n']
AROUND = [('<#if true>', '</#if>'), ('<#if false>x<#else>', '</#if>'), ('<#list 1..2 as i>', '</#list>'), ('<#list [] as i>x\n<#else>', '</#list>'), ('<@m2>', '</@m2>'), ('<#assign cap>', '</#assign>'), ('<#attempt>', '<#recover>y</#attempt>'), ('<#switch 1><#case 1>', '<#break></#switch>'), ('<#list 1..2 as i>x<#sep>', '</#list>'), ('<#list 1..2><#items as j>', '</#items></#list>')]
# They need the server, change with the time, or ask what kind of Java object something is.
LEFT_OUT = {'eval', 'interpret', 'new', 'api', 'has_api', 'absolute_template_name', 'url', 'url_path', 'capitalize'}


def cases(seed=1, most=1.0):
    """[(what it is about, template, input)]."""
    dice, found = random.Random(seed), []
    data = json.dumps(INPUT)
    part, head = '', ''
    for block in WRITTEN.read_text().split('\n====\n'):
        name, _, text = block.partition('\n')
        if name.startswith('input '):
            part, head = text.strip('\n'), ''
            continue
        if name.startswith('head'):
            head = text.strip('\n')
            continue
        if name == 'expressions':
            found += [('expression', BODY + (line if line.startswith('<') or '${' in line and line[0] not in '"\'!' else '${' + line + '}'), data) for line in text.splitlines() if line.strip()]
        elif name == 'template':
            found.append(('template', BODY + '\n' + text, data))
        elif name == 'xml':
            found += [('xml', head + SHOW % line, part) for line in text.splitlines() if line.strip()]
    found += [('language', BODY.replace(' b=', ' body=') + example, '{}') for kind in (language.BUILT_INS, language.DIRECTIVES, language.SIGNS) for _, example, _ in kind.values() if example]
    for name in sorted(builtins.NAMES - LEFT_OUT):
        found += [('built-in', BODY + SHOW % f'{dice.choice(VALUES)}?{name}{dice.choice(GIVEN)}', data) for _ in range(int(9 * most))]

    def expression(deep):
        luck = dice.random()
        if not deep or luck < .25:
            return dice.choice(ATOMS)
        if luck < .55:
            return expression(deep - 1) + dice.choice(AFTER)
        if luck < .85:
            return f'{expression(deep - 1)} {dice.choice(SIGNS)} {expression(deep - 1)}'
        return f'({expression(deep - 1)})' if luck < .95 else dice.choice('!-+') + expression(deep - 1)
    found += [('operators', BODY + SHOW % expression(dice.randint(1, 4)), data) for _ in range(int(900 * most))]

    def body(deep):
        out = ''
        for _ in range(dice.randint(1, 7)):
            before, after = dice.choice(AROUND) if deep and dice.random() < .3 else ('', '')
            out += before + body(deep - 1) + after if before else dice.choice(BITS)
        return out
    found += [('empty lines', body(2) + '\n<#macro m>M</#macro>\n<#macro m2>\n  <#nested>\n</#macro>\n' + body(1), '{}') for _ in range(int(300 * most))]
    return found


def real(template, given, url):
    """(does it work, what it writes) with the real FreeMarker."""
    request = {'type': 'XMLTOJSON' if given[:1] == '<' else 'JSONTOJSON', 'template': template, 'responseObj': given, 'input': {'additionalProperties': {'k': 'v', 'n': 5}}}
    call = urllib.request.Request(url + '/sculpt/template/validate/v2', data=json.dumps(request).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(call, timeout=30) as reply:
        answer = json.loads(reply.read())
    return (True, answer['data']) if answer['st'] else (False, '')


# The parts that nearly every template of the exam has, so that what is kept stays small.
SHORT = [('«show»', SHOW.partition('%s')[0]), ('«end»', SHOW.partition('%s')[2].replace('%%', '%')), ('«b»', BODY)]


def packed(rows):
    """What was kept, for the file: [the inputs, [about, template, which input, what the real FreeMarker wrote or null], …]."""
    inputs = list(dict.fromkeys(given for _, _, given, _ in rows))
    out = []
    for about, template, given, wrote in rows:
        for mark, text in SHORT:
            template = template.replace(text, mark)
        out.append([about, template, inputs.index(given), wrote])
    return [inputs, *out]


def unpacked(rows):
    inputs, *rest = rows
    for about, template, which, wrote in rest:
        for mark, text in SHORT:
            template = template.replace(mark, text)
        yield about, template, inputs[which], wrote


def ours(template, given):
    try:
        result = run(template, given, properties={'k': 'v', 'n': 5})
    except parse.Mistake:
        return False, ''
    return (True, result.output) if result.fine else (False, '')


def same(one, two):
    # Newer versions of Java write a narrow space before AM and PM.
    return one[0] == two[0] and (not one[0] or one[1].replace('\u202f', ' ') == two[1].replace('\u202f', ' '))


def main():
    options = argparse.ArgumentParser()
    options.add_argument('--seed', type=int, default=1)
    options.add_argument('--more', type=float, default=1.0, help='How many random templates, 10 for ten times as many')
    options.add_argument('--keep', action='store_true')
    chosen = options.parse_args()
    url, wrong, kept, count = os.environ.get('JAVA_RUNTIME_URL', 'http://127.0.0.1:8097').rstrip('/'), {}, [], {}
    for about, template, given in cases(chosen.seed, chosen.more):
        want, got = real(template, given, url), ours(template, given)
        count[about] = count.get(about, 0) + 1
        kept.append([about, template, given, want[1] if want[0] else None])
        if not same(want, got):
            wrong.setdefault(about, []).append((template, want, got))
    for about, number in count.items():
        print(f'{about:12} {number - len(wrong.get(about, []))} of {number}')
        for template, want, got in wrong.get(about, [])[:12]:
            print('    ', repr(template.replace(SHORT[1][1], '').replace(SHORT[0][1], '')[-150:]), '\n       real:', want, '\n       ours:', got)
    total, bad = sum(count.values()), sum(map(len, wrong.values()))
    print(f'{total - bad} of {total} the same ({100 * (total - bad) / total:.2f} %)')
    if chosen.keep:
        good = [one for one in kept if same((one[3] is not None, one[3] or ''), ours(one[1], one[2]))]
        KEPT.write_text('[\n' + ',\n'.join(json.dumps(one, ensure_ascii=False) for one in packed(good)) + '\n]\n')
        print(len(good), 'kept in', KEPT)


if __name__ == '__main__':
    main()
