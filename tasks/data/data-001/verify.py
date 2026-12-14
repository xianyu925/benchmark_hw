from bench.checks import check, output_json, inputs_unchanged

def normalize(value):
    if not isinstance(value, list) or not all(isinstance(row, dict) and isinstance(row.get("order_id"), str) for row in value):
        return None
    return sorted(value, key=lambda row: row["order_id"])

def evaluate(workspace, task_dir):
    ledger = [{"order_id": "P1", "supplier_id": "S1", "quantity_pcs": 20, "amount": "190.00"},
              {"order_id": "P2", "supplier_id": "S2", "quantity_pcs": 3, "amount": "15.00"}]
    anomalies = [{"order_id": "P3", "reason": "unknown_supplier"}, {"order_id": "P4", "reason": "nonpositive_quantity"}]
    return [check("ledger", normalize(output_json(workspace / "ledger.json")) == ledger, "订单去重、关联、换算和金额正确"),
            check("anomalies", normalize(output_json(workspace / "anomalies.json")) == anomalies, "异常记录完整且原因正确"),
            check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["orders.csv", "suppliers.json"]), "保留全部输入", "constraint")]
