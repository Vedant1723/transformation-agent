# Transformation generation

POST `/transformation-agent/api/v2/transformations/generate`

```json
{
  "direction": "REQUEST",
  "type": "JSONTOXML",
  "source": {"name": "Alice", "amount": 25},
  "target": "<Payment><fullName></fullName><amount>0</amount></Payment>"
}
```

`source` and `target` are example payloads. JSON can be an object or a JSON string such as `"{\"name\":\"Alice\",\"amount\":25}"`. XML stays an XML string. ISO supports textual numeric field=value lines or numeric-key objects with explicit type; it does not infer packed/binary messages.

Send one of the nine JSON/XML/ISO combined types. Separate source/target formats are unnecessary. If type is omitted, ordinary JSON, XML text and field=value text are detected; numeric-key JSON is treated as JSON unless ISO is explicitly selected.

Mappings are optional: the agent suggests them. Send `mappings` only to override suggestions. Ambiguous matches are left unresolved with warnings; review the returned `data.mappings` and `data.warnings`. Generation does not prove rendering or business correctness.

Optional existing fields remain supported: `message`, `validations`, `conditions`, `filters`, `headers`, `additionalProperties`, `use_learned`. `formats` is new and optional. Metadata is request-only. REQUEST source can also use the organisation's `inputRequest` envelope; RESPONSE source is direct.

Legacy `source: {"format":"JSON","payload":{...}}` and target wrappers remain supported. A combined type conflicting with those formats or the content returns 422. Invalid JSON and duplicate JSON keys also return 422.

If a business payload itself consists of fields named `payload` and/or `format`, put it inside the explicit legacy `payload` wrapper to avoid ambiguity.

Approved feedback now stores its mappings and validations when they reproduce the approved output; `data.learning` in the feedback response says whether they were saved. Send `use_learned: true` to reuse them. `data.learned_match` is:

- `exact`: same formats, direction and target fields, with every learned source field present. Mappings are confirmed.
- `similar`: same formats and direction, and at least half of the combined target fields in common. The closest approved scenario is reused field by field at confidence 0.9; other fields are matched automatically. Validations are reused only when their fields exist, and any that are not are listed in `data.warnings`.
- `none`: nothing was reused.

Each row of `data.mappings` says how sure it is:

| Field | Meaning |
|---|---|
| `target_field`, `source_field`, `confidence`, `reason` | As before. `reason` is written for a person |
| `check` | `true` when a person should look at it. `data.to_check` lists these targets |
| `suggestions` | The likely source fields when nothing fits clearly, the best first |
| `fixed` | `true` when the sample value stays on purpose, because it is the same for every call, such as a channel or an action |
| `format`, `format_label` | How the value is written for the other side, such as `date:yyyy-MM-dd>dd/MM/yyyy`, “written as 22/12/2026” |
| `rule` | The condition in words, when the value depends on one |

**Formats** follow from the two samples: dates, phone numbers with or without a country code, decimals, cents and capitals. Send `formats` to decide
them yourself, by target field: `{"phone": "phone:+254", "paidOn": "date:yyyy-MM-dd>dd/MM/yyyy", "amount": "decimals:2", "id": "none"}`. `none` sends the value as it is.

**Outcome.** When a response has a result code, our status and code depend on it by themselves: *SUCCESS when respCode is 00, otherwise FAILED*. When the
partner's success value cannot be known from the sample, the row has `check`. Send `conditions` to decide it yourself.

**Not guessed.** A secret (password, PIN, key) is never matched and never confirmed. A field of the partner that is empty in the sample stays empty when nothing fits.

`data.unmapped_fields` lists targets that still need a mapping. To remember a similar payload, send feedback with the same request (`use_learned: true` plus any new mappings); the complete set is saved and later requests match exactly. Conditions and filters are remembered for exact matches.

To send a constant, map the target to `=VALUE`, for example `"channel": "=USSD"`. It is typed like the target sample; `=` alone sends a blank (null for numbers and booleans).

With `use_learned: true`, fields that no saved scenario covers are first taken from a live Sculpt template with the same output fields, when this payload has every field it reads: `data.live_template` is `{flow, country, uses}` or null, and `data.live_mapping_count` says how many mappings came from it (confidence 0.95). What is still open is ranked by the field model (see `PARTNER_DOCUMENTS.md`); `data.model_mapping_count` says how many it matched. Remaining fields may be matched by common billing terms at confidence 0.85.

Namespaced XML (such as SOAP) is supported as a source. Field paths contain the namespace, for example `{urn:x}Envelope.{urn:x}Body.amount`; copy them from mapping-fields.

The response envelope remains `st`, `msg`, `msgId`, `data`; the generated template is at `data.template`.

Verification: `tests/test_generate_contract.py` covers all 18 direction/format pairs with both object and stringified JSON, format detection, envelopes, malformed data and mapping ambiguity. External Java execution is tested separately.
