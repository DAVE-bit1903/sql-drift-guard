"""Intentionally drifted queries against demo/schema.sql.

Run:
    sql-drift-guard check demo/queries_broken.py --schema demo/schema.sql
"""

import sqlite3


def list_products(conn: sqlite3.Connection):
    # Valid query
    query = "SELECT id, sku, name, price_cents FROM products WHERE stock_qty > 0"
    return conn.execute(query).fetchall()


def get_customer_email_broken(conn: sqlite3.Connection, user_id: int):
    # BUG 1: 'user_email' was renamed to 'email' in demo/schema.sql
    query = "SELECT id, user_email FROM users WHERE id = ?"
    return conn.execute(query, (user_id,)).fetchone()


def get_order_payments_broken(conn: sqlite3.Connection, order_id: int):
    # BUG 2: 'payments' table does not exist in demo/schema.sql
    query = "SELECT id, amount_cents FROM payments WHERE order_id = ?"
    return conn.execute(query, (order_id,)).fetchall()


def get_order_totals_broken(conn: sqlite3.Connection, status: str):
    # BUG 3: 'o.total_amount' does not exist on orders (should be 'o.total_cents')
    query = """
        SELECT u.full_name, o.id, o.total_amount
        FROM users u
        JOIN orders o ON u.id = o.user_id
        WHERE o.status = ?
    """
    return conn.execute(query, (status,)).fetchall()


def find_low_stock_syntax_error(conn: sqlite3.Connection):
    # BUG 4: Malformed SQL caught as a syntax error
    query = "SELECT id, name FROM products WHERE (stock_qty < 5"
    return conn.execute(query).fetchall()
