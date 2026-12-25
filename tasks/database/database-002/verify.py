import contextlib
import functools
import sqlite3
import tempfile
from datetime import date, timedelta
from pathlib import Path

from bench.checks import check, inputs_unchanged

COLUMNS = ["symbol", "max_profit_cents", "buy_dates", "sell_dates"]
SCHEMA = """
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE prices(
  symbol TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  price_cents INTEGER NOT NULL CHECK(price_cents > 0),
  PRIMARY KEY(symbol, trade_date)
);
"""


def oracle(market, k, fee, cooldown, max_hold, global_max):
    curves = {}
    for symbol in sorted(market):
        prices = market[symbol]
        curve = []
        for cap in range(k + 1):
            @functools.lru_cache(maxsize=None)
            def best(day, held, age, used, cooldown_left):
                if day == len(prices):
                    return 0 if not held else -10**15
                answer = -10**15
                if held:
                    answer = max(answer, prices[day] - fee + best(day + 1, False, 0, used + 1, cooldown))
                    if age < max_hold:
                        answer = max(answer, best(day + 1, True, age + 1, used, 0))
                else:
                    if cooldown_left > 0:
                        answer = best(day + 1, False, 0, used, cooldown_left - 1)
                    else:
                        answer = max(answer, best(day + 1, False, 0, used, 0))
                        if used < cap:
                            answer = max(answer, -prices[day] + best(day + 1, True, 1, used, 0))
                return answer
            curve.append(best(0, False, 0, 0, 0))
        curves[symbol] = curve
    dp = [-10**15] * (global_max + 1)
    dp[0] = 0
    for symbol in sorted(curves):
        nxt = [-10**15] * (global_max + 1)
        for budget in range(global_max + 1):
            if dp[budget] < -10**14:
                continue
            for used in range(min(k, global_max - budget) + 1):
                nxt[budget + used] = max(nxt[budget + used], dp[budget] + curves[symbol][used])
        dp = nxt
    return max(dp), curves


def make_database(path, market, k, fee, cooldown, max_hold, global_max):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT INTO settings VALUES(?,?)", [
            ("max_transactions", str(k)), ("fee_cents", str(fee)),
            ("cooldown_days", str(cooldown)), ("max_hold_days", str(max_hold)),
            ("global_max_transactions", str(global_max)),
        ])
        start = date(2026, 1, 5)
        rows, dates = [], {}
        for symbol, prices in market.items():
            dates[symbol] = []
            for index, price in enumerate(prices):
                day = (start + timedelta(days=index)).isoformat()
                dates[symbol].append(day)
                rows.append((symbol, day, price))
        conn.executemany("INSERT INTO prices VALUES(?,?,?)", rows)
        conn.commit()
    return dates


def validate_rows(rows, dates_map, market, k, fee, cooldown, max_hold, global_max, global_optimum):
    if not isinstance(rows, list) or len(rows) != len(market):
        return False, "row count differs"
    symbols = []
    total_profit = 0
    total_trades = 0
    for row in rows:
        if not isinstance(row, tuple) or len(row) != 4:
            return False, "row shape differs"
        symbol, profit, buys, sells = row
        if not isinstance(symbol, str) or symbol not in market:
            return False, "unknown symbol"
        symbols.append(symbol)
        if type(profit) is not int:
            return False, "profit is not an integer"
        if not isinstance(buys, str) or not isinstance(sells, str):
            return False, "date columns must be strings"
        if (buys == "") != (sells == ""):
            return False, "buy_dates and sell_dates must both be empty or both nonempty"
        if buys == "":
            if profit != 0:
                return False, "no-trade row must have zero profit"
            continue
        buy_list, sell_list = buys.split(","), sells.split(",")
        if any(not item for item in buy_list + sell_list):
            return False, "empty date token"
        if len(buy_list) != len(sell_list) or len(buy_list) > k:
            return False, "unpaired dates or too many transactions"
        total_trades += len(buy_list)
        if any(item != item.strip() or item != item.replace(" ", "") for item in buy_list + sell_list):
            return False, "date columns contain spaces"
        index = {day: position for position, day in enumerate(dates_map[symbol])}
        prices = market[symbol]
        total = 0
        previous_action = -1
        previous_sell = None
        for buy_date, sell_date in zip(buy_list, sell_list):
            if buy_date not in index or sell_date not in index:
                return False, "date is not a trading date for symbol"
            bi, si = index[buy_date], index[sell_date]
            if bi <= previous_action or si <= bi:
                return False, "actions are not in strictly increasing order"
            if previous_sell is not None and bi - previous_sell <= cooldown:
                return False, "cooldown violated"
            if si - bi > max_hold:
                return False, "max holding span violated"
            total += prices[si] - prices[bi] - fee
            previous_action = si
            previous_sell = si
        if total != profit:
            return False, "reported profit does not equal the supplied trades"
        total_profit += profit
    if total_trades > global_max:
        return False, "global transaction budget violated"
    if total_profit != global_optimum:
        return False, "portfolio profit is not globally optimal"
    if symbols != sorted(market):
        return False, "symbols must be unique and sorted ascending"
    return True, ""


