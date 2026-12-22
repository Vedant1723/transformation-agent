"""What this backend offers the UI, shown by /ready.

Raise API_LEVEL by one whenever the UI starts to rely on something new here, and NEEDS_API_LEVEL in the UI
(src/app/core/api.ts) with it. The UI then says so when the deployed backend is older than the page.
"""
API_LEVEL = 2  # 1: documents in parts and gzipped. 2: learning from live templates.
