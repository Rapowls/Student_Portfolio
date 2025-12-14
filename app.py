import os
from io import BytesIO
from datetime import datetime
from flask import Flask, render_template, redirect, url_for, request, flash, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt
from flask_login import (
    LoginManager,
    UserMixin,
    login_user,
    logout_user,
    login_required,
    current_user,
)
from werkzeug.utils import secure_filename
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
import sqlite3

# -----------------------
# App Configuration
# -----------------------
app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///portfolio.db"
app.config["SECRET_KEY"] = "replace_with_your_secret_key"

app.config["UPLOAD_FOLDER"] = os.path.join("static", "uploads")
app.config["PROFILE_PICS"] = os.path.join("static", "profile_pics")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB max

ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
os.makedirs(app.config["PROFILE_PICS"], exist_ok=True)

db = SQLAlchemy(app)
bcrypt = Bcrypt(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


# -----------------------
# Models
# -----------------------
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), nullable=False, unique=True)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    course = db.Column(db.String(100))
    bio = db.Column(db.Text)
    image_file = db.Column(db.String(255), nullable=True)  # <-- FIXED: single field
    is_admin = db.Column(db.Boolean, default=False)


class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text)
    image_file = db.Column(db.String(255))
    date_posted = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))


# -----------------------
# Helpers
# -----------------------
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS
    )


def ensure_user_image_column():
    con = sqlite3.connect("portfolio.db")
    try:
        cur = con.cursor()
        cur.execute("PRAGMA table_info(user);")
        cols = [r[1] for r in cur.fetchall()]
        if "image_file" not in cols:
            cur.execute("ALTER TABLE user ADD COLUMN image_file TEXT;")
            con.commit()
    except:
        pass
    finally:
        con.close()


with app.app_context():
    db.create_all()
    ensure_user_image_column()


def save_profile_picture(file_storage):
    filename = secure_filename(file_storage.filename)
    name, ext = os.path.splitext(filename)
    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
    filename = f"{name}_{timestamp}{ext}"

    save_path = os.path.join(app.config["PROFILE_PICS"], filename)
    file_storage.save(save_path)
    return filename


# -----------------------
# Routes
# -----------------------
@app.route("/")
def home():
    return render_template("home.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"].strip()
        email = request.form["email"].strip()
        password = request.form["password"]

        existing = User.query.filter(
            (User.email == email) | (User.username == username)
        ).first()

        if existing:
            flash("User or email already exists.", "danger")
            return redirect(url_for("register"))

        hashed = bcrypt.generate_password_hash(password).decode("utf-8")
        user = User(username=username, email=email, password=hashed)
        db.session.add(user)
        db.session.commit()

        flash("Registration successful. Please login.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip()
        pw = request.form["password"]
        user = User.query.filter_by(email=email).first()

        if user and bcrypt.check_password_hash(user.password, pw):
            login_user(user)
            flash("Logged in successfully.", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid credentials.", "danger")

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("home"))


@app.route("/dashboard")
@login_required
def dashboard():
    projects = Project.query.filter_by(user_id=current_user.id).all()
    return render_template("dashboard.html", projects=projects)


@app.route("/profile")
@login_required
def profile():
    projects = Project.query.filter_by(user_id=current_user.id).all()
    return render_template("profile.html", projects=projects)


@app.route("/edit_profile", methods=["POST"])
@login_required
def edit_profile():
    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip()
    course = request.form.get("course")
    bio = request.form.get("bio")

    if not username or not email:
        flash("Username and email are required.", "danger")
        return redirect(url_for("profile"))

    existing = User.query.filter(
        (User.username == username) | (User.email == email)
    ).filter(User.id != current_user.id).first()

    if existing:
        flash("Username or email already taken.", "danger")
        return redirect(url_for("profile"))

    current_user.username = username
    current_user.email = email
    current_user.course = course
    current_user.bio = bio

    # profile picture
    file = request.files.get("image_file")
    if file and file.filename != "" and allowed_file(file.filename):
        filename = save_profile_picture(file)
        current_user.image_file = filename

    db.session.commit()
    flash("Profile updated!", "success")
    return redirect(url_for("profile"))


@app.route("/projects", methods=["GET", "POST"])
@login_required
def projects():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        desc = request.form.get("description", "").strip()

        file = request.files.get("image")
        filename = None

        if file and file.filename and allowed_file(file.filename):
            name, ext = os.path.splitext(secure_filename(file.filename))
            timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
            filename = f"{name}_{timestamp}{ext}"
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))

        project = Project(
            title=title,
            description=desc,
            image_file=filename,
            user_id=current_user.id,
        )

        db.session.add(project)
        db.session.commit()
        flash("Project added.", "success")
        return redirect(url_for("projects"))

    project_list = Project.query.filter_by(user_id=current_user.id).all()
    return render_template("projects.html", projects=project_list)


@app.route("/projects/edit/<int:id>", methods=["GET", "POST"])
@login_required
def edit_project(id):
    project = Project.query.get_or_404(id)

    if project.user_id != current_user.id and not current_user.is_admin:
        flash("Access denied.", "danger")
        return redirect(url_for("projects"))

    if request.method == "POST":
        project.title = request.form.get("title", project.title)
        project.description = request.form.get("description", project.description)
        db.session.commit()
        flash("Project updated.", "success")
        return redirect(url_for("projects"))

    return render_template("edit_project.html", project=project)


@app.route("/projects/delete/<int:id>", methods=["POST"])
@login_required
def delete_project(id):
    project = Project.query.get_or_404(id)

    if project.user_id != current_user.id and not current_user.is_admin:
        flash("Access denied.", "danger")
        return redirect(url_for("projects"))

    if project.image_file:
        fp = os.path.join(app.config["UPLOAD_FOLDER"], project.image_file)
        if os.path.exists(fp):
            os.remove(fp)

    db.session.delete(project)
    db.session.commit()
    flash("Project deleted.", "info")
    return redirect(url_for("projects"))


@app.route("/admin")
@login_required
def admin_dashboard():
    if not current_user.is_admin:
        flash("Access denied.", "danger")
        return redirect(url_for("dashboard"))

    users = User.query.all()
    projects = Project.query.all()
    return render_template("admin_dashboard.html", users=users, projects=projects)


@app.route("/portfolio/<username>")
def public_portfolio(username):
    user = User.query.filter_by(username=username).first()
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("home"))

    projects = Project.query.filter_by(user_id=user.id).all()
    return render_template("public_portfolio.html", user=user, projects=projects)


@app.route("/download_portfolio/<username>")
def download_portfolio(username):
    user = User.query.filter_by(username=username).first()
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("home"))

    projects = Project.query.filter_by(user_id=user.id).all()

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter)
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph(f"{user.username}'s Portfolio", styles["Title"]))
    elements.append(Spacer(1, 12))

    for p in projects:
        elements.append(Paragraph(f"<b>{p.title}</b>", styles["Heading3"]))
        elements.append(Paragraph(p.description or "", styles["Normal"]))
        elements.append(Spacer(1, 12))

    doc.build(elements)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"{user.username}_portfolio.pdf",
    )


if __name__ == "__main__":
    app.run(debug=True)