def run_query(sql, path, dates_map, market, k, fee, cooldown, max_hold, global_max, global_optimum):
    if not isinstance(sql, str) or not sql.strip():
        return False, False, "report.sql is empty"
    try:
        with contextlib.closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
            conn.execute("PRAGMA query_only=ON")
            cursor = conn.execute(sql)
            names = [column[0].lower() for column in cursor.description or []]
            rows = [tuple(row) for row in cursor.fetchall()]
        if names != COLUMNS:
            return False, False, "wrong columns: " + repr(names)
        valid, error = validate_rows(rows, dates_map, market, k, fee, cooldown, max_hold, global_max, global_optimum)
        return True, valid, error
    except sqlite3.Error as exc:
        return False, False, type(exc).__name__ + ": " + str(exc)


def evaluate(workspace, task_dir):
    try:
        sql = (workspace / "report.sql").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        sql = ""

    with contextlib.closing(sqlite3.connect(f"file:{task_dir / 'input' / 'market.sqlite'}?mode=ro", uri=True)) as conn:
        settings = {key: int(value) for key, value in conn.execute("SELECT key,value FROM settings")}
        visible_market, visible_dates = {}, {}
        for symbol, day, price in conn.execute("SELECT symbol,trade_date,price_cents FROM prices ORDER BY symbol,trade_date"):
            visible_market.setdefault(symbol, []).append(price)
            visible_dates.setdefault(symbol, []).append(day)
    k, fee = settings["max_transactions"], settings["fee_cents"]
    cooldown, max_hold = settings["cooldown_days"], settings["max_hold_days"]
    global_max = settings["global_max_transactions"]
    visible_want, _ = oracle(visible_market, k, fee, cooldown, max_hold, global_max)
    visible_db = task_dir / "input" / "market.sqlite"
    columns_ok, visible_ok, visible_error = run_query(
        sql, visible_db, visible_dates, visible_market, k, fee, cooldown, max_hold, global_max, visible_want)

    hidden_ok = True
    hidden_errors = []
    fixtures = [
        (1, 2, 0, 3, 1, {"S1": [5, 1, 4, 2, 8], "S2": [5, 4, 3, 2, 1]}),
        (2, 0, 1, 4, 2, {"X": [1, 10, 2, 9, 3, 8], "Y": [6, 7, 1, 5, 2, 4, 3, 7], "Z": [3, 3, 3]}),
        (3, 5, 1, 3, 4, {"W": [9, 1, 6, 2, 8, 1, 7, 3, 10, 2, 9, 4, 11],
                         "Q": [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]}),
        (0, 4, 2, 5, 2, {"ZERO": [1, 5, 2, 9]}),
        (4, 1, 0, 2, 3, {"T": [1, 9, 2, 8, 1, 7, 2, 10, 1, 6, 2, 9]}),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        for index, (hidden_k, hidden_fee, hidden_cd, hidden_h, hidden_g, market) in enumerate(fixtures):
            path = Path(tmp) / ("hidden-%d.sqlite" % index)
            dates = make_database(path, market, hidden_k, hidden_fee, hidden_cd, hidden_h, hidden_g)
            want, _ = oracle(market, hidden_k, hidden_fee, hidden_cd, hidden_h, hidden_g)
            columns, rows_ok, error_message = run_query(
                sql, path, dates, market, hidden_k, hidden_fee, hidden_cd, hidden_h, hidden_g, want)
            if not columns or not rows_ok:
                hidden_ok = False
                hidden_errors.append("fixture %d: %s" % (index + 1, error_message or "wrong columns"))
    return [
        check("query_contract", columns_ok, "report.sql 为可只读执行的单条查询且返回约定四列" +
              ("" if columns_ok else "：" + visible_error)),
        check("visible_report", visible_ok, "可见行情的最优收益与交易日期方案均正确" +
              ("" if visible_ok else "：" + visible_error)),
        check("hidden_sql_semantics", hidden_ok, "通用 SQL 在不同参数与隐藏行情上返回最优收益及合法日期方案" +
              ("" if hidden_ok else "：" + "; ".join(hidden_errors))),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["market.sqlite"]),
              "原始行情数据库保持原样", "constraint"),
    ]
