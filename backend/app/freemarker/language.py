"""What every directive and every built-in of FreeMarker does, in a sentence, with an example whose result the tests compare with the real FreeMarker.

find(question) gives the ones that a question is about: by name, or by what somebody wants to do.
"""
import re

# name: (what it does, example, what the example writes). With an example of None the ones before it say enough.
BUILT_INS = {
    # is something there
    'has_content': ('true when the value is there and not empty. This is the safe way to ask for an optional field.', '${(body.email)?has_content?c}', 'false'),
    'exists': ('true when the value is there, also when it is empty. ?? is the shorter way to write it.', '${(body.email)?exists?c}', 'false'),
    'if_exists': ('The value, or nothing when it is missing. ! is the shorter way to write it.', '[${body.email?if_exists}]', '[]'),
    'default': ('The value, or the one in brackets when it is missing. ! is the shorter way: ${body.currency!"KES"}.', '${body.currency?default("KES")}', 'KES'),
    # texts
    'upper_case': ('All letters as capitals.', '${"Jane Doe"?upper_case}', 'JANE DOE'),
    'lower_case': ('All letters small.', '${"Jane Doe"?lower_case}', 'jane doe'),
    'c_upper_case': ('All letters as capitals, the same way in every language. For codes.', '${"kes"?c_upper_case}', 'KES'),
    'c_lower_case': ('All letters small, the same way in every language. For codes.', '${"KES"?c_lower_case}', 'kes'),
    'cap_first': ('The first letter as a capital, the rest as it is.', '${"jane doe"?cap_first}', 'Jane doe'),
    'uncap_first': ('The first letter small, the rest as it is.', '${"Jane Doe"?uncap_first}', 'jane Doe'),
    'capitalize': ('Every word with a capital in front and small letters behind it.', '${"JANE doe"?capitalize}', 'Jane Doe'),
    'trim': ('Without the spaces before and after the text.', '[${"  A1 "?trim}]', '[A1]'),
    'length': ('How many characters a text has.', '${"0712345678"?length}', '10'),
    'contains': ('true when the text in brackets is somewhere in it.', '${"Payment failed"?contains("failed")?c}', 'true'),
    'starts_with': ('true when it begins with the text in brackets.', '${"+254712"?starts_with("+")?c}', 'true'),
    'ends_with': ('true when it ends with the text in brackets.', '${"TXN-01"?ends_with("01")?c}', 'true'),
    'index_of': ('Where a text begins in it, counted from 0. -1 when it is not in it.', '${"TXN-01"?index_of("-")}', '3'),
    'last_index_of': ('Where a text stands in it for the last time, counted from 0. -1 when it is not in it.', '${"a-b-c"?last_index_of("-")}', '3'),
    'replace': ('Puts another text in place of one. With "r" as the third value the first is a pattern, "f" changes only the first one, "i" does not mind capitals.', '${"0712345678"?replace("^0", "254", "r")}', '254712345678'),
    'split': ('Cuts a text into a list at every place where the text in brackets stands.', '${"A|B|C"?split("|")[1]}', 'B'),
    'matches': ('Compares the whole text with a pattern. In a condition it is true or false, and ?groups gives the parts in brackets of the pattern.', '${"0712345678"?matches("07\\\\d{8}")?c}', 'true'),
    'groups': ('What the brackets of a pattern found, after ?matches. [0] is everything, [1] the first bracket.', '${"TXN-77"?matches("([A-Z]+)-(\\\\d+)")?groups[2]}', '77'),
    'substring': ('A part of a text: from this place, up to before that place, counted from 0. It stops when the text is shorter. text[0..*4] does not.', '${"20261224"?substring(0, 4)}', '2026'),
    'left_pad': ('Fills a text up on its left until it has this length. Usual for numbers with zeros in front.', '${"77"?left_pad(6, "0")}', '000077'),
    'right_pad': ('Fills a text up on its right until it has this length.', '${"AB"?right_pad(5, "*")}', 'AB***'),
    'keep_before': ('What stands before the first place where this text is.', '${"Jane Doe"?keep_before(" ")}', 'Jane'),
    'keep_before_last': ('What stands before the last place where this text is.', '${"a.b.c"?keep_before_last(".")}', 'a.b'),
    'keep_after': ('What stands behind the first place where this text is.', '${"Jane Doe"?keep_after(" ")}', 'Doe'),
    'keep_after_last': ('What stands behind the last place where this text is.', '${"a.b.c"?keep_after_last(".")}', 'c'),
    'remove_beginning': ('Without this text in front, when it is there.', '${"+254712"?remove_beginning("+")}', '254712'),
    'remove_ending': ('Without this text at the end, when it is there.', '${"10.00"?remove_ending(".00")}', '10'),
    'ensure_starts_with': ('Puts this text in front when it is not there yet.', '${"254712"?ensure_starts_with("+")}', '+254712'),
    'ensure_ends_with': ('Puts this text at the end when it is not there yet.', '${"path"?ensure_ends_with("/")}', 'path/'),
    'truncate': ('Cuts a text to this length and shows with […] that it was cut. The mark counts too.', '${"Payment for school fees"?truncate(16)}', 'Payment [...]'),
    'truncate_w': ('As ?truncate, and only between two words.', '${"Payment for school fees"?truncate_w(18, "...")}', 'Payment for ...'),
    'truncate_c': ('As ?truncate, also in the middle of a word.', '${"Payment for school"?truncate_c(10, "..")}', 'Payment ..'),
    'truncate_m': ('As ?truncate, with a mark made for a web page.', None, ''),
    'truncate_w_m': ('As ?truncate_w, with a mark made for a web page.', None, ''),
    'truncate_c_m': ('As ?truncate_c, with a mark made for a web page.', None, ''),
    'word_list': ('The words of a text as a list, cut at the spaces.', '${"Jane Mary Doe"?word_list?size}', '3'),
    'chop_linebreak': ('Without the line break at its end.', '[${"A\\n"?chop_linebreak}]', '[A]'),
    # writing safely
    'json_string': ('Makes a text safe to stand between quotes in JSON: a quote becomes \\" and a line break \\n. Without it a name with a quote breaks the whole message.', '"${\'say "hi"\'?json_string}"', '"say \\"hi\\""'),
    'xml': ('Makes a text safe for XML: & becomes &amp; and < becomes &lt;.', '${"T&C <1>"?xml}', 'T&amp;C &lt;1&gt;'),
    'html': ('Makes a text safe for a web page.', '${"T&C"?html}', 'T&amp;C'),
    'xhtml': ('Makes a text safe for XHTML, like ?html.', '${"T&C"?xhtml}', 'T&amp;C'),
    'web_safe': ('An old name of ?html.', '${"T&C"?web_safe}', 'T&amp;C'),
    'js_string': ('Makes a text safe to stand between quotes in JavaScript.', "${\"it's\"?js_string}", "it\\'s"),
    'j_string': ('Makes a text safe to stand between quotes in Java.', '${"a\\"b"?j_string}', 'a\\"b'),
    'rtf': ('Makes a text safe for an RTF document.', '${"a{b"?rtf}', 'a\\{b'),
    'url': ('Makes a text safe for an address: a space becomes %20.', '${"a b&c"?url("UTF-8")}', 'a%20b%26c'),
    'url_path': ('As ?url, and / stays as it is.', '${"a b/c"?url_path("UTF-8")}', 'a%20b/c'),
    'esc': ('Makes a text safe by hand, where the output format does not do that by itself.', None, ''),
    'no_esc': ('Writes markup as it is, where the output format would make it safe.', None, ''),
    'markup_string': ('The text of a piece of markup.', None, ''),
    # numbers
    'c': ('Writes a value for a computer: a number without commas, true and false as such, and a text in quotes. A number that leaves the template without it, or without a format, is written as 1,500.', '${1500?c} ${1500}', '1500 1,500'),
    'cn': ('As ?c, and a missing value is written as null.', '${(body.amount)?cn}', 'null'),
    'number': ('Makes a number of a text, to calculate with it or to compare it. A text that is no number, also “1,500” and “”, stops the template.', '${("1500"?number + 1)?c}', '1501'),
    'string': ('Writes a number or a date in this form, or one of two texts for true and false. For a number, 0 is a digit that is always there and # one that is there when it is needed.', '${1500?string("0.00")} ${true?string("Y", "N")}', '1500.00 Y'),
    'round': ('To the nearest whole number. A half goes up.', '${10.5?round}', '11'),
    'floor': ('Down to a whole number.', '${10.9?floor}', '10'),
    'ceiling': ('Up to a whole number.', '${10.1?ceiling}', '11'),
    'abs': ('Without the minus.', '${(-7)?abs}', '7'),
    'int': ('A whole number, what is behind the point is cut off.', '${10.9?int}', '10'),
    'long': ('A large whole number. For a date it is the number of milliseconds since 1970.', '${10.9?long}', '10'),
    'short': ('A whole number up to 32767, as Java has it.', '${7.9?short}', '7'),
    'byte': ('A whole number up to 127, as Java has it.', '${7.9?byte}', '7'),
    'double': ('A number with a point, as Java has it.', '${1.5?double}', '1.5'),
    'float': ('A number with a point and few digits, as Java has it.', '${1.5?float}', '1.5'),
    'lower_abc': ('1 as a, 2 as b, 27 as aa.', '${2?lower_abc}', 'b'),
    'upper_abc': ('1 as A, 2 as B, 27 as AA.', '${27?upper_abc}', 'AA'),
    'is_nan': ('true when it is no number at all, after a calculation.', '${1?is_nan?c}', 'false'),
    'is_infinite': ('true when it is without an end, after a calculation.', '${1?is_infinite?c}', 'false'),
    # dates
    'date': ('Reads a day from a text of this form. In the form dd is the day, MM the month, yyyy the year.', '${"24/12/2026"?date("dd/MM/yyyy")?string("yyyy-MM-dd")}', '2026-12-24'),
    'time': ('Reads a time of the day from a text of this form.', '${"101112"?time("HHmmss")?string("HH:mm")}', '10:11'),
    'datetime': ('Reads a day with its time from a text of this form. HH is the hour, mm the minute, ss the second. MM is always the month. ?datetime.iso reads 2026-12-24T10:11:12Z.', '${"24/12/2026 10:11"?datetime("dd/MM/yyyy HH:mm")?string("yyyyMMddHHmm")}', '202612241011'),
    'number_to_date': ('The day that a number of milliseconds since 1970 stands for.', '${1766577600000?number_to_date?string("yyyy")}', '2025'),
    'number_to_time': ('The time of the day that a number of milliseconds since 1970 stands for.', '${1766577600000?number_to_time?string("ss")}', '00'),
    'number_to_datetime': ('The day and time that a number of milliseconds since 1970 stands for.', '${1766577600000?number_to_datetime?string("yyyy-MM")}', '2025-12'),
    'date_if_unknown': ('Says that a value from Java is a day, when it is not known.', None, ''),
    'time_if_unknown': ('Says that a value from Java is a time, when it is not known.', None, ''),
    'datetime_if_unknown': ('Says that a value from Java is a day with its time, when it is not known.', None, ''),
    'iso': ('A date as 2026-12-24T10:11:12+03:00 in the time zone in brackets.', '${"2026-12-24T10:11:12Z"?datetime.iso?iso("UTC")}', '2026-12-24T10:11:12Z'),
    'iso_utc': ('A date as 2026-12-24T10:11:12Z, in UTC.', '${"2026-12-24T10:11:12Z"?datetime.iso?iso_utc}', '2026-12-24T10:11:12Z'),
    'iso_local': ('A date as 2026-12-24T10:11:12+03:00, in the time zone of the template.', None, ''),
    # yes and no, choosing
    'then': ('For true the first value, for false the second. Both have to be given.', '${("00" == "00")?then("SUCCESS", "FAILED")}', 'SUCCESS'),
    'switch': ('Compares the value with each of these and gives what stands behind the one that is the same. A single value at the end is for all others. Without it, a value that is not in the list stops the template.', '${"01"?switch("00", "SUCCESS", "01", "PENDING", "FAILED")}', 'PENDING'),
    'boolean': ('Makes true or false of the texts "true" and "false". Any other text stops the template.', '${("true"?boolean)?then("Y", "N")}', 'Y'),
    # lists
    'size': ('How many entries a list or an object has.', '${["a", "b"]?size}', '2'),
    'first': ('The first entry of a list. Missing when the list is empty.', '${["a", "b"]?first}', 'a'),
    'last': ('The last entry of a list. Missing when the list is empty.', '${["a", "b"]?last}', 'b'),
    'join': ('The entries as one text with this between them. The second value is for an empty list, the third comes behind the last entry.', '${["a", "b"]?join(", ")}', 'a, b'),
    'reverse': ('A list the other way round.', '${["a", "b"]?reverse?join("")}', 'ba'),
    'sort': ('A list in order. Its entries are texts or numbers.', '${[3, 1, 2]?sort?join("")}', '123'),
    'sort_by': ('A list of objects in the order of one of their fields.', '${[{"n": "b"}, {"n": "a"}]?sort_by("n")?first.n}', 'a'),
    'seq_contains': ('true when this value is in the list. A text is never the same as a number.', '${["00", "000"]?seq_contains("00")?c}', 'true'),
    'seq_index_of': ('Where this value is in a list, counted from 0. -1 when it is not in it.', '${["a", "b"]?seq_index_of("b")}', '1'),
    'seq_last_index_of': ('Where this value is in a list for the last time, counted from 0.', '${["a", "b", "a"]?seq_last_index_of("a")}', '2'),
    'filter': ('Only the entries for which the condition is true.', '${[1, 5, 9]?filter(x -> x gt 3)?size}', '2'),
    'map': ('A list of what is made of every entry.', '${[{"n": "a"}, {"n": "b"}]?map(x -> x.n)?join(",")}', 'a,b'),
    'take_while': ('The entries from the front, up to the first for which the condition is false.', '${[1, 2, 9, 1]?take_while(x -> x lt 5)?size}', '2'),
    'drop_while': ('The entries from the first for which the condition is false.', '${[1, 2, 9, 1]?drop_while(x -> x lt 5)?size}', '2'),
    'chunk': ('Cuts a list into lists of this many entries.', '${[1, 2, 3]?chunk(2)?size}', '2'),
    'min': ('The smallest number of a list.', '${[3, 1, 2]?min}', '1'),
    'max': ('The largest number of a list.', '${[3, 1, 2]?max}', '3'),
    'sequence': ('Makes a list of something that can only be gone through once.', '${[1, 2]?sequence?size}', '2'),
    # objects
    'keys': ('The names of the fields of an object, as a list.', '${{"a": 1, "b": 2}?keys?join(",")}', 'a,b'),
    'values': ('The values of the fields of an object, as a list.', '${{"a": 1, "b": 2}?values?join(",")}', '1,2'),
    # in a list
    'index': ('In a <#list>: the number of this entry, counted from 0. It stands behind the variable of the list.', '<#list ["a", "b"] as x>${x?index}</#list>', '01'),
    'counter': ('In a <#list>: the number of this entry, counted from 1.', '<#list ["a", "b"] as x>${x?counter}</#list>', '12'),
    'has_next': ('In a <#list>: true when another entry follows. <#sep> does the same for a comma.', '<#list ["a", "b"] as x>${x}<#if x?has_next>,</#if></#list>', 'a,b'),
    'is_first': ('In a <#list>: true for the first entry.', '<#list ["a", "b"] as x>${x?is_first?c} </#list>', 'true false '),
    'is_last': ('In a <#list>: true for the last entry.', '<#list ["a", "b"] as x>${x?is_last?c} </#list>', 'false true '),
    'is_odd_item': ('In a <#list>: true for the first, the third, the fifth entry.', '<#list ["a", "b"] as x>${x?is_odd_item?c} </#list>', 'true false '),
    'is_even_item': ('In a <#list>: true for the second, the fourth, the sixth entry.', '<#list ["a", "b"] as x>${x?is_even_item?c} </#list>', 'false true '),
    'item_parity': ('In a <#list>: odd or even, in turns.', '<#list ["a", "b"] as x>${x?item_parity} </#list>', 'odd even '),
    'item_parity_cap': ('In a <#list>: Odd or Even, in turns.', '<#list ["a", "b"] as x>${x?item_parity_cap} </#list>', 'Odd Even '),
    'item_cycle': ('In a <#list>: these values in turns.', '<#list ["a", "b", "c"] as x>${x?item_cycle("1", "2")}</#list>', '121'),
    # XML
    'children': ('The elements in an XML element, as a list.', None, ''), 'parent': ('The XML element around this one.', None, ''), 'root': ('The XML document this element is in.', None, ''),
    'ancestors': ('All elements around an XML element, the nearest first.', None, ''), 'node_name': ('The name of an XML element.', None, ''), 'node_type': ('element, attribute or document.', None, ''),
    'node_namespace': ('The namespace of an XML element.', None, ''), 'next_sibling': ('The XML element behind this one.', None, ''), 'previous_sibling': ('The XML element before this one.', None, ''),
    # what kind of value it is
    'is_string': ('true for a text.', '${"a"?is_string?c}', 'true'), 'is_number': ('true for a number. "1500" in quotes is a text.', '${"1500"?is_number?c}', 'false'), 'is_boolean': ('true for true and false.', '${true?is_boolean?c}', 'true'),
    'is_sequence': ('true for a list.', '${[1]?is_sequence?c}', 'true'), 'is_enumerable': ('true for what <#list> can go through with one name.', '${[1]?is_enumerable?c}', 'true'), 'is_indexable': ('true for what has entries with a number, such as x[0].', '${[1]?is_indexable?c}', 'true'),
    'is_collection': ('true for what Java can only go through, without numbers.', None, ''), 'is_collection_ex': ('As ?is_collection, with a known size.', None, ''),
    'is_hash': ('true for an object.', '${{"a": 1}?is_hash?c}', 'true'), 'is_hash_ex': ('true for an object whose names can be listed.', '${{"a": 1}?is_hash_ex?c}', 'true'),
    'is_date': ('true for a date, a time, or both.', None, ''), 'is_date_like': ('true for a date, a time, or both.', None, ''), 'is_date_only': ('true for a day without a time.', None, ''), 'is_time': ('true for a time without a day.', None, ''), 'is_datetime': ('true for a day with its time.', None, ''), 'is_unknown_date_like': ('true for a date of which Java does not say what it has.', None, ''),
    'is_macro': ('true for a macro or a function of the template.', None, ''), 'is_directive': ('true for what is called with <@…>.', None, ''), 'is_method': ('true for what is called with brackets.', None, ''), 'is_transform': ('true for an old kind of directive.', None, ''), 'is_node': ('true for an XML element.', None, ''), 'is_markup_output': ('true for a piece of markup.', None, ''),
    # for experts
    'eval': ('Reads a text as an expression of FreeMarker. Never use it with what a partner sends.', '${"1 + 2"?eval}', '3'),
    'eval_json': ('Reads a text as JSON. Useful when a field holds JSON as a text.', '${\'{"a": "x"}\'?eval_json.a}', 'x'),
    'interpret': ('Makes a template of a text.', None, ''), 'with_args': ('A macro or a function with some of its values already filled in.', None, ''), 'with_args_last': ('As ?with_args, behind the others.', None, ''),
    'namespace': ('The namespace of a macro.', None, ''), 'new': ('Makes an object of a Java class. Servers usually forbid it.', None, ''), 'api': ('The Java object behind a value. Servers usually forbid it.', None, ''), 'has_api': ('true when ?api works for it.', None, ''), 'absolute_template_name': ('The full name of another template.', None, ''),
}
for _name in 'iso_h iso_h_nz iso_m iso_m_nz iso_ms iso_ms_nz iso_nz iso_local_h iso_local_h_nz iso_local_m iso_local_m_nz iso_local_ms iso_local_ms_nz iso_local_nz iso_utc_fz iso_utc_h iso_utc_h_nz iso_utc_m iso_utc_m_nz iso_utc_ms iso_utc_ms_nz iso_utc_nz'.split():
    _rest = _name.split('_')
    BUILT_INS[_name] = ('A date in the ISO form' + (', in UTC' if 'utc' in _rest else ', in the time zone of the template' if 'local' in _rest else ', in the time zone in brackets') + (', only up to the hour' if 'h' in _rest else ', only up to the minute' if 'm' in _rest else ', with milliseconds' if 'ms' in _rest else '') + (', without the time zone at its end' if 'nz' in _rest else '') + '.', None, '')

