import json
import os
import urllib.error
import urllib.request
base = os.environ["BENCH_BASE_URL"]
def call(path, body=None, post=False):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else b"" if post else None,
                                 headers={"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as exc:
        if exc.code != 503:
            raise
        return json.load(exc)
call("/api/items")
call("/api/reservations", {"request_id": "req-demo", "lab_id": "LAB-A", "item": "microscope", "quantity": 1})
row = call("/api/reservations?request_id=req-demo")["reservations"][0]
call("/api/reservations/" + row["id"] + "/confirm", post=True)
assert call("/api/reservations?request_id=req-demo")["reservations"][0]["confirmed"]
