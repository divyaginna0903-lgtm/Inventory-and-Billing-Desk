
import streamlit as st
import sqlite3
import pandas as pd
from datetime import datetime
from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

DB = "billing.db"

def get_db():
    return sqlite3.connect(DB)

def create_database():
    con = get_db()
    cur = con.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        barcode TEXT UNIQUE,
        name TEXT NOT NULL,
        price REAL NOT NULL,
        gst REAL DEFAULT 0,
        stock INTEGER DEFAULT 0,
        low_stock INTEGER DEFAULT 5
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS invoices(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_no TEXT UNIQUE,
        date TEXT,
        total REAL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS invoice_items(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_id INTEGER,
        product_id INTEGER,
        name TEXT,
        qty INTEGER,
        price REAL,
        gst REAL,
        total REAL
    )
    """)

    con.commit()
    con.close()

create_database()

st.set_page_config(
    page_title="Billing System",
    page_icon="🧾",
    layout="wide"
)

st.title("🧾 Billing Management System")

menu = st.sidebar.selectbox(
    "Menu",
    ["Billing", "Product Master", "Stock Alerts",
     "Sales Report", "Search Bills"]
)

# PRODUCT MASTER
if menu == "Product Master":

    st.header("Product Master")

    barcode = st.text_input("Barcode")
    name = st.text_input("Product Name")
    price = st.number_input("Price", min_value=0.0)
    gst = st.number_input("GST %", min_value=0.0)
    stock = st.number_input("Stock", min_value=0, step=1)
    low_stock = st.number_input("Low Stock Limit", min_value=0, value=5)

    if st.button("Add Product"):

        con = get_db()

        try:
            con.execute("""
            INSERT INTO products
            (barcode,name,price,gst,stock,low_stock)
            VALUES(?,?,?,?,?,?)
            """, (
                barcode or None, name, price, gst,
                int(stock), int(low_stock)
            ))

            con.commit()
            st.success("Product Added Successfully!")

        except sqlite3.IntegrityError:
            st.error("Barcode already exists.")

        finally:
            con.close()

    con = get_db()
    df = pd.read_sql_query("SELECT * FROM products", con)
    con.close()

    st.dataframe(df, use_container_width=True)


# BILLING
elif menu == "Billing":

    st.header("Create Bill")

    con = get_db()
    products = pd.read_sql_query(
        "SELECT * FROM products", con
    )
    con.close()

    if products.empty:
        st.warning("Add products in Product Master first.")
        st.stop()

    if "cart" not in st.session_state:
        st.session_state.cart = {}

    barcode = st.text_input("Scan Barcode")

    if st.button("Add Barcode"):

        match = products[
            products["barcode"].astype(str) == barcode.strip()
        ]

        if not match.empty:

            pid = int(match.iloc[0]["id"])
            available = int(match.iloc[0]["stock"])
            current = st.session_state.cart.get(pid, 0)

            if current < available:
                st.session_state.cart[pid] = current + 1
                st.rerun()
            else:
                st.error("Insufficient stock")

        else:
            st.error("Barcode not found")

    product_names = products["name"].tolist()

    selected = st.selectbox(
        "Select Product",
        product_names
    )

    qty = st.number_input(
        "Quantity",
        min_value=1,
        step=1
    )

    if st.button("Add Product to Cart"):

        row = products[products["name"] == selected].iloc[0]
        pid = int(row["id"])
        current = st.session_state.cart.get(pid, 0)

        if current + qty <= int(row["stock"]):
            st.session_state.cart[pid] = current + int(qty)
            st.rerun()
        else:
            st.error("Insufficient stock")

    cart_rows = []
    subtotal = 0
    gst_total = 0

    for pid, quantity in st.session_state.cart.items():

        row = products[products["id"] == pid].iloc[0]

        base = float(row["price"]) * quantity
        tax = base * float(row["gst"]) / 100
        total = base + tax

        cart_rows.append({
            "id": pid,
            "name": row["name"],
            "qty": quantity,
            "price": row["price"],
            "gst": row["gst"],
            "base": base,
            "tax": tax,
            "total": total
        })

        subtotal += base
        gst_total += tax

    if cart_rows:

        st.subheader("Shopping Cart")

        st.dataframe(
            pd.DataFrame(cart_rows),
            use_container_width=True
        )

        discount = st.number_input(
            "Discount Amount",
            min_value=0.0,
            max_value=float(subtotal)
        )

        grand_total = subtotal - discount + gst_total

        st.metric("Subtotal", f"₹{subtotal:.2f}")
        st.metric("GST", f"₹{gst_total:.2f}")
        st.metric("Grand Total", f"₹{grand_total:.2f}")

        if st.button("Complete Sale"):

            con = get_db()
            cur = con.cursor()

            try:
                cur.execute("BEGIN IMMEDIATE")

                for item in cart_rows:
                    cur.execute("""
                    UPDATE products
                    SET stock = stock - ?
                    WHERE id = ? AND stock >= ?
                    """, (
                        item["qty"],
                        item["id"],
                        item["qty"]
                    ))

                    if cur.rowcount != 1:
                        raise ValueError(
                            "Insufficient stock for " + item["name"]
                        )

                cur.execute("""
                INSERT INTO invoices(invoice_no,date,total)
                VALUES(NULL,?,?)
                """, (
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    grand_total
                ))

                invoice_id = cur.lastrowid
                invoice_no = f"INV-{invoice_id:06d}"

                cur.execute("""
                UPDATE invoices
                SET invoice_no=?
                WHERE id=?
                """, (invoice_no, invoice_id))

                for item in cart_rows:

                    cur.execute("""
                    INSERT INTO invoice_items
                    (invoice_id,product_id,name,qty,price,gst,total)
                    VALUES(?,?,?,?,?,?,?)
                    """, (
                        invoice_id,
                        item["id"],
                        item["name"],
                        item["qty"],
                        item["price"],
                        item["gst"],
                        item["total"]
                    ))

                con.commit()

                st.session_state.last_invoice = invoice_no
                st.session_state.last_total = grand_total
                st.session_state.cart = {}

                st.success(
                    f"Sale completed! Invoice: {invoice_no}"
                )

            except Exception as e:
                con.rollback()
                st.error(str(e))

            finally:
                con.close()

        if st.button("Clear Cart"):
            st.session_state.cart = {}
            st.rerun()


# LOW STOCK
elif menu == "Stock Alerts":

    st.header("Low Stock Products")

    con = get_db()

    df = pd.read_sql_query("""
    SELECT name,barcode,stock,low_stock
    FROM products
    WHERE stock <= low_stock
    """, con)

    con.close()

    if df.empty:
        st.success("All products have sufficient stock")
    else:
        st.warning("Products need restocking")
        st.dataframe(df, use_container_width=True)


# SALES REPORT
elif menu == "Sales Report":

    st.header("Daily Sales Report")

    con = get_db()

    df = pd.read_sql_query("""
    SELECT DATE(date) AS day,
           SUM(total) AS sales
    FROM invoices
    GROUP BY DATE(date)
    ORDER BY day
    """, con)

    con.close()

    if not df.empty:
        st.dataframe(df)
        st.line_chart(df.set_index("day")["sales"])
    else:
        st.info("No sales available")


# SEARCH BILLS
elif menu == "Search Bills":

    st.header("Search Products and Bills")

    search = st.text_input("Search by product or invoice")

    con = get_db()

    bills = pd.read_sql_query("""
    SELECT * FROM invoices
    """, con)

    products = pd.read_sql_query("""
    SELECT * FROM products
    """, con)

    con.close()

    if search:

        st.subheader("Matching Bills")

        st.dataframe(
            bills[
                bills["invoice_no"].astype(str)
                .str.contains(search, case=False, na=False)
            ]
        )

        st.subheader("Matching Products")

        st.dataframe(
            products[
                products["name"].astype(str)
                .str.contains(search, case=False, na=False)
            ]
        )

    else:
        st.dataframe(bills)