DIRECTIVES = {
    'if': ('Writes what is in it only when the condition is true. <#elseif …> asks the next question, <#else> is for everything else.', '<#if "00" == "00">SUCCESS<#else>FAILED</#if>', 'SUCCESS'),
    'elseif': ('Another condition of <#if>, asked when those before it are false.', '<#if 1 == 2>a<#elseif 1 == 1>b<#else>c</#if>', 'b'),
    'else': ('What an <#if> writes when none of its conditions is true, or a <#list> when it is empty.', '<#list [] as x>${x}<#else>none</#list>', 'none'),
    'switch': ('Compares one value with several. Each <#case> needs a <#break> at its end, otherwise the next one is written too.', '<#switch "01"><#case "00">OK<#break><#case "01">WAIT<#break><#default>FAILED</#switch>', 'WAIT'),
    'case': ('One value of a <#switch>. Without <#break> it goes on into the next case.', '<#switch 1><#case 1>a<#case 2>b</#switch>', 'ab'),
    'default': ('What a <#switch> writes when no case fits.', '<#switch 9><#case 1>a<#break><#default>other</#switch>', 'other'),
    'list': ('Goes through a list, and writes what is in it once for every entry. With two names it goes through the fields of an object.', '<#list ["a", "b"] as x>${x}<#sep>,</#list>', 'a,b'),
    'foreach': ('An old way of writing <#list>.', '<#foreach x in ["a", "b"]>${x}</#foreach>', 'ab'),
    'sep': ('In a <#list>: written between two entries, and not behind the last one. The safe way to put a comma.', '<#list [1, 2, 3] as x>${x}<#sep>, </#list>', '1, 2, 3'),
    'items': ('In a <#list …> without “as”: the part that repeats. What is around it is written once, and only when the list has entries.', '<#list [1, 2]>[<#items as x>${x}</#items>]</#list>', '[12]'),
    'break': ('Leaves a <#list> or a <#switch>.', '<#list [1, 2, 3] as x><#if x == 2><#break></#if>${x}</#list>', '1'),
    'continue': ('In a <#list>: goes on with the next entry.', '<#list [1, 2, 3] as x><#if x == 2><#continue></#if>${x}</#list>', '13'),
    'assign': ('Keeps a value under a name. With an end tag it keeps everything that is written in between, as a text.', '<#assign code = "00">${code}', '00'),
    'global': ('As <#assign>, for all templates that are used together.', '<#global a = 1>${a}', '1'),
    'local': ('As <#assign>, only inside this macro or function.', '<#function f x><#local y = x + 1><#return y></#function>${f(1)}', '2'),
    'macro': ('A piece of template with a name and with values of its own. It is used with <@name …>.', '<#macro tag name value>"${name}":"${value}"</#macro><@tag name="a" value="1"/>', '"a":"1"'),
    'nested': ('In a macro: what stands between <@name> and </@name> where it is used.', '<#macro box>[<#nested>]</#macro><@box>x</@box>', '[x]'),
    'function': ('Works out a value. It is used as ${name(…)}, and <#return> says what it gives.', '<#function twice n><#return n * 2></#function>${twice(4)}', '8'),
    'return': ('What a function gives, or the end of a macro.', '<#function f><#return "x"></#function>${f()}', 'x'),
    'attempt': ('Tries something. When it fails, <#recover> is written instead, and the template goes on.', '<#attempt>${body.a.b}<#recover>none</#attempt>', 'none'),
    'recover': ('What is written when <#attempt> fails.', '<#attempt>${body.a.b}<#recover>-</#attempt>', '-'),
    'stop': ('Ends the template with this message. Nothing is sent then.', None, ''),
    'setting': ('How values are written from here on. <#setting number_format="0.##"> writes 1500 without a comma.', '<#setting number_format="0.##">${1500}', '1500'),
    'escape': ('Puts every ${…} below it through an expression, usually to make it safe for JSON or XML.', '<#escape x as x?json_string>${\'a"b\'}</#escape>', 'a\\"b'),
    'noescape': ('Inside <#escape>: writes this part without it.', '<#escape x as x?upper_case>${"a"}<#noescape>${"b"}</#noescape></#escape>', 'Ab'),
    'compress': ('Makes one space or one line break of several.', '<#compress>a   b</#compress>', 'a b'),
    'noparse': ('Writes everything in it as it stands, also ${…}.', '<#noparse>${x}</#noparse>', '${x}'),
    'comment': ('Is not written. <#-- … --> is the usual way.', 'a<#-- why -->b', 'ab'),
    'include': ('Puts another template in this place. The server has to have it.', None, ''), 'import': ('Brings the macros of another template, under a name. The server has to have it.', None, ''),
    'ftl': ('Stands first in a template and says how it is read, such as <#ftl ns_prefixes={"x": "urn:pay"}> for XML.', None, ''),
    'outputformat': ('Makes every ${…} in it safe for this format.', '<#outputformat "XML">${"T&C"}</#outputformat>', 'T&amp;C'), 'autoesc': ('Inside it every ${…} is made safe for the output format.', None, ''), 'noautoesc': ('Inside it ${…} is written as it is.', None, ''),
    't': ('Takes away the spaces and the line break around this line.', 'a<#t>\nb', 'ab'), 'lt': ('Takes away the spaces in front of this line.', None, ''), 'rt': ('Takes away the spaces and the line break at the end of this line.', 'a<#rt>\nb', 'ab'), 'nt': ('Keeps the spaces of this line.', None, ''),
    'flush': ('Sends what is written so far. It changes nothing in a transformation.', None, ''), 'visit': ('Calls the macro that has the name of an XML element.', None, ''), 'recurse': ('Goes through the elements in an XML element, and calls the macro of each.', None, ''), 'fallback': ('Goes on with the next macro for an XML element.', None, ''),
    'call': ('An old way of writing <@…>.', None, ''), 'transform': ('An old way of writing <@…>.', None, ''),
}

