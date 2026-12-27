"""Sample repository queries demonstrating sql-drift-guard checks."""

import sqlite3


def get_active_user(conn: sqlite3.Connection, user_id: int):
    # Valid SELECT query
    query = """
        SELECT id, email, full_name, role
        FROM users
        WHERE id = ?
    """
    return conn.execute(query, (user_id,)).fetchone()


def list_user_orders(conn: sqlite3.Connection, user_id: int):
    # Valid aliased JOIN query
    query = """
        SELECT u.email, o.id, o.status, o.total_cents
        FROM users u
        JOIN orders o ON u.id = o.user_id
        WHERE u.id = ?
        ORDER BY o.created_at DESC
    """
    return conn.execute(query, (user_id,)).fetchall()


def create_order(conn: sqlite3.Connection, user_id: int, total_cents: int):
    # Valid INSERT query
    query = """
        INSERT INTO orders (user_id, status, total_cents, created_at)
        VALUES (?, 'pending', ?, datetime('now'))
    """
    conn.execute(query, (user_id, total_cents))


def get_user_contact_broken(conn: sqlite3.Connection, user_id: int):
    # BUG: 'user_email' was renamed to 'email' in schema.sql
    query = "SELECT id, user_email FROM users WHERE id = ?"
    return conn.execute(query, (user_id,)).fetchone()


def get_order_payments_broken(conn: sqlite3.Connection, order_id: int):
    # BUG: 'payments' table does not exist in schema.sql
    query = "SELECT id, amount_cents FROM payments WHERE order_id = ?"
    return conn.execute(query, (order_id,)).fetchall()


def get_high_value_orders_broken(conn: sqlite3.Connection, min_cents: int):
    # BUG: 'o.total_amount' does not exist on orders (should be 'o.total_cents')
    query = """
        SELECT u.email, o.total_amount
        FROM users u
        JOIN orders o ON u.id = o.user_id
        WHERE o.total_amount >= ?
    """
    return conn.execute(query, (min_cents,)).fetchall()
