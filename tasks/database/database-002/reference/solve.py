import sys
from pathlib import Path

w = Path(sys.argv[1])
sql = """WITH eligible_invoices AS (
  SELECT i.customer_id, i.invoice_id, i.due_date, i.amount_cents,
         COALESCE(SUM(i.amount_cents) OVER (
           PARTITION BY i.customer_id
           ORDER BY i.due_date, i.invoice_id
           ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
         ), 0) AS prior_amount
  FROM invoices AS i
  WHERE i.issued_date <= '2026-03-31'
), pools AS (
  SELECT customer_id, SUM(amount_cents) AS paid_pool
  FROM payments
  WHERE paid_date <= '2026-03-31'
  GROUP BY customer_id
), allocated AS (
  SELECT e.customer_id, e.invoice_id, e.due_date, e.amount_cents,
         MAX(0, MIN(e.amount_cents, COALESCE(p.paid_pool, 0) - e.prior_amount)) AS paid_cents
  FROM eligible_invoices AS e
  LEFT JOIN pools AS p ON p.customer_id = e.customer_id
)
SELECT customer_id,
       invoice_id,
       amount_cents,
       paid_cents,
       amount_cents - paid_cents AS outstanding_cents,
       CASE
         WHEN amount_cents - paid_cents = 0 THEN 'paid'
         WHEN paid_cents > 0 THEN 'partial'
         ELSE 'open'
       END AS status,
       CASE
         WHEN amount_cents - paid_cents > 0 THEN
           MAX(0, CAST(julianday('2026-03-31') - julianday(due_date) AS INTEGER))
         ELSE 0
       END AS overdue_days
FROM allocated
ORDER BY customer_id, invoice_id;
"""
(w / "report.sql").write_text(sql, encoding="utf-8")
