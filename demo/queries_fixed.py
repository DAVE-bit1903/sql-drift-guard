"""Clean, drift-free queries matching demo/schema.sql.

Run:
    sql-drift-guard check demo/queries_fixed.py --schema demo/schema.sql
"""

import sqlite3


def list_products(conn: sqlite3.Connection):
    query = """
        SELECT id, sku, name, price_cents, stock_qty
        FROM products
        WHERE stock_qty > 0
        ORDER BY price_cents ASC
    """
    return conn.execute(query).fetchall()


def get_customer_email(conn: sqlite3.Connection, user_id: int):
    query = "SELECT id, email FROM users WHERE id = ?"
    return conn.execute(query, (user_id,)).fetchone()


def get_order_totals(conn: sqlite3.Connection, status: str):
    query = """
        SELECT u.full_name, u.email, o.id, o.status, o.total_cents
        FROM users u
        JOIN orders o ON u.id = o.user_id
        WHERE o.status = ?
        ORDER BY o.created_at DESC
    """
    return conn.execute(query, (status,)).fetchall()


def get_order_line_items(conn: sqlite3.Connection, order_id: int):
    query = """
        SELECT p.sku, p.name, oi.quantity, oi.unit_price_cents
        FROM order_items oi
        JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = ?
        ORDER BY p.name ASC
    """
    return conn.execute(query, (order_id,)).fetchall()


def find_low_stock(conn: sqlite3.Connection, threshold: int = 10):
    query = "SELECT id, sku, name, stock_qty FROM products WHERE stock_qty < ?"
    return conn.execute(query, (threshold,)).fetchall()
