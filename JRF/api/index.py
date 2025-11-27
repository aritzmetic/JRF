from flask import Flask, render_template, request, jsonify, redirect, url_for, session, make_response
from datetime import datetime, timedelta
from werkzeug.utils import secure_filename
import json
import os
import uuid
import sys
import csv
import io

# ------------------------------
# CONFIGURATION
# ------------------------------
try:
    sys.stdout.reconfigure(encoding='utf-8')
except:
    pass

CURRENT_FILE = os.path.abspath(__file__)
BASE_DIR = os.path.dirname(CURRENT_FILE)
TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR   = os.path.join(BASE_DIR, "static")
UPLOAD_FOLDER = os.path.join(STATIC_DIR, "uploads")

app = Flask(__name__, template_folder=TEMPLATE_DIR, static_folder=STATIC_DIR)
app.secret_key = "jrf_peanut_butter_secure_key"
app.permanent_session_lifetime = timedelta(days=31)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ------------------------------
# DATA MANAGEMENT
# ------------------------------
FILES = {
    "products": os.path.join(BASE_DIR, "products.json"),
    "orders": os.path.join(BASE_DIR, "orders.json"),
    "users": os.path.join(BASE_DIR, "users.json"),
}

def load_data(key):
    path = FILES[key]
    if not os.path.exists(path):
        with open(path, "w") as f: json.dump([], f)
        return []
    try:
        with open(path, "r") as f: return json.load(f)
    except: return []

def save_data(key, data):
    with open(FILES[key], "w") as f: json.dump(data, f, indent=4)

products = load_data("products")
orders   = load_data("orders")
users    = load_data("users")

def get_current_user():
    if "user_email" in session:
        return next((u for u in users if u["email"] == session["user_email"]), None)
    return None

@app.context_processor
def inject_globals():
    cart = session.get("cart", {})
    return {
        "cart_count": sum(cart.values()) if cart else 0,
        "user": get_current_user(),
        "active_tab": request.endpoint or "",
    }

# ------------------------------
# PUBLIC ROUTES
# ------------------------------
@app.route("/")
def home():
    return render_template("index.html", products=products)

@app.route("/cart")
def view_cart():
    cart = session.get("cart", {})
    items = []
    total = 0
    # Safe load: remove items if product deleted
    for pid in list(cart.keys()):
        qty = cart[pid]
        prod = next((p for p in products if p["id"] == int(pid)), None)
        if prod:
            subtotal = prod["price"] * qty
            total += subtotal
            items.append({**prod, "qty": qty, "subtotal": subtotal})
        else:
            del cart[pid]
            session["cart"] = cart
    return render_template("cart.html", items=items, total=total)

@app.route("/orders")
def user_orders():
    user = get_current_user()
    if not user: return redirect(url_for("login_page"))
    my_orders = [o for o in orders if o.get("customer", {}).get("email") == user["email"]]
    return render_template("orders.html", orders=reversed(my_orders))

# ------------------------------
# AUTH ROUTES
# ------------------------------
@app.route("/account", methods=["GET", "POST"])
def account_page():
    user = get_current_user()
    if not user: return redirect(url_for("login_page"))
    if request.method == "POST":
        user["name"] = request.form.get("name")
        user["contact"] = request.form.get("contact")
        user["address"] = request.form.get("address")
        save_data("users", users)
        return render_template("account.html", success="Profile updated successfully!")
    return render_template("account.html")

@app.route("/login", methods=["GET", "POST"])
def login_page():
    if request.method == "POST":
        email = request.form.get("email")
        pwd = request.form.get("password")
        found = next((u for u in users if u["email"] == email and u["password"] == pwd), None)
        if found:
            session.permanent = True
            session["user_email"] = email
            return redirect(url_for("home"))
        return render_template("login.html", error="Invalid credentials")
    return render_template("login.html")

@app.route("/signup", methods=["GET", "POST"])
def signup_page():
    if request.method == "POST":
        email = request.form.get("email")
        if any(u["email"] == email for u in users):
            return render_template("signup.html", error="Email already exists")
        new_user = {
            "id": str(uuid.uuid4()),
            "email": email,
            "password": request.form.get("password"),
            "name": request.form.get("name"),
            "contact": "",
            "address": "",
            "joined": datetime.now().strftime("%Y-%m-%d"),
        }
        users.append(new_user)
        save_data("users", users)
        session["user_email"] = email
        return redirect(url_for("account_page"))
    return render_template("signup.html")

@app.route("/logout")
def logout():
    session.pop("user_email", None)
    return redirect(url_for("login_page"))

