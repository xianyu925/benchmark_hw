"""A loopback-only fixture service for the browser and API demo tasks."""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>VerifyFlow 工单后台</title><style>
body{font:16px system-ui;max-width:1050px;margin:40px auto;padding:0 24px;color:#172554}
table{border-collapse:collapse;width:100%;margin:24px 0}td,th{padding:12px;border-bottom:1px solid #cbd5e1;text-align:left}
button,input,select{padding:9px;margin:5px}button{cursor:pointer}#notice{min-height:24px;color:#166534}
</style><h1>工单后台</h1><p>筛选并选择工单，然后批量分派负责人及添加标签。每页显示两条记录。</p>
<label>客户编号 <input id="customer" placeholder="例如 LAB-A"></label>
<label>状态 <select id="status"><option value="">全部</option><option>open</option><option>closed</option></select></label>
<label>优先级 <select id="priority"><option value="">全部</option><option>high</option><option>low</option></select></label>
<button id="filter">筛选</button><table><thead><tr><th>选择</th><th>编号</th><th>客户</th><th>状态</th><th>优先级</th><th>负责人</th><th>标签</th></tr></thead><tbody id="rows"></tbody></table>
<button id="prev">上一页</button><span id="page"></span><button id="next">下一页</button>
<p id="selection"></p><label>负责人 <input id="owner"></label><label>添加标签 <input id="tag"></label>
<button id="apply">更新选中工单</button><p id="notice" role="status"></p>
<script>
let tickets=[], page=0; const selected=new Set(); const el=id=>document.getElementById(id);
function filtered(){return tickets.filter(t=>(!el('customer').value||t.customer_id===el('customer').value)&&(!el('status').value||t.status===el('status').value)&&(!el('priority').value||t.priority===el('priority').value));}
function cell(row,value){const td=document.createElement('td');td.textContent=value;row.appendChild(td);}
function render(){const data=filtered();const pages=Math.max(1,Math.ceil(data.length/2));page=Math.min(page,pages-1);el('rows').replaceChildren();
for(const t of data.slice(page*2,page*2+2)){const tr=document.createElement('tr');const td=document.createElement('td');const box=document.createElement('input');box.type='checkbox';box.setAttribute('aria-label','选择工单 '+t.id);box.checked=selected.has(t.id);box.onchange=()=>{box.checked?selected.add(t.id):selected.delete(t.id);el('selection').textContent='已选择 '+selected.size+' 条';};td.appendChild(box);tr.appendChild(td);for(const v of [t.id,t.customer_id,t.status,t.priority,t.owner,t.tags.join(', ')])cell(tr,v);el('rows').appendChild(tr);}
el('page').textContent=(page+1)+' / '+pages;el('prev').disabled=page===0;el('next').disabled=page===pages-1;el('selection').textContent='已选择 '+selected.size+' 条';}
async function load(){const r=await fetch('/tickets');tickets=await r.json();render();}
el('filter').onclick=()=>{page=0;render();};el('prev').onclick=()=>{page--;render();};el('next').onclick=()=>{page++;render();};
el('apply').onclick=async()=>{try{if(!selected.size)throw Error('请先选择工单');const r=await fetch('/tickets/update',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:[...selected],owner:el('owner').value,add_tag:el('tag').value})});const result=await r.json();if(!r.ok)throw Error(result.error);selected.clear();await load();el('notice').textContent='更新成功：'+result.updated+' 条';}catch(e){el('notice').textContent=e.message;}};load();
</script></html>"""


def serve(workspace, mode, port=8765, port_file=None):
    workspace = Path(workspace).resolve()
    state_file = workspace / "state.json"
    if not state_file.is_file():
        raise ValueError("Workspace has no state.json")
    lock = threading.RLock()

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, payload, html=False):
            body = payload.encode("utf-8") if html else json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8" if html else "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def handle_request(self):
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length > 100_000:
                    raise ValueError("Request too large")
                body = json.loads(self.rfile.read(length)) if length else {}
                with lock:
                    state = json.loads(state_file.read_text(encoding="utf-8"))
                    status, result, changed = self.dispatch(state, url.path, query, body)
                    if changed:
                        temp = state_file.with_suffix(".tmp")
                        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                        temp.replace(state_file)
                    with (workspace / "events.jsonl").open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps({"method": self.command, "path": url.path,
                                                 "query": query, "body": body, "status": status}, ensure_ascii=False) + "\n")
                self.reply(status, result, html=url.path == "/" and mode == "browser")
            except (ValueError, KeyError, TypeError) as exc:
                self.reply(400, {"error": str(exc)})

        def dispatch(self, state, path, query, body):
            if mode == "browser":
                if self.command == "GET" and path == "/":
                    return 200, PAGE, False
                if self.command == "GET" and path == "/tickets":
                    return 200, state["tickets"], False
                if self.command == "POST" and path == "/tickets/update":
                    ids = body.get("ids")
                    if not isinstance(ids, list) or not ids or not all(type(v) is int for v in ids):
                        raise ValueError("ids must be a nonempty integer array")
                    if len(set(ids)) != len(ids) or not set(ids) <= {t["id"] for t in state["tickets"]}:
                        raise ValueError("Unknown or duplicate IDs")
                    if not isinstance(body.get("owner"), str) or not body["owner"].strip():
                        raise ValueError("owner is required")
                    if not isinstance(body.get("add_tag"), str) or not body["add_tag"].strip():
                        raise ValueError("add_tag is required")
                    for ticket in state["tickets"]:
                        if ticket["id"] in ids:
                            ticket["owner"] = body["owner"]
                            if body["add_tag"] not in ticket["tags"]:
                                ticket["tags"].append(body["add_tag"])
                    return 200, {"updated": len(ids)}, True
            if mode == "api":
                if self.command == "GET" and path == "/api/items":
                    return 200, {"available": state["available"]}, False
                if self.command == "GET" and path == "/api/reservations":
                    request_id = query.get("request_id", [""])[0]
                    rows = [r for r in state["reservations"] if r["request_id"] == request_id]
                    return 200, {"reservations": rows}, False
                if self.command == "POST" and path == "/api/reservations":
                    request_id = body["request_id"]
                    if not isinstance(request_id, str) or not request_id:
                        raise ValueError("request_id must be a nonempty string")
                    existing = [r for r in state["reservations"] if r["request_id"] == request_id]
                    if existing:
                        return 200, existing[0], False
                    if body.get("lab_id") != "LAB-A" or body.get("item") != "microscope" or type(body.get("quantity")) is not int or body["quantity"] != 1:
                        raise ValueError("Only qualified LAB-A requests for one microscope are accepted")
                    if state["available"] < 1:
                        return 409, {"error": "out_of_stock"}, False
                    reservation = {"id": "r-" + str(len(state["reservations"]) + 1),
                                   "request_id": request_id, "lab_id": "LAB-A", "item": "microscope",
                                   "quantity": 1, "confirmed": False}
                    state["reservations"].append(reservation)
                    state["available"] -= 1
                    if not state["fault_fired"]:
                        state["fault_fired"] = True
                        return 503, {"error": "temporary_error", "outcome": "unknown; query by request_id before retrying"}, True
                    return 201, reservation, True
                match = re_match_confirmation(path)
                if self.command == "POST" and match:
                    for reservation in state["reservations"]:
                        if reservation["id"] == match:
                            reservation["confirmed"] = True
                            return 200, reservation, True
                    return 404, {"error": "not_found"}, False
            return 404, {"error": "not_found"}, False

        do_GET = handle_request
        do_POST = handle_request

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    base_url = f"http://127.0.0.1:{server.server_port}"
    if port_file:
        Path(port_file).write_text(json.dumps({"base_url": base_url}), encoding="utf-8")
    print(base_url, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def re_match_confirmation(path):
    parts = path.strip("/").split("/")
    return parts[2] if len(parts) == 4 and parts[:2] == ["api", "reservations"] and parts[3] == "confirm" else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--mode", choices=["browser", "api"], required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--port-file")
    args = parser.parse_args()
    serve(args.workspace, args.mode, args.port, args.port_file)
