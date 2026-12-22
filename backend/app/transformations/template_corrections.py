"""Small, reported syntax corrections; never repair business mappings implicitly."""
import re
from bisect import bisect_right
from app.transformations.template_tools import expressions


def _inside(spans):
    """Is a position inside one of these spans? Quick, also with thousands of them."""
    merged=[]
    for start,end in sorted(spans):
        if merged and start<=merged[-1][1]:merged[-1][1]=max(merged[-1][1],end)
        else:merged.append([start,end])
    starts=[start for start,_ in merged]
    def test(at):
        before=bisect_right(starts,at)-1
        return before>=0 and at<merged[before][1]
    return test


def correct_bare_references(template):
    """Wrap bare output references, preserving FTL code and literal blocks."""
    protected=[]
    try:
        protected=[(start,end) for start,end,_ in expressions(template)]
    except ValueError:
        # Leave malformed interpolation syntax for the actual execution service.
        return template, []
    for match in re.finditer(r'<#--[\s\S]*?-->|<#noparse\b[^>]*>[\s\S]*?</#noparse\s*>',template):
        protected.append(match.span())
    # Quoted strings inside directives may themselves contain angle brackets.
    tag=re.compile(r'''</?[#@](?:[^>"']|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')*>''')
    inside=_inside(protected)
    tokens=[match for match in tag.finditer(template) if not inside(match.start())]
    inside=_inside(protected+[match.span() for match in tokens])
    scopes=[]; changes=[]; cursor=0
    path=r'''(?:(?:\.[A-Za-z_]\w*)|(?:\[(?:\d+|"[^"\n]*"|'[^'\n]*')\]))*'''
    def output(start,end):
        names={'body'} | {name for name in scopes if name}
        pattern=re.compile(r'(?<![\w$\\])\$('+'|'.join(re.escape(n) for n in sorted(names))+r')(?!\w)'+path)
        for match in pattern.finditer(template,start,end):
            if inside(match.start()):continue
            # Avoid rewriting only a prefix of a more complex expression.
            if match.end()<len(template) and template[match.end()] in '.?[!(' :continue
            if match[0]=='$body':continue
            changes.append({'line':template.count('\n',0,match.start())+1,
                'before':match[0], 'after':'${'+match[0][1:]+'}',
                'start':match.start(), 'end':match.end()})
    for token in tokens:
        output(cursor,token.start())
        if token[0].startswith('<#list'):
            alias=re.search(r'\bas\s+(\w+)\s*>$',token[0])
            scopes.append(alias[1] if alias else None)
        elif token[0].startswith('</#list') and scopes:scopes.pop()
        cursor=token.end()
    output(cursor,len(template))
    corrected=template
    for change in reversed(changes):
        corrected=corrected[:change['start']]+change['after']+corrected[change['end']:]
    return corrected,changes