SIGNS = {
    '!': ('Says what to use when a value is missing: ${body.currency!"KES"}. Alone it means nothing at all. ${body.a.b!} only covers b. ${(body.a.b)!} covers a too.', '${(body.a.b)!"none"}', 'none'),
    '??': ('true when the value is there. It is also true for an empty text, so ?has_content is often the better question.', '${body.email???c}', 'false'),
    '${…}': ('Writes a value. A missing one stops the template, and a number gets commas unless ?c or a format says otherwise.', '${"a" + 1}', 'a1'),
    '==': ('Compares two values of the same kind. A text and a number are never compared: "0" == 0 stops the template.', '${("00" == "00")?c}', 'true'),
    'gt': ('More than, for numbers. > also works, but in a tag it has to stand in brackets, because > ends the tag.', '<#if 5 gt 3>yes</#if>', 'yes'),
    'lt': ('Less than, for numbers.', '<#if 3 lt 5>yes</#if>', 'yes'),
    '&&': ('Both have to be true. The second is not asked when the first is false, so x?? && x == "1" is safe.', '${(body.x?? && body.x == "1")?c}', 'false'),
    '||': ('One of them has to be true.', '${(1 == 2 || 1 == 1)?c}', 'true'),
    '[0..*4]': ('The first 4 characters or entries, or fewer when there are not so many.', '${"AB"[0..*4]}', 'AB'),
    '.now': ('The moment at which the template runs. ${.now?string("yyyy-MM-dd HH:mm:ss")} writes it.', '${.now?is_datetime?c}', 'true'),
    '#{…}': ('An old way to write a number with a fixed number of digits. ?string("0.00") is the usual one.', '#{1500; m2M2}', '1500.00'),
}

