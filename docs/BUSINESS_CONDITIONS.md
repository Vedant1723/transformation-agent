# Business if/elseif/else conditions

POST `/transformation-agent/api/v2/transformations/generate`

```json
{
  "direction":"RESPONSE",
  "type":"JSONTOJSON",
  "source":{"status":"200"},
  "target":{"message":""},
  "conditions":[{
    "target":"message",
    "branches":[
      {"field":"status","operator":"eq","value":"200","then":"Success"},
      {"field":"status","operator":"eq","value":"400","then":"Invalid request"}
    ],
    "else":"Failed"
  }]
}
```

Each entry controls one exact target leaf path. Branches run in order: the first match wins; `else` is required. `field` is an exact source leaf path from mapping-fields. For REQUEST, these paths still omit `body.request`; header paths use `headers.key`.

Operators: `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `exists`, `not_exists`, `starts`. `starts` is true for a text that begins with `value`. `in`/`not_in` take a nonempty list in `value`. Existence checks omit `value`. Numeric ordering requires a JSON number; equality with a numeric value compares numerically, string equality compares text. Missing fields fall through except for `not_exists`. XML existence requires one matching element.

`exists` means there and not empty.

A branch can ask for more: `"also": [{"field": …, "operator": …, "value": …}]`, all of which have to be true, or with `"any": true` one of them.

A branch writes a fixed value (`then`) or a field: `"from": "payer.phone"`, and `"format": "phone:+254"` to write it another way. The end is `else`, or `else_from` with `else_format`. This sends one field, and another one when it is missing:

```json
{"target": "phone", "branches": [{"field": "payer.phone", "operator": "exists", "from": "payer.phone"}], "else": "", "else_from": "payer.mobile"}
```

### The HTTP status of the partner

In a response, `addProps.httpStatusCode` is the HTTP status. The answer itself does not have it, so it has to come with the additional properties of the call;
`HTTP_STATUS_PROPERTY` is its name there. Every condition asks whether it is there first: where Sculpt does not pass it, the other conditions decide.

```json
{"target": "status", "branches": [{"field": "addProps.httpStatusCode", "operator": "gte", "value": 400, "then": "FAILED"}, {"field": "code", "operator": "eq", "value": "00", "then": "SUCCESS"}], "else": "FAILED"}
```

### Checks

A check stops a wrong input before anything is sent. With `when` it only counts under a condition, and with nothing but `when` it stops as soon as that is so:

```json
{"check": {"field": "card", "type": "required", "when": {"field": "mode", "operator": "eq", "value": "CARD"}}}
{"check": {"when": {"field": "phone", "operator": "not_exists", "also": [{"field": "email", "operator": "not_exists"}]}, "message": "A phone or an email is needed"}}
{"recheck": 0, "when": {"field": "mode", "operator": "in", "value": ["CARD", "VISA"]}}
```

These go to `/change` of the workbench, also in words: `card is required when mode is CARD`, `stop when phone and email are missing`. `recheck` gives a check that is there
another condition or `message`, and `"when": null` takes the condition away. “Required when …” in a document is offered as such a check.

### Conditions that are found

`condition_ideas.py` reads the descriptions in the partner's field table. “Default KES” and “Only sent when paymentMode is BANK” are added by themselves. “Required when
paymentMode is CARD”, a second field of ours with the same meaning, and FAILED on an HTTP error are offered (`ideas` in the answers of the workbench).

`then` and `else` are literal scalar values, not FTL or source expressions. JSON values must match the target sample type, or may be null. XML/ISO values are escaped as text; null becomes empty text. ISO remains textual field=value, with no embedded line breaks.

Conditions override mapping output for their targets. Validation stop guards still execute. Mapping fallback rendering does not apply to condition-controlled targets. Keep existing validations for input checks; use conditions for business outputs.

Up to 20 target rules, 10 branches per target. List rules use prototype paths such as `items.0.status` and `items.0.message` and execute per item. Cross-collection references are rejected. A branch is all “and” or all “or”; nested groups and custom expressions are not supported.

Generated rules appear in `data.conditions` and are retained in generation history. This does not add automatic model training on conditions.

Verification: 54 actual local FreeMarker renders cover all 9 format pairs, both directions, and three branch outcomes. This is not a live organisation Sculpt acceptance test. Report: `sample-data/business-conditions-render-results.json`.
