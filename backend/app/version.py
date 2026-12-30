"""What this backend offers the UI, shown by /ready.

Raise API_LEVEL by one whenever the UI starts to rely on something new here, and NEEDS_API_LEVEL in the UI
(src/app/core/api.ts) with it. The UI then says so when the deployed backend is older than the page.
"""
API_LEVEL = 13  # 1: documents in parts and gzipped. 2: learning from live templates. 5: groups and lists in templates. 6: replicating several templates that were searched for. 8: conditions that are found, test cases of one's own, whole addresses. 9: questions about templates, and what puts a mistake right. 10: the changing parts of a URL, and attributes of XML. 13: the onboarding record of a biller, with verified templates in it.
# 3: templates as a table (/workbench), one search, what is worth a look, and the same change in other countries.
# 4: the control room, and putting back how a record was before a change.
# 7: documents say how an API was recognised and which of ours it could be, and what people chose is remembered. 11: flow names from what an API does, and the reply that fails as a test. 12: “starts with” in conditions, and what each value of a result means.