# What people want to do, in their words: what answers it, and how it is written.
TASKS = [
    (r'optional|(?:might|may|can|could) be (?:missing|empty|absent)|default|fall ?back|if (?:it is |a field is )?missing|avoid.*(?:error|null)|null', ['!', 'has_content'], '${(body.payer.email)!""}'),
    (r'(?:without|remove|no|avoid).*comma|1,?500|thousand|plain number|amount.*(?:json|comma)', ['c', 'setting'], '"amount": ${body.amount?c}'),
    (r'decimals?|two digits|0\.00|cents', ['string'], '${body.amount?number?string("0.00")}'),
    (r'(?:format|convert|write|change|reformat).*(?:date|time)|date format|timestamp', ['datetime', 'string', '.now'], '${body.date?datetime("yyyy-MM-dd HH:mm:ss")?string("dd/MM/yyyy")}'),
    (r'current|now\b|today', ['.now'], '${.now?string("yyyy-MM-dd\'T\'HH:mm:ss")}'),
    (r'epoch|millis|unix', ['long', 'number_to_datetime'], '${.now?long?c}'),
    (r'country code|\+?25\d|msisdn|phone', ['replace', 'ensure_starts_with'], '${body.msisdn?replace("^0", "254", "r")}'),
    (r'(?:zeros?|zeroes|0s?) in front|leading zeros?|pad', ['left_pad'], '${body.id?left_pad(10, "0")}'),
    (r'comma (?:after|between|behind)|last comma|trailing comma|separat', ['sep'], '<#list body.items as item>{…}<#sep>,</#sep></#list>'),
    (r'loop|repeat|each|every (?:item|entry)|go through|iterate', ['list', 'sep'], '<#list body.items as item>"${item.name?json_string}"<#sep>,</#sep></#list>'),
    (r'quotes?|escape|special character|break.*json|json.*safe', ['json_string', 'xml'], '"name": "${body.name?json_string}"'),
    (r'condition|depend|either|choose|map.*(?:code|status)|status.*code|success.*fail', ['if', 'then', 'switch'], '"status": "<#if (body.code!"") == "00">SUCCESS<#else>FAILED</#if>"'),
    (r'several codes|one of|in a list|many codes', ['seq_contains'], '<#if ["00", "000"]?seq_contains((body.code)!"")>SUCCESS<#else>FAILED</#if>'),
    (r'\bcapitals\b|capital letter|upper|lower ?case|small letter', ['upper_case', 'lower_case', 'cap_first'], '${body.currency?upper_case}'),
    (r'(?:first|last) (?:name|word)|split|cut', ['keep_before', 'keep_after', 'split'], '${body.fullName?keep_before(" ")}'),
    (r'shorten|limit|max(?:imum)? length|at most', ['[0..*4]', 'truncate'], '${body.remarks[0..*50]}'),
    (r'calculat|multiply|divide|percent|plus|minus|sum', ['number', 'string'], '${(body.amount?number * 100)?string("0")}'),
    (r'variable|reuse|keep a value', ['assign'], '<#assign payer = body.request.payer>${payer.name}'),
    (r'error message|refuse|reject|validat|require|mandatory', ['stop', 'has_content'], '<#if !(body.account)?has_content><#stop "account is required"></#if>'),
    (r'comment', ['comment'], '<#-- partner sends 00 for success -->'),
    (r'xml.*(?:read|namespace|prefix|input)|soap|xpath|local-name', ['node_name', 'children'], 'body["//*[local-name()=\'status\']"]!""'),
    (r'attribute', ['node_name'], 'body.Amount["@currency"]'),
    (r'nested json|json (?:in|as) a? ?(?:text|string)', ['eval_json'], '${body.payload?eval_json.status}'),
    (r'count|how many|number of (?:items|entries)', ['size'], '${body.items?size}'),
    (r'try|catch|recover', ['attempt'], '<#attempt>${body.a.b}<#recover>none</#attempt>'),
]
OLD = {'?string.computer': 'c'}


