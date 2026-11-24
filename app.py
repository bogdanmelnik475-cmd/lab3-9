import os
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, abort
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from flasgger import Swagger

db = SQLAlchemy()

def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY", "change-this-secret-in-production"),
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", "sqlite:///printing_store.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    if test_config:
        app.config.update(test_config)
    db.init_app(app)
    Swagger(app)

    class User(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        username = db.Column(db.String(80), unique=True, nullable=False)
        email = db.Column(db.String(120), unique=True, nullable=False)
        password_hash = db.Column(db.String(255), nullable=False)
        role = db.Column(db.String(20), default="customer", nullable=False)
        orders = db.relationship("Order", backref="customer", lazy=True)

    class Client(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        full_name = db.Column(db.String(120), nullable=False)
        email = db.Column(db.String(120), nullable=False)
        phone = db.Column(db.String(30), default="")

    class Category(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        name = db.Column(db.String(80), unique=True, nullable=False)
        parent_id = db.Column(db.Integer, db.ForeignKey("category.id"), nullable=True)

    class Product(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        name = db.Column(db.String(120), nullable=False)
        description = db.Column(db.Text, default="")
        price = db.Column(db.Float, nullable=False)
        stock = db.Column(db.Integer, default=0)
        category_id = db.Column(db.Integer, db.ForeignKey("category.id"), nullable=True)
        category = db.relationship("Category")
        order_items = db.relationship("OrderItem", backref="product", lazy=True)

    class Order(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
        status = db.Column(db.String(30), default="Нове", nullable=False)
        created_at = db.Column(db.DateTime, default=datetime.utcnow)
        items = db.relationship("OrderItem", backref="order", cascade="all, delete-orphan")

    class OrderItem(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        order_id = db.Column(db.Integer, db.ForeignKey("order.id"), nullable=False)
        product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
        quantity = db.Column(db.Integer, nullable=False, default=1)

    class Feedback(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        name = db.Column(db.String(100), nullable=False)
        email = db.Column(db.String(120), nullable=False)
        message = db.Column(db.Text, nullable=False)
        created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Expose models for tests and extensions.
    app.db = db
    app.models = dict(User=User, Client=Client, Category=Category, Product=Product,
                      Order=Order, OrderItem=OrderItem, Feedback=Feedback)

    def current_user():
        uid = session.get("user_id")
        return db.session.get(User, uid) if uid else None

    def admin_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user or user.role != "admin":
                flash("Потрібні права адміністратора.", "error")
                return redirect(url_for("login"))
            return fn(*args, **kwargs)
        return wrapper

    def product_json(p):
        return {"id": p.id, "name": p.name, "description": p.description,
                "price": p.price, "stock": p.stock, "category_id": p.category_id}

    @app.context_processor
    def inject_user():
        return {"logged_user": current_user()}

    @app.route("/")
    def home():
        products = Product.query.order_by(Product.id.desc()).limit(6).all()
        return render_template("home.html", products=products)

    @app.route("/about")
    def about():
        return render_template("about.html")

    @app.route("/services")
    def services():
        return render_template("services.html")

    @app.route("/contacts")
    def contacts():
        return render_template("contacts.html")

    @app.route("/shop")
    def shop():
        q = request.args.get("q", "").strip()
        category_id = request.args.get("category", type=int)
        query = Product.query
        if q:
            query = query.filter(Product.name.ilike(f"%{q}%"))
        if category_id:
            query = query.filter_by(category_id=category_id)
        return render_template("shop.html", products=query.order_by(Product.name).all(),
                               categories=Category.query.all(), q=q, category_id=category_id)

    @app.route("/feedback", methods=["GET", "POST"])
    def feedback():
        if request.method == "POST":
            name, email, message = (request.form.get(k, "").strip() for k in ("name", "email", "message"))
            if not name or "@" not in email or len(message) < 3:
                flash("Перевірте ім’я, email та текст відгуку.", "error")
            else:
                db.session.add(Feedback(name=name, email=email, message=message))
                db.session.commit()
                flash("Дякуємо за відгук!", "success")
                return redirect(url_for("feedback"))
        return render_template("feedback.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            if len(username) < 3 or "@" not in email or len(password) < 6:
                flash("Ім’я від 3 символів, коректний email, пароль від 6 символів.", "error")
            elif User.query.filter((User.username == username) | (User.email == email)).first():
                flash("Користувач з таким ім’ям або email вже існує.", "error")
            else:
                user = User(username=username, email=email, password_hash=generate_password_hash(password))
                db.session.add(user); db.session.commit()
                session["user_id"] = user.id
                return redirect(url_for("shop"))
        return render_template("auth.html", mode="register")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = User.query.filter_by(username=request.form.get("username", "").strip()).first()
            if user and check_password_hash(user.password_hash, request.form.get("password", "")):
                session["user_id"] = user.id
                return redirect(url_for("admin" if user.role == "admin" else "shop"))
            flash("Неправильний логін або пароль.", "error")
        return render_template("auth.html", mode="login")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("home"))

    @app.route("/order/<int:product_id>", methods=["POST"])
    def create_order(product_id):
        user = current_user()
        if not user:
            flash("Увійдіть, щоб оформити замовлення.", "error")
            return redirect(url_for("login"))
        product = db.session.get(Product, product_id)
        quantity = request.form.get("quantity", 1, type=int)
        if not product or quantity is None or quantity < 1 or quantity > product.stock:
            flash("Товар недоступний або некоректна кількість.", "error")
        else:
            order = Order(user_id=user.id)
            db.session.add(order); db.session.flush()
            db.session.add(OrderItem(order_id=order.id, product_id=product.id, quantity=quantity))
            product.stock -= quantity
            db.session.commit()
            flash(f"Замовлення №{order.id} створено.", "success")
        return redirect(url_for("shop"))

    @app.route("/my-orders")
    def my_orders():
        user = current_user()
        if not user:
            return redirect(url_for("login"))
        return render_template("my_orders.html", orders=Order.query.filter_by(user_id=user.id).order_by(Order.created_at.desc()).all())

    @app.route("/admin")
    @admin_required
    def admin():
        return render_template("admin.html", products=Product.query.all(), orders=Order.query.all(),
                               feedbacks=Feedback.query.order_by(Feedback.created_at.desc()).all(),
                               clients=Client.query.all())

    @app.route("/admin/product", methods=["POST"])
    @admin_required
    def add_product():
        name = request.form.get("name", "").strip()
        price = request.form.get("price", type=float)
        stock = request.form.get("stock", 0, type=int)
        if not name or price is None or price <= 0 or stock is None or stock < 0:
            flash("Некоректні дані товару.", "error")
        else:
            db.session.add(Product(name=name, description=request.form.get("description", ""),
                                   price=price, stock=stock))
            db.session.commit()
            flash("Товар додано.", "success")
        return redirect(url_for("admin"))

    @app.route("/admin/product/<int:pid>/delete", methods=["POST"])
    @admin_required
    def delete_product(pid):
        p = db.session.get(Product, pid)
        if p and not p.order_items:
            db.session.delete(p); db.session.commit()
        else:
            flash("Товар не знайдено або він уже є в замовленні.", "error")
        return redirect(url_for("admin"))

    @app.route("/admin/order/<int:oid>/status", methods=["POST"])
    @admin_required
    def update_order(oid):
        order = db.session.get(Order, oid)
        status = request.form.get("status")
        if order and status in ["Нове", "Оплачено", "Відправлено", "Виконано", "Скасовано"]:
            order.status = status; db.session.commit()
        else:
            flash("Некоректне замовлення або статус.", "error")
        return redirect(url_for("admin"))

    @app.route("/admin/feedback/<int:fid>/delete", methods=["POST"])
    @admin_required
    def delete_feedback(fid):
        item = db.session.get(Feedback, fid)
        if item:
            db.session.delete(item); db.session.commit()
        return redirect(url_for("admin"))

    @app.route("/admin/client", methods=["POST"])
    @admin_required
    def add_client():
        name, email = request.form.get("full_name", "").strip(), request.form.get("email", "").strip()
        if name and "@" in email:
            db.session.add(Client(full_name=name, email=email, phone=request.form.get("phone", "")))
            db.session.commit()
        else:
            flash("Перевірте ім’я та email клієнта.", "error")
        return redirect(url_for("admin"))

    # REST API v1
    @app.get("/api/v1/products")
    def api_products():
        """Отримати список товарів.
        ---
        responses:
          200:
            description: Список товарів
        """
        return jsonify([product_json(p) for p in Product.query.all()])

    @app.get("/api/v1/products/<int:pid>")
    def api_product(pid):
        p = db.session.get(Product, pid)
        if not p: return jsonify(error="Товар не знайдено"), 404
        return jsonify(product_json(p))

    @app.post("/api/v1/products")
    def api_add_product():
        """Створити товар.
        ---
        parameters:
          - in: body
            name: body
            required: true
            schema:
              type: object
              required: [name, price]
              properties:
                name: {type: string}
                price: {type: number}
                stock: {type: integer}
        responses:
          201:
            description: Товар створено
          400:
            description: Некоректні дані
        """
        data = request.get_json(silent=True) or {}
        name, price = data.get("name"), data.get("price")
        try:
            price = float(price)
            stock = int(data.get("stock", 0))
            if not isinstance(name, str) or not name.strip() or price <= 0 or stock < 0:
                raise ValueError()
        except (TypeError, ValueError):
            return jsonify(error="Потрібні name, price > 0 та stock >= 0"), 400
        p = Product(name=name.strip(), description=str(data.get("description", "")), price=price, stock=stock)
        db.session.add(p); db.session.commit()
        return jsonify(product_json(p)), 201

    @app.put("/api/v1/products/<int:pid>")
    def api_update_product(pid):
        p = db.session.get(Product, pid)
        if not p: return jsonify(error="Товар не знайдено"), 404
        data = request.get_json(silent=True) or {}
        if "name" in data:
            if not isinstance(data["name"], str) or not data["name"].strip(): return jsonify(error="Некоректна назва"), 400
            p.name = data["name"].strip()
        if "price" in data:
            try:
                value = float(data["price"])
                if value <= 0: raise ValueError()
                p.price = value
            except (TypeError, ValueError): return jsonify(error="Ціна має бути більшою за 0"), 400
        if "stock" in data:
            try:
                value = int(data["stock"])
                if value < 0: raise ValueError()
                p.stock = value
            except (TypeError, ValueError): return jsonify(error="Залишок не може бути від’ємним"), 400
        db.session.commit()
        return jsonify(product_json(p))

    @app.delete("/api/v1/products/<int:pid>")
    def api_delete_product(pid):
        p = db.session.get(Product, pid)
        if not p: return jsonify(error="Товар не знайдено"), 404
        if p.order_items: return jsonify(error="Товар пов’язаний із замовленням"), 409
        db.session.delete(p); db.session.commit()
        return jsonify(message="Товар видалено")

    @app.get("/api/v1/feedback")
    def api_feedback():
        return jsonify([{"id": f.id, "name": f.name, "message": f.message} for f in Feedback.query.all()])

    @app.post("/api/v1/feedback")
    def api_add_feedback():
        data = request.get_json(silent=True) or {}
        name, email, message = data.get("name"), data.get("email"), data.get("message")
        if not all(isinstance(x, str) and x.strip() for x in [name, email, message]) or "@" not in email:
            return jsonify(error="Потрібні name, коректний email та message"), 400
        f = Feedback(name=name.strip(), email=email.strip(), message=message.strip())
        db.session.add(f); db.session.commit()
        return jsonify(id=f.id, message="Відгук збережено"), 201

    @app.get("/api/v2/products")
    def api_v2_products():
        return jsonify(version="2.0", count=Product.query.count(),
                       data=[product_json(p) for p in Product.query.all()])

    @app.get("/api")
    def api_page():
        return render_template("api.html")

    @app.get("/health")
    def health():
        try:
            db.session.execute(db.text("SELECT 1"))
            return jsonify(status="ok"), 200
        except Exception:
            return jsonify(status="error"), 503

    @app.errorhandler(404)
    def not_found(error):
        if request.path.startswith("/api/"): return jsonify(error="Ресурс не знайдено"), 404
        return render_template("404.html"), 404

    with app.app_context():
        db.create_all()
        if not User.query.filter_by(username="admin").first():
            db.session.add(User(username="admin", email="admin@example.com",
                                password_hash=generate_password_hash(os.getenv("ADMIN_PASSWORD", "admin123")),
                                role="admin"))
            db.session.commit()
        if Product.query.count() == 0:
            db.session.add_all([
                Product(name="PLA пластик 1 кг", description="Пластик для FDM-друку.", price=550, stock=20),
                Product(name="PETG пластик 1 кг", description="Міцний матеріал для функціональних деталей.", price=690, stock=15),
                Product(name="Сопло 0.4 мм", description="Латунне сопло для 3D-принтера.", price=120, stock=40),
            ])
            db.session.commit()
    return app

app = create_app()
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=os.getenv("FLASK_DEBUG") == "1")