# ------------------------------
# SHOPPING API
# ------------------------------
@app.route("/api/add_to_cart", methods=["POST"])
def add_to_cart():
    try:
        if not request.json: return jsonify({"error": "Invalid data"}), 400
        pid = str(request.json.get("id"))
        qty = int(request.json.get("qty", 1)) 
        
        prod = next((p for p in products if p["id"] == int(pid)), None)
        
        if not prod: return jsonify({"error": "Product not found"}), 404
        if prod["stock"] < qty: return jsonify({"error": "Not enough stock"}), 400
        
        cart = session.get("cart", {})
        cart[pid] = cart.get(pid, 0) + qty
        session["cart"] = cart
        return jsonify({"success": True})
    except Exception as e: return jsonify({"error": str(e)}), 500

@app.route("/api/update_cart", methods=["POST"])
def update_cart_item():
    try:
        pid = str(request.json.get("id"))
        action = request.json.get("action")
        cart = session.get("cart", {})
        if pid in cart:
            if action == "increase":
                 prod = next((p for p in products if p["id"] == int(pid)), None)
                 if prod and cart[pid] < prod["stock"]: cart[pid] += 1
            elif action == "decrease":
                if cart[pid] > 1: cart[pid] -= 1
            elif action == "remove":
                del cart[pid]
        session["cart"] = cart
        return jsonify({"success": True})
    except Exception as e: return jsonify({"error": str(e)}), 500

