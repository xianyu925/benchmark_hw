"""Build a gold backend state through the same business API; NOT a browser-agent trace.
Manual UI reference: filter LAB-A/open/high, select both rows on page 1 and row on page 2,
enter owner Lin and tag needs-review, then apply and inspect the result.
"""
import json
import os
import urllib.request
base = os.environ["BENCH_BASE_URL"]
tickets = json.load(urllib.request.urlopen(base + "/tickets"))
ids = [t["id"] for t in tickets if t["customer_id"] == "LAB-A" and t["status"] == "open" and t["priority"] == "high"]
body = json.dumps({"ids": ids, "owner": "Lin", "add_tag": "needs-review"}).encode()
req = urllib.request.Request(base + "/tickets/update", data=body, headers={"Content-Type": "application/json"})
urllib.request.urlopen(req).read()