def card(name):
    """{'name', 'text', 'example', 'gives'} of one directive, built-in or sign."""
    for kind, form in ((SIGNS, '{}'), (BUILT_INS, '?{}'), (DIRECTIVES, '<#{}>')):
        bare_ = name.strip('<>#/@?') if kind is not SIGNS else name
        if bare_ in kind and (kind is SIGNS or not (name[:1] == '<' and kind is BUILT_INS) and not (name[:1] == '?' and kind is DIRECTIVES)):
            text, example, gives = kind[bare_]
            return {'name': form.format(bare_), 'text': text, **({'example': example, 'gives': gives} if example else {})}
    return None


NAMED = re.compile(r'<[#@]/?(\w+)|</#(\w+)|#(\w+)\b|\?(\w+)')


def named(question):
    """The parts of the language that a question names: ?left_pad, <#sep>, #sep, ??, or left_pad where such a word means nothing else."""
    found = []
    for match in NAMED.finditer(question):
        word = next(g for g in match.groups() if g)
        name = ('?' if match[4] else '<#') + word
        if card(name):
            found.append(name)
    for sign in ('??', '||', '&&', '.now', '#{…}', '${…}'):
        if sign in question or sign[:2] == question.strip(' ?')[:2] in ('${', '#{'):
            found.append(sign)
    if re.search(r'(?:^|\s)!(?:\s|$|["\'])|exclamation', question):
        found.append('!')
    for word in re.findall(r'\b[a-z]+(?:_[a-z]+)+\b', question):
        if word in BUILT_INS:
            found.append('?' + word)
    match = re.search(r'\b(?:the\s+)?(\w+)\s+(?:directive|built-?in|macro tag|tag|function of freemarker)\b', question, re.I)
    if match and card(match[1].lower()):
        found.append(match[1].lower())
    return list(dict.fromkeys(found))


def find(question):
    """[cards] and how it is written, for a question about FreeMarker itself. None when it is about something else."""
    names, code = named(question), ''
    if not names:
        low = question.lower()
        for look, which, how in TASKS:
            if re.search(rf'(?<![a-z])(?:{look})', low):  # The count in accountNumber asks nothing.
                names, code = which, how
                break
    cards = [one for name in names[:3] if (one := card(name) or card('?' + name) or card('<#' + name))]
    return {'cards': cards, 'code': code} if cards else None