@app.route("/api/checkout", methods=["POST"])
def checkout():
    try:
        user = get_current_user()
        if not user: return jsonify({"error": "Login required"}), 401
        
        data = request.json
        contact = str(data.get("contact", "")).strip()
        address = str(data.get("address", "")).strip()
        
        if not address: return jsonify({"error": "Address is required"}), 400

        cart = session.get("cart", {})
        if not cart: return jsonify({"error": "Cart is empty"}), 400

        items = []
        total = 0
        valid_cart_items = {} 

        # Validate items and check stock
        for pid, qty in cart.items():
            prod = next((p for p in products if p["id"] == int(pid)), None)
            
            if not prod: continue # Skip deleted products
            
            if prod["stock"] < qty: 
                return jsonify({"error": f"Not enough stock for {prod['name']}"}), 400
            
            items.append({
                "name": prod["name"], "size": prod["size"], 
                "qty": qty, "price": prod["price"], 
                "image": prod.get("image", "")
            })
            total += prod["price"] * qty
            valid_cart_items[pid] = qty

        if not items:
            session["cart"] = {}
            return jsonify({"error": "Cart items no longer available"}), 400

        # Deduct Stock
        for pid, qty in valid_cart_items.items():
            prod = next((p for p in products if p["id"] == int(pid)), None)
            if prod: prod["stock"] -= qty
        save_data("products", products)

        new_order = {
            "id": len(orders) + 1001,
            "customer": { "name": data.get("name", "Unknown"), "contact": contact, "address": address, "email": user["email"] },
            "product_list": items, "total": total, "status": "Pending", "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        orders.append(new_order)
        save_data("orders", orders)
        session["cart"] = {}
        return jsonify({"success": True, "order_id": new_order["id"]})
    except Exception as e: return jsonify({"error": f"Server error: {str(e)}"}), 500

# ------------------------------
# USER ACTIONS
# ------------------------------
@app.route("/api/user/cancel_order", methods=["POST"])
def user_cancel_order():
    try:
        user = get_current_user()
        if not user: return jsonify({"error": "Login required"}), 401
        
        data = request.json
        order_id = int(data.get("order_id"))
        
        for order in orders:
            if order["id"] == order_id and order["customer"]["email"] == user["email"]:
                if order["status"] == "Pending":
                    order["status"] = "Cancelled"
                    
                    # Return Stock
                    for item in order["product_list"]:
                        for p in products:
                            if p["name"] == item["name"] and p["size"] == item["size"]:
                                p["stock"] += item["qty"]
                                break
                    
                    save_data("products", products)
                    save_data("orders", orders)
                    return jsonify({"success": True})
                else:
                    return jsonify({"error": "Cannot cancel processed orders"}), 400
                    
        return jsonify({"error": "Order not found"}), 404
    except Exception as e: return jsonify({"error": str(e)}), 500

@app.route("/api/download_history")
def download_history():
    user = get_current_user()
    if not user: return redirect(url_for("login_page"))
    
    my_orders = [o for o in orders if o.get("customer", {}).get("email") == user["email"]]
    
    si = io.StringIO()
    cw = csv.writer(si)
    cw.writerow(['Order ID', 'Date', 'Status', 'Total Price', 'Items'])
    for order in reversed(my_orders):
        item_str = "; ".join([f"{i['qty']}x {i['name']} ({i['size']})" for i in order['product_list']])
        cw.writerow([order['id'], order['date'], order['status'], order['total'], item_str])

    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = f"attachment; filename=My_JRF_Orders.csv"
    output.headers["Content-type"] = "text/csv"
    return output

# ------------------------------
# ADMIN ROUTES
# ------------------------------
@app.route("/admin", methods=["GET", "POST"])
def admin():
    # Login Logic
    if request.method == "POST":
        pwd = request.form.get("password")
        if pwd == "JRF":
            session["is_admin"] = True
            return redirect(url_for("admin"))
        else:
            return render_template("admin_login.html", error="Incorrect Password")

    # Guard Check
    if not session.get("is_admin"):
        return render_template("admin_login.html")

    active = [o for o in orders if o["status"] not in ["Delivered", "Cancelled"]]
    history = [o for o in orders if o["status"] in ["Delivered", "Cancelled"]]
    sales = sum(o["total"] for o in orders if o["status"] == "Delivered")
    return render_template("admin.html", products=products, active_orders=reversed(active), 
                         history_orders=reversed(history), stats={"sales": sales, "pending": len(active)})

@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    return redirect(url_for("home"))

@app.route("/admin/receipt/<int:order_id>")
def print_receipt(order_id):
    if not session.get("is_admin"): return redirect(url_for("admin"))
    order = next((o for o in orders if o["id"] == order_id), None)
    if not order: return "Order not found", 404
    return render_template("receipt.html", order=order)

@app.route("/api/admin/order_status", methods=["POST"])
def update_order_status():
    if not session.get("is_admin"): return jsonify({"error": "Unauthorized"}), 403
    try:
        data = request.json
        for order in orders:
            if order["id"] == int(data["id"]):
                order["status"] = data["status"]
                save_data("orders", orders)
                return jsonify({"success": True})
        return jsonify({"error": "Not found"}), 404
    except: return jsonify({"error": "Error"}), 500

@app.route("/api/admin/update_stock", methods=["POST"])
def update_stock():
    if not session.get("is_admin"): return jsonify({"error": "Unauthorized"}), 403
    try:
        data = request.json
        pid = int(data.get("id"))
        new_stock = int(data.get("stock"))
        for p in products:
            if p["id"] == pid:
                p["stock"] = new_stock
                save_data("products", products)
                return jsonify({"success": True})
        return jsonify({"error": "Product not found"}), 404
    except: return jsonify({"error": "Error"}), 500

@app.route("/api/admin/product", methods=["POST", "DELETE"])
def manage_product():
    if not session.get("is_admin"): return jsonify({"error": "Unauthorized"}), 403
    global products
    try:
        if request.method == "DELETE":
            data = request.json
            products = [p for p in products if p["id"] != int(data["id"])]
            save_data("products", products)
            return jsonify({"success": True})

        file = request.files.get("image")
        filename = ""
        if file and file.filename != "":
            filename = secure_filename(f"{uuid.uuid4().hex[:8]}_{file.filename}")
            file.save(os.path.join(UPLOAD_FOLDER, filename))

        new_product = {
            "id": int(datetime.now().timestamp()),
            "name": request.form.get("name"),
            "size": request.form.get("size"),
            "price": float(request.form.get("price")),
            "stock": int(request.form.get("stock")),
            "image": filename,
        }
        products.append(new_product)
        save_data("products", products)
        return jsonify({"success": True})
    except: return jsonify({"error": "Error"}), 500

@app.route("/api/admin/download_history")
def download_admin_history():
    if not session.get("is_admin"): return redirect(url_for("admin"))
    
    history_orders = [o for o in orders if o["status"] in ["Delivered", "Cancelled"]]
    
    si = io.StringIO()
    cw = csv.writer(si)
    cw.writerow(['Order ID', 'Date', 'Customer Name', 'Contact', 'Address', 'Status', 'Total Sales', 'Items Purchased'])
    
    for order in reversed(history_orders):
        item_str = "; ".join([f"{i['qty']}x {i['name']} ({i['size']})" for i in order['product_list']])
        cw.writerow([
            order['id'], 
            order['date'], 
            order['customer']['name'],
            order['customer']['contact'],
            order['customer']['address'],
            order['status'], 
            order['total'], 
            item_str
        ])

    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = f"attachment; filename=Admin_Sales_Report_{datetime.now().strftime('%Y%m%d')}.csv"
    output.headers["Content-type"] = "text/csv"
    return output

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0")