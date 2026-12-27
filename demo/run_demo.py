"""Create, seed, and query the SQLite demo database (demo/demo.db).

Usage:
    python demo/run_demo.py
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from rich import box
from rich.console import Console
from rich.table import Table

DEMO_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = DEMO_DIR / "schema.sql"
DB_PATH = DEMO_DIR / "demo.db"

if str(DEMO_DIR) not in sys.path:
    sys.path.insert(0, str(DEMO_DIR))

import queries_broken  # noqa: E402
import queries_fixed  # noqa: E402


def build_demo_database(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Recreate and seed demo/demo.db from demo/schema.sql."""
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    conn.executemany(
        "INSERT INTO users (email, full_name, role, is_active) VALUES (?, ?, ?, ?)",
        [
            ("alice@acme.dev", "Alice Chen", "admin", 1),
            ("bob@acme.dev", "Bob Patel", "customer", 1),
            ("carol@acme.dev", "Carol Diaz", "customer", 1),
        ],
    )

    conn.executemany(
        "INSERT INTO products (sku, name, price_cents, stock_qty) VALUES (?, ?, ?, ?)",
        [
            ("KB-MECH-01", "Mechanical Keyboard", 12900, 18),
            ("MS-ERGO-02", "Ergonomic Mouse", 7900, 4),
            ("HD-USB-03", "USB-C Dock", 14900, 9),
        ],
    )

    conn.executemany(
        "INSERT INTO orders (user_id, status, total_cents) VALUES (?, ?, ?)",
        [
            (2, "paid", 20800),
            (3, "paid", 14900),
            (1, "pending", 12900),
        ],
    )

    conn.executemany(
        """
        INSERT INTO order_items (order_id, product_id, quantity, unit_price_cents)
        VALUES (?, ?, ?, ?)
        """,
        [
            (1, 1, 1, 12900),
            (1, 2, 1, 7900),
            (2, 3, 1, 14900),
            (3, 1, 1, 12900),
        ],
    )

    conn.commit()
    return conn


def main() -> None:
    console = Console()
    conn = build_demo_database()

    try:
        console.print(f"[bold green]✓ Seeded demo database:[/bold green] demo/demo.db\n")

        # 1. Table row counts
        counts = Table(title="Seeded Tables (demo/demo.db)", box=box.ROUNDED, header_style="bold cyan")
        counts.add_column("Table", style="bold white")
        counts.add_column("Rows", justify="right", style="green")
        for tbl in ("users", "products", "orders", "order_items"):
            row_count = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            counts.add_row(tbl, str(row_count))
        console.print(counts)

        # 2. Valid joined query results
        paid_orders = queries_fixed.get_order_totals(conn, "paid")
        orders_table = Table(title="Paid Orders (queries_fixed.py)", box=box.ROUNDED, header_style="bold cyan")
        orders_table.add_column("Order #", justify="right")
        orders_table.add_column("Customer")
        orders_table.add_column("Email", style="dim")
        orders_table.add_column("Total", justify="right", style="bold green")
        for full_name, email, order_id, _status, total_cents in paid_orders:
            orders_table.add_row(str(order_id), full_name, email, f"${total_cents / 100:.2f}")
        console.print(orders_table)

        # 3. Low stock alert
        low_stock = queries_fixed.find_low_stock(conn, threshold=10)
        console.print("[bold cyan]Low stock (< 10 units):[/bold cyan]")
        for _pid, sku, name, qty in low_stock:
            console.print(f"  • {sku} — {name} ({qty} left)")

        # 4. Show runtime crash that sql-drift-guard catches statically
        console.print("\n[bold red]Without sql-drift-guard (runtime crash):[/bold red]")
        try:
            queries_broken.get_customer_email_broken(conn, 1)
        except sqlite3.OperationalError as exc:
            console.print(f"  sqlite3.OperationalError: {exc}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
