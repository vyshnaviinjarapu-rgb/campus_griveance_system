"""
Campus Grievance & Facility Management System (AITAM, Tekkali)
--------------------------------------------------------------
A simple, beginner-friendly B.Tech project built with Python, Flask, and SQLite.

Features:
  1. Student vs Admin Login -> Simple session auth with hashed passwords (demo accounts included).
  2. Proper Records         -> Saves every complaint in a local SQLite database (complaints.db).
  3. Clear Responsibility   -> Maps each complaint to a department and officer in-charge.
  4. Follow-up & Tracking   -> Admin updates status (Open -> In Progress -> Resolved) and remarks.
  5. Photo Evidence Check   -> Screens uploaded photos with fair EXIF, ELA, noise & duplicate checks.
  6. Dashboard Overview     -> Shows KPI cards, flagged photos count, and simple bar charts.
"""

import base64
import io
import os
import re
import sqlite3
import uuid
from datetime import date
from functools import wraps
from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for
from PIL import Image, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash

from image_checker import analyze_image, compute_sha256, is_allowed_file

app = Flask(__name__)
# Note: Change this to a random environment variable if deploying online.
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "aitam-campus-simple-key")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB max upload
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

BASE_DIR = os.path.dirname(__file__)
DB_FILE = os.path.join(BASE_DIR, "complaints.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ---------------------------------------------------------
# Fixed Dropdown Options (Easy to edit for any college)
# ---------------------------------------------------------
DEPARTMENTS = ["CSE", "ECE", "EEE", "MECH", "CIVIL", "IT", "CSM", "CSD"]

DEPT_OFFICERS = {
    "CSE": "Dr. S. Ramesh (HOD / Lab In-Charge, CSE)",
    "ECE": "Dr. N. Prasanna (Maintenance Officer, ECE)",
    "EEE": "Mr. K. Venkatesh (Electrical Supervisor, EEE)",
    "MECH": "Mr. P. Mohan Rao (Transport & Workshop In-Charge)",
    "CIVIL": "Mr. G. Appa Rao (Estate & Sanitation Engineer)",
    "IT": "Mr. R. Srinivas (Network & IT Admin)",
    "CSM": "Prof. R. Anitha (AI/ML Lab Coordinator)",
    "CSD": "Dr. T. Satyanarayana (Data Science Lab Coordinator)",
}

CATEGORIES = [
    "Classrooms",
    "Laboratories",
    "Sanitation",
    "Drinking Water",
    "Transportation",
    "IT & Wi-Fi",
    "Electrical & Fans/AC",
    "Hostel & Canteen",
    "Library",
]

CATEGORY_DEFAULT_DEPT = {
    "Classrooms": "CSE",
    "Laboratories": "CSE",
    "Sanitation": "CIVIL",
    "Drinking Water": "CIVIL",
    "Transportation": "MECH",
    "IT & Wi-Fi": "IT",
    "Electrical & Fans/AC": "EEE",
    "Hostel & Canteen": "CIVIL",
    "Library": "IT",
}

BUILDINGS = [
    "A-Block (CSE & IT)",
    "B-Block (ECE & EEE)",
    "C-Block (Mechanical)",
    "D-Block (Civil)",
    "E-Block (AI & DS)",
    "Central Library",
    "AITAM Auditorium",
    "Boys Hostel",
    "Girls Hostel",
    "Main Canteen",
    "Transport Bay",
]

PRIORITIES = ["High", "Medium", "Low"]
STATUSES = ["Open", "In Progress", "Resolved"]
ROLES = ["Student", "Faculty", "Staff"]
FEEDBACK_TOPICS = [
    "Facility Resolution",
    "Response Speed",
    "Photo Checker",
    "Campus Assistant",
    "General Portal",
]


# ---------------------------------------------------------
# Database & Auth Helper Functions
# ---------------------------------------------------------
def get_connection():
    """Open a connection to the SQLite database."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def init_database():
    """Create tables, run non-destructive migrations, and seed demo users & samples if empty."""
    conn = get_connection()

    # 1. Users table for Student vs Admin login
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT 'CSE',
            password_hash TEXT NOT NULL
        )
        """
    )

    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        demo_users = [
            ("student", "Vyshnavi", "student", "CSE", generate_password_hash("student123")),
            ("admin", "Campus Admin", "admin", "ALL", generate_password_hash("admin123")),
        ]
        conn.executemany(
            "INSERT INTO users (username, full_name, role, department, password_hash) VALUES (?, ?, ?, ?, ?)",
            demo_users,
        )

    # 2. Complaints table
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS complaints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            category TEXT NOT NULL,
            department TEXT NOT NULL,
            building TEXT NOT NULL,
            room TEXT NOT NULL,
            reporter_name TEXT NOT NULL,
            reporter_role TEXT NOT NULL,
            priority TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Open',
            assigned_to TEXT NOT NULL DEFAULT '',
            remarks TEXT NOT NULL DEFAULT '',
            created_date TEXT NOT NULL,
            updated_date TEXT NOT NULL,
            image_filename TEXT NOT NULL DEFAULT '',
            ela_filename TEXT NOT NULL DEFAULT '',
            image_hash TEXT NOT NULL DEFAULT '',
            image_verdict TEXT NOT NULL DEFAULT '',
            image_score INTEGER NOT NULL DEFAULT 0,
            image_report TEXT NOT NULL DEFAULT '',
            created_by TEXT NOT NULL DEFAULT ''
        )
        """
    )

    # Non-destructive migration for existing complaints.db files
    existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(complaints)").fetchall()}
    extra_columns = [
        ("image_filename", "TEXT NOT NULL DEFAULT ''"),
        ("ela_filename", "TEXT NOT NULL DEFAULT ''"),
        ("image_hash", "TEXT NOT NULL DEFAULT ''"),
        ("image_verdict", "TEXT NOT NULL DEFAULT ''"),
        ("image_score", "INTEGER NOT NULL DEFAULT 0"),
        ("image_report", "TEXT NOT NULL DEFAULT ''"),
        ("created_by", "TEXT NOT NULL DEFAULT ''"),
    ]
    for col_name, col_def in extra_columns:
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE complaints ADD COLUMN {col_name} {col_def}")

    # Seed sample records only if table is empty
    if conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0] == 0:
        sample_data = [
            ("Projector not working in A-302", "HDMI port is loose and the screen flickers during lectures.",
             "Classrooms", "CSE", "A-Block (CSE & IT)", "A-302", "Vyshnavi", "Student", "High", "Open",
             DEPT_OFFICERS["CSE"], "Awaiting technician inspection.", "2026-12-18", "2026-12-18", "student"),
            ("Water cooler dispensing warm water", "RO purifier near Civil corridor needs servicing urgently.",
             "Drinking Water", "CIVIL", "D-Block (Civil)", "2nd Floor Corridor", "K. Bhavani", "Student", "High", "Open",
             DEPT_OFFICERS["CIVIL"], "Logged for morning plumber round.", "2026-12-19", "2026-12-19", ""),
            ("Oscilloscope probe broken in DSP Lab", "Two probes on bench 4 show noise during practical sessions.",
             "Laboratories", "ECE", "B-Block (ECE & EEE)", "VLSI Lab 204", "Dr. N. Prasanna", "Faculty", "High", "In Progress",
             DEPT_OFFICERS["ECE"], "Replacement probes ordered from store.", "2026-12-17", "2026-12-19", ""),
            ("AC dripping water in AI/ML Lab", "Water leaks onto desk 10 extension board during afternoon lab.",
             "Electrical & Fans/AC", "CSM", "E-Block (AI & DS)", "AI Lab 401", "Prof. R. Anitha", "Faculty", "High", "In Progress",
             DEPT_OFFICERS["CSM"], "Drain pipe cleaning scheduled today.", "2026-12-20", "2026-12-20", ""),
            ("Bus Route 4 (Srikakulam) arriving late", "Morning shuttle reached campus 30 minutes past 9:00 AM.",
             "Transportation", "MECH", "Transport Bay", "Route 4", "V. Harish", "Student", "Medium", "Open",
             DEPT_OFFICERS["MECH"], "Driver notified to review departure timing.", "2026-12-16", "2026-12-16", ""),
            ("Washroom drainage blocked near library", "Ground floor east wing stalls are draining very slowly.",
             "Sanitation", "CIVIL", "Central Library", "Ground Floor", "M. Sushmitha", "Student", "High", "In Progress",
             DEPT_OFFICERS["CIVIL"], "Housekeeping team clearing blockage.", "2026-12-19", "2026-12-20", ""),
            ("Wi-Fi weak in Seminar Hall 1", "Signal drops during guest lectures and online coding rounds.",
             "IT & Wi-Fi", "IT", "AITAM Auditorium", "Seminar Hall 1", "G. Tejaswini", "Student", "Medium", "Open",
             DEPT_OFFICERS["IT"], "Pending signal strength check.", "2026-12-15", "2026-12-15", ""),
            ("Python packages outdated in Lab 2", "12 PCs need updated scikit-learn and PowerBI.",
             "Laboratories", "CSD", "E-Block (AI & DS)", "CSD Lab 202", "Dr. T. Satyanarayana", "Faculty", "Medium", "In Progress",
             DEPT_OFFICERS["CSD"], "6 PCs updated; remaining 6 today.", "2026-12-14", "2026-12-18", ""),
            ("Street lights off near Girls Hostel gate", "Four lamp posts are not working after 6:30 PM.",
             "Electrical & Fans/AC", "EEE", "Girls Hostel", "Main Pathway", "R. Kavya", "Student", "High", "Open",
             DEPT_OFFICERS["EEE"], "Marked high priority for safety.", "2026-12-18", "2026-12-18", ""),
            ("Broken study chairs in reading hall", "Five revolving chairs have loose armrests.",
             "Library", "IT", "Central Library", "2nd Floor", "L. Divya", "Student", "Low", "Open",
             DEPT_OFFICERS["IT"], "Carpentry repair requested.", "2026-12-12", "2026-12-12", ""),
            ("Canteen dustbins overflowing at lunch", "Outdoor bins need clearing twice a day.",
             "Sanitation", "CIVIL", "Main Canteen", "Outdoor Area", "D. Prashanth", "Student", "Medium", "Resolved",
             DEPT_OFFICERS["CIVIL"], "Added extra 2:00 PM cleaning round.", "2026-12-08", "2026-12-10", ""),
            ("Fan regulator sparking in B-104", "Ceiling fan regulator made sparks when turned to speed 4.",
             "Electrical & Fans/AC", "EEE", "B-Block (ECE & EEE)", "B-104", "T. Swathi", "Student", "High", "Resolved",
             DEPT_OFFICERS["EEE"], "Replaced wall regulator and tested wiring.", "2026-12-05", "2026-12-06", ""),
            ("Damaged desks in classroom A-205", "Six benches had wobbly legs and loose bolts.",
             "Classrooms", "CSE", "A-Block (CSE & IT)", "A-205", "S. Likitha", "Student", "Medium", "Resolved",
             DEPT_OFFICERS["CSE"], "Six benches repaired and tightened.", "2026-12-04", "2026-12-05", ""),
            ("Drinking water pipe leak", "Water pooling near Boys Hostel ground floor dispenser.",
             "Drinking Water", "CIVIL", "Boys Hostel", "Ground Floor", "S. Sandeep", "Student", "High", "Resolved",
             DEPT_OFFICERS["CIVIL"], "Replaced leaking pipe joint and checked pressure.", "2026-12-03", "2026-12-04", ""),
            ("Evening Bus Route 2 timing mismatch", "Students miss the bus when practicals end at 5:30 PM.",
             "Transportation", "MECH", "Transport Bay", "Route 2 (Tekkali)", "K. Varun", "Student", "Medium", "Resolved",
             DEPT_OFFICERS["MECH"], "Departure shifted to 5:35 PM.", "2026-12-02", "2026-12-03", ""),
            ("Smart board touch drift in LH-B101", "Touch screen calibration was off during presentations.",
             "IT & Wi-Fi", "ECE", "B-Block (ECE & EEE)", "LH-B101", "Prof. K. Lavanya", "Faculty", "Medium", "Resolved",
             DEPT_OFFICERS["ECE"], "Recalibrated after firmware update.", "2026-11-29", "2026-11-30", ""),
            ("GPU workstation overheating in AI Lab", "Systems shut down during long deep learning runs.",
             "Laboratories", "CSM", "E-Block (AI & DS)", "AI Lab 404", "K. Rohith", "Student", "High", "Resolved",
             DEPT_OFFICERS["CSM"], "Cleaned dust filters and cooling fans.", "2026-11-26", "2026-11-28", ""),
            ("Ethernet ports dead in CSD Lab 3", "Three wall LAN jacks had no internet connection.",
             "IT & Wi-Fi", "CSD", "E-Block (AI & DS)", "CSD Lab 305", "A. Meghana", "Student", "Medium", "Resolved",
             DEPT_OFFICERS["CSD"], "Re-crimped three LAN wall jacks.", "2026-11-22", "2026-11-24", ""),
        ]
        conn.executemany(
            """
            INSERT INTO complaints (
                title, description, category, department, building, room,
                reporter_name, reporter_role, priority, status,
                assigned_to, remarks, created_date, updated_date, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sample_data,
        )

    # 3. Feedback table for student & faculty ratings/suggestions
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_name TEXT NOT NULL,
            user_role TEXT NOT NULL,
            username TEXT NOT NULL DEFAULT '',
            topic TEXT NOT NULL,
            rating INTEGER NOT NULL,
            message TEXT NOT NULL,
            created_date TEXT NOT NULL
        )
        """
    )

    if conn.execute("SELECT COUNT(*) FROM feedback").fetchone()[0] == 0:
        sample_feedback = [
            ("Vyshnavi", "student", "student", "Facility Resolution", 5,
             "Fan regulator sparking issue in B-104 was resolved the very next day. Clear updates!", "2026-12-19"),
            ("K. Varun", "student", "", "Response Speed", 4,
             "Bus Route 2 timing update after labs was very helpful for evening students.", "2026-12-17"),
            ("Dr. N. Prasanna", "admin", "admin", "General Portal", 5,
             "Assigning officers by department makes it easy to track lab equipment requests.", "2026-12-15"),
            ("L. Divya", "student", "", "Photo Checker", 4,
             "Uploading proof photos and seeing the authenticity check builds trust in complaints.", "2026-12-14"),
        ]
        conn.executemany(
            """
            INSERT INTO feedback (user_name, user_role, username, topic, rating, message, created_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            sample_feedback,
        )

    conn.commit()
    conn.close()


def login_required(view_func):
    """Redirect users to /login if they are not signed in."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "info")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)
    return wrapped


def admin_required(view_func):
    """Allow only Admin accounts to perform status updates or deletes."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in as Admin to perform this action.", "info")
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            flash("Only Admin accounts can update or delete complaints.", "error")
            return redirect(request.referrer or url_for("complaints"))
        return view_func(*args, **kwargs)
    return wrapped


def remove_upload_file(filename):
    """Safely delete an uploaded image file from static/uploads if it exists."""
    if not filename:
        return
    safe_name = os.path.basename(filename)
    path = os.path.join(UPLOAD_FOLDER, safe_name)
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass


def process_uploaded_photo(file_storage, conn, exclude_id=None):
    """Validate, analyze, and save an uploaded evidence image."""
    if not file_storage or not file_storage.filename:
        return None, None

    if not is_allowed_file(file_storage.filename):
        return None, "Only JPG, JPEG, PNG, and WEBP image files are allowed."

    file_bytes = file_storage.read()
    if not file_bytes:
        return None, "The uploaded image file is empty."

    sha256 = compute_sha256(file_bytes)
    if exclude_id is not None:
        dup_row = conn.execute(
            "SELECT id FROM complaints WHERE image_hash = ? AND id != ? LIMIT 1",
            (sha256, exclude_id),
        ).fetchone()
    else:
        dup_row = conn.execute(
            "SELECT id FROM complaints WHERE image_hash = ? LIMIT 1",
            (sha256,),
        ).fetchone()
    dup_id = dup_row["id"] if dup_row else None

    try:
        analysis = analyze_image(file_bytes, duplicate_complaint_id=dup_id)
    except (UnidentifiedImageError, OSError, ValueError):
        return None, "Could not read that file as a valid image. Please upload a real JPG, PNG, or WEBP photo."

    ext = os.path.splitext(file_storage.filename)[1].lower()
    token = uuid.uuid4().hex
    image_filename = f"{token}{ext}"
    ela_filename = f"ela_{token}.png"

    with open(os.path.join(UPLOAD_FOLDER, image_filename), "wb") as f:
        f.write(file_bytes)
    analysis["ela_image"].save(os.path.join(UPLOAD_FOLDER, ela_filename), format="PNG")

    return {
        "image_filename": image_filename,
        "ela_filename": ela_filename,
        "image_hash": analysis["sha256"],
        "image_verdict": analysis["verdict"],
        "image_score": analysis["score"],
        "image_report": "\n".join(analysis["reasons"]),
    }, None


def pil_to_data_uri(pil_img, fmt="PNG"):
    """Convert a PIL Image to an inline base64 data URI without saving temp files."""
    buf = io.BytesIO()
    pil_img.save(buf, format=fmt)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    mime = "image/png" if fmt.upper() == "PNG" else "image/jpeg"
    return f"data:{mime};base64,{encoded}"


def count_by_column(conn, column_name):
    """Count complaints grouped by a safe column name."""
    allowed_columns = {"department", "category", "priority", "status"}
    if column_name not in allowed_columns:
        return []
    rows = conn.execute(
        f"SELECT {column_name} AS label, COUNT(*) AS total "
        f"FROM complaints GROUP BY {column_name} ORDER BY total DESC"
    ).fetchall()
    return [{"label": r["label"], "total": r["total"]} for r in rows]


@app.errorhandler(413)
def file_too_large(_error):
    flash("Image file is too large. Please upload a photo smaller than 5 MB.", "error")
    return redirect(request.referrer or url_for("add_complaint"))


# ---------------------------------------------------------
# AUTH ROUTES: Login, Register (Student), Logout
# ---------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    selected_role = request.args.get("role", "student")
    if selected_role not in ("student", "admin"):
        selected_role = "student"

    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        selected_role = request.form.get("role", "student")

        conn = get_connection()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password. Please try again.", "error")
            return render_template("login.html", selected_role=selected_role)

        if selected_role in ("student", "admin") and user["role"] != selected_role:
            expected_label = "Admin" if user["role"] == "admin" else "Student"
            flash(f"That account is registered as {expected_label}. Please select the {expected_label} tab.", "error")
            return render_template("login.html", selected_role=user["role"])

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["full_name"] = user["full_name"]
        session["role"] = user["role"]
        session["department"] = user["department"]

        flash(f"Welcome, {user['full_name']} ({user['role'].title()})!", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", selected_role=selected_role)


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip().lower()
        department = request.form.get("department", "CSE")
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if not full_name or not username or not password:
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("register"))
        if len(username) < 3 or " " in username:
            flash("Username must be at least 3 characters with no spaces.", "error")
            return redirect(url_for("register"))
        if department not in DEPARTMENTS:
            department = "CSE"
        if len(password) < 4:
            flash("Password must be at least 4 characters long.", "error")
            return redirect(url_for("register"))
        if password != confirm:
            flash("Passwords do not match.", "error")
            return redirect(url_for("register"))

        conn = get_connection()
        exists = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if exists:
            conn.close()
            flash("That username is already taken. Please choose another.", "error")
            return redirect(url_for("register"))

        # New registrations are always Student accounts (never Admin)
        conn.execute(
            "INSERT INTO users (username, full_name, role, department, password_hash) VALUES (?, ?, 'student', ?, ?)",
            (username, full_name, department, generate_password_hash(password)),
        )
        conn.commit()
        conn.close()

        flash("Student account created! You can now log in.", "success")
        return redirect(url_for("login", role="student"))

    return render_template("register.html", departments=DEPARTMENTS)


@app.route("/logout", methods=["POST", "GET"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/track", methods=["GET", "POST"])
def track_complaint():
    """Simple public lookup to check a complaint's progress by its ID."""
    complaint = None
    searched_id = ""
    if request.method == "POST":
        searched_id = request.form.get("complaint_id", "").strip().lstrip("#")
    else:
        searched_id = request.args.get("id", "").strip().lstrip("#")

    if searched_id:
        if searched_id.isdigit():
            conn = get_connection()
            complaint = conn.execute(
                """
                SELECT id, title, category, department, building, room,
                       priority, status, assigned_to, remarks,
                       created_date, updated_date, image_verdict, image_score
                FROM complaints WHERE id = ?
                """,
                (int(searched_id),),
            ).fetchone()
            conn.close()
            if complaint is None:
                flash(f"No complaint found with ID #{searched_id}.", "error")
        else:
            flash("Please enter a valid numeric complaint ID (for example: 1 or 5).", "error")

    return render_template("track.html", complaint=complaint, searched_id=searched_id)


# ---------------------------------------------------------
# ROUTE 1: Dashboard Home (Summary Cards + Bar Charts)
# ---------------------------------------------------------
@app.route("/")
@login_required
def dashboard():
    conn = get_connection()

    total = conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0]
    open_count = conn.execute("SELECT COUNT(*) FROM complaints WHERE status = 'Open'").fetchone()[0]
    progress_count = conn.execute("SELECT COUNT(*) FROM complaints WHERE status = 'In Progress'").fetchone()[0]
    resolved_count = conn.execute("SELECT COUNT(*) FROM complaints WHERE status = 'Resolved'").fetchone()[0]
    high_open = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE priority = 'High' AND status != 'Resolved'"
    ).fetchone()[0]
    photos_count = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE image_filename != ''"
    ).fetchone()[0]
    flagged_photos = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE image_verdict IN ('Suspicious (Review Needed)', 'Likely Fake / Edited')"
    ).fetchone()[0]
    my_count = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE created_by = ? OR reporter_name = ?",
        (session["username"], session["full_name"]),
    ).fetchone()[0]

    by_department = count_by_column(conn, "department")
    by_category = count_by_column(conn, "category")
    by_priority = count_by_column(conn, "priority")

    recent = conn.execute(
        "SELECT * FROM complaints ORDER BY created_date DESC, id DESC LIMIT 6"
    ).fetchall()

    conn.close()

    max_dept = max((x["total"] for x in by_department), default=1)
    max_cat = max((x["total"] for x in by_category), default=1)
    max_prio = max((x["total"] for x in by_priority), default=1)
    resolution_rate = round((resolved_count / total) * 100) if total > 0 else 0

    return render_template(
        "dashboard.html",
        total=total,
        open_count=open_count,
        progress_count=progress_count,
        resolved_count=resolved_count,
        high_open=high_open,
        photos_count=photos_count,
        flagged_photos=flagged_photos,
        my_count=my_count,
        resolution_rate=resolution_rate,
        by_department=by_department,
        by_category=by_category,
        by_priority=by_priority,
        max_dept=max_dept,
        max_cat=max_cat,
        max_prio=max_prio,
        recent=recent,
    )


# ---------------------------------------------------------
# ROUTE 2: All Complaints (View, Search, Filter)
# ---------------------------------------------------------
@app.route("/complaints")
@login_required
def complaints():
    search = request.args.get("search", "").strip()
    department = request.args.get("department", "All")
    category = request.args.get("category", "All")
    status = request.args.get("status", "All")
    scope = request.args.get("scope", "all")

    query = "SELECT * FROM complaints WHERE 1=1"
    params = []

    if scope == "mine" and session.get("role") == "student":
        query += " AND (created_by = ? OR reporter_name = ?)"
        params.extend([session["username"], session["full_name"]])
    if search:
        query += (
            " AND (title LIKE ? OR description LIKE ? OR building LIKE ?"
            " OR room LIKE ? OR reporter_name LIKE ? OR assigned_to LIKE ?)"
        )
        like = f"%{search}%"
        params.extend([like, like, like, like, like, like])
    if department != "All":
        query += " AND department = ?"
        params.append(department)
    if category != "All":
        query += " AND category = ?"
        params.append(category)
    if status != "All":
        query += " AND status = ?"
        params.append(status)

    query += " ORDER BY created_date DESC, id DESC"

    conn = get_connection()
    rows = conn.execute(query, params).fetchall()
    conn.close()

    return render_template(
        "complaints.html",
        complaints=rows,
        departments=DEPARTMENTS,
        categories=CATEGORIES,
        statuses=STATUSES,
        selected_search=search,
        selected_dept=department,
        selected_cat=category,
        selected_status=status,
        selected_scope=scope,
    )


# ---------------------------------------------------------
# ROUTE 3: Add a New Complaint (Student & Admin)
# ---------------------------------------------------------
@app.route("/add", methods=["GET", "POST"])
@login_required
def add_complaint():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "")
        department = request.form.get("department", "")
        building = request.form.get("building", "")
        room = request.form.get("room", "").strip()
        reporter_name = request.form.get("reporter_name", "").strip() or session["full_name"]
        reporter_role = request.form.get("reporter_role", "Student")
        priority = request.form.get("priority", "Medium")

        if (
            not title
            or not description
            or not room
            or not reporter_name
            or category not in CATEGORIES
            or department not in DEPARTMENTS
            or building not in BUILDINGS
            or reporter_role not in ROLES
            or priority not in PRIORITIES
        ):
            flash("Please fill in all required fields with valid selections.", "error")
            return redirect(url_for("add_complaint"))

        conn = get_connection()
        photo_file = request.files.get("photo")
        photo_data, photo_err = process_uploaded_photo(photo_file, conn)
        if photo_err:
            conn.close()
            flash(photo_err, "error")
            return redirect(url_for("add_complaint"))

        if photo_data is None:
            photo_data = {
                "image_filename": "",
                "ela_filename": "",
                "image_hash": "",
                "image_verdict": "",
                "image_score": 0,
                "image_report": "",
            }

        assigned_to = DEPT_OFFICERS.get(department, "Department In-Charge")
        today = date.today().isoformat()

        cursor = conn.execute(
            """
            INSERT INTO complaints (
                title, description, category, department, building, room,
                reporter_name, reporter_role, priority, status,
                assigned_to, remarks, created_date, updated_date,
                image_filename, ela_filename, image_hash,
                image_verdict, image_score, image_report, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Open', ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title, description, category, department, building, room,
                reporter_name, reporter_role, priority, assigned_to, today, today,
                photo_data["image_filename"], photo_data["ela_filename"], photo_data["image_hash"],
                photo_data["image_verdict"], photo_data["image_score"], photo_data["image_report"],
                session["username"],
            ),
        )
        new_id = cursor.lastrowid
        conn.commit()
        conn.close()

        msg = f"Complaint #{new_id} submitted and assigned to {assigned_to}."
        if photo_data["image_verdict"]:
            msg += f" Photo check: {photo_data['image_verdict']} ({photo_data['image_score']}/100)."
        flash(msg, "success")
        return redirect(url_for("view_complaint", complaint_id=new_id))

    return render_template(
        "add.html",
        departments=DEPARTMENTS,
        categories=CATEGORIES,
        buildings=BUILDINGS,
        priorities=PRIORITIES,
        roles=ROLES,
        dept_officers=DEPT_OFFICERS,
        category_default_dept=CATEGORY_DEFAULT_DEPT,
    )


# ---------------------------------------------------------
# ROUTE 4: View Complaint (Admin can Update, Student Read-Only)
# ---------------------------------------------------------
@app.route("/complaint/<int:complaint_id>", methods=["GET", "POST"])
@login_required
def view_complaint(complaint_id):
    conn = get_connection()
    complaint = conn.execute("SELECT * FROM complaints WHERE id = ?", (complaint_id,)).fetchone()

    if complaint is None:
        conn.close()
        flash(f"Complaint #{complaint_id} was not found.", "error")
        return redirect(url_for("complaints"))

    if request.method == "POST":
        if session.get("role") != "admin":
            conn.close()
            flash("Only Admin accounts can update complaints.", "error")
            return redirect(url_for("view_complaint", complaint_id=complaint_id))

        new_status = request.form.get("status", complaint["status"])
        new_priority = request.form.get("priority", complaint["priority"])
        new_department = request.form.get("department", complaint["department"])
        new_assigned = request.form.get("assigned_to", "").strip()
        new_remarks = request.form.get("remarks", "").strip()

        if new_status not in STATUSES:
            new_status = complaint["status"]
        if new_priority not in PRIORITIES:
            new_priority = complaint["priority"]
        if new_department not in DEPARTMENTS:
            new_department = complaint["department"]
        if not new_assigned:
            new_assigned = DEPT_OFFICERS.get(new_department, "Department In-Charge")

        image_filename = complaint["image_filename"]
        ela_filename = complaint["ela_filename"]
        image_hash = complaint["image_hash"]
        image_verdict = complaint["image_verdict"]
        image_score = complaint["image_score"]
        image_report = complaint["image_report"]

        photo_file = request.files.get("photo")
        if photo_file and photo_file.filename:
            photo_data, photo_err = process_uploaded_photo(photo_file, conn, exclude_id=complaint_id)
            if photo_err:
                conn.close()
                flash(photo_err, "error")
                return redirect(url_for("view_complaint", complaint_id=complaint_id))
            remove_upload_file(image_filename)
            remove_upload_file(ela_filename)
            image_filename = photo_data["image_filename"]
            ela_filename = photo_data["ela_filename"]
            image_hash = photo_data["image_hash"]
            image_verdict = photo_data["image_verdict"]
            image_score = photo_data["image_score"]
            image_report = photo_data["image_report"]

        today = date.today().isoformat()
        conn.execute(
            """
            UPDATE complaints
            SET status = ?, priority = ?, department = ?, assigned_to = ?, remarks = ?, updated_date = ?,
                image_filename = ?, ela_filename = ?, image_hash = ?,
                image_verdict = ?, image_score = ?, image_report = ?
            WHERE id = ?
            """,
            (
                new_status, new_priority, new_department, new_assigned, new_remarks, today,
                image_filename, ela_filename, image_hash,
                image_verdict, image_score, image_report, complaint_id,
            ),
        )
        conn.commit()
        conn.close()

        flash(f"Complaint #{complaint_id} updated successfully.", "success")
        return redirect(url_for("view_complaint", complaint_id=complaint_id))

    conn.close()
    report_lines = [line for line in (complaint["image_report"] or "").split("\n") if line.strip()]
    return render_template(
        "view.html",
        complaint=complaint,
        report_lines=report_lines,
        departments=DEPARTMENTS,
        priorities=PRIORITIES,
        statuses=STATUSES,
        dept_officers=DEPT_OFFICERS,
    )


# ---------------------------------------------------------
# ROUTE 5: Standalone Photo Authenticity Checker
# ---------------------------------------------------------
@app.route("/check-image", methods=["GET", "POST"])
@login_required
def check_image():
    result = None
    if request.method == "POST":
        photo_file = request.files.get("photo")
        if not photo_file or not photo_file.filename:
            flash("Please choose an image file to check.", "error")
            return redirect(url_for("check_image"))

        if not is_allowed_file(photo_file.filename):
            flash("Only JPG, JPEG, PNG, and WEBP image files are allowed.", "error")
            return redirect(url_for("check_image"))

        file_bytes = photo_file.read()
        if not file_bytes:
            flash("The uploaded file is empty.", "error")
            return redirect(url_for("check_image"))

        conn = get_connection()
        sha256 = compute_sha256(file_bytes)
        dup_row = conn.execute(
            "SELECT id FROM complaints WHERE image_hash = ? LIMIT 1",
            (sha256,),
        ).fetchone()
        conn.close()
        dup_id = dup_row["id"] if dup_row else None

        try:
            analysis = analyze_image(file_bytes, duplicate_complaint_id=dup_id)
            preview_img = Image.open(io.BytesIO(file_bytes)).convert("RGB")
            preview_img.thumbnail((900, 900))
            result = {
                "filename": os.path.basename(photo_file.filename),
                "verdict": analysis["verdict"],
                "summary": analysis["summary"],
                "score": analysis["score"],
                "reasons": analysis["reasons"],
                "checks": analysis["checks"],
                "width": analysis["width"],
                "height": analysis["height"],
                "format": analysis["format"],
                "original_uri": pil_to_data_uri(preview_img, fmt="JPEG"),
                "ela_uri": pil_to_data_uri(analysis["ela_image"], fmt="PNG"),
                "duplicate_id": dup_id,
            }
        except (UnidentifiedImageError, OSError, ValueError):
            flash("Could not read that file as a valid image. Please upload a JPG, PNG, or WEBP photo.", "error")
            return redirect(url_for("check_image"))

    return render_template("check_image.html", result=result)


# ---------------------------------------------------------
# ROUTE 6: Quick Status Update (Admin Only)
# ---------------------------------------------------------
@app.route("/update/<int:complaint_id>", methods=["POST"])
@admin_required
def update_status(complaint_id):
    new_status = request.form.get("status", "Open")
    if new_status in STATUSES:
        today = date.today().isoformat()
        conn = get_connection()
        conn.execute(
            "UPDATE complaints SET status = ?, updated_date = ? WHERE id = ?",
            (new_status, today, complaint_id),
        )
        conn.commit()
        conn.close()
        flash(f"Complaint #{complaint_id} marked as '{new_status}'.", "success")
    return redirect(request.referrer or url_for("complaints"))


# ---------------------------------------------------------
# ROUTE 7: Delete a Complaint Record (Admin Only)
# ---------------------------------------------------------
@app.route("/delete/<int:complaint_id>", methods=["POST"])
@admin_required
def delete_complaint(complaint_id):
    conn = get_connection()
    row = conn.execute(
        "SELECT image_filename, ela_filename FROM complaints WHERE id = ?",
        (complaint_id,),
    ).fetchone()
    if row:
        remove_upload_file(row["image_filename"])
        remove_upload_file(row["ela_filename"])
    conn.execute("DELETE FROM complaints WHERE id = ?", (complaint_id,))
    conn.commit()
    conn.close()
    flash(f"Complaint #{complaint_id} deleted.", "info")
    return redirect(url_for("complaints"))


# ---------------------------------------------------------
# ROUTE 8: Offline Campus Assistant Chatbot API
# ---------------------------------------------------------
@app.route("/api/chat", methods=["POST"])
def chatbot_reply():
    """Simple, offline rule-based chatbot backed by live SQLite lookups."""
    data = request.get_json(silent=True) or {}
    raw_msg = str(data.get("message", "")).strip()
    msg = raw_msg.lower()
    logged_in = "user_id" in session

    if not msg:
        return jsonify({
            "reply": "Please type a question — for example: 'summary', 'who handles water', or 'status of #1'.",
            "links": [],
        })

    # 1. Check specific complaint ID (e.g., "#1", "status 5", "track 3", "complaint 2")
    id_match = re.search(r"(?:#|id\s*|complaint\s*|track\s*|status\s*(?:of\s*)?#?|check\s*#?)(\d+)\b", msg)
    if id_match:
        if not logged_in:
            return jsonify({
                "reply": "Please sign in first to view live details for individual complaints.",
                "links": [{"label": "Go to Login", "url": url_for("login")}],
            })
        cid = int(id_match.group(1))
        conn = get_connection()
        row = conn.execute("SELECT * FROM complaints WHERE id = ?", (cid,)).fetchone()
        conn.close()
        if not row:
            return jsonify({
                "reply": f"I couldn't find Complaint #{cid}. Try browsing the full list to see valid IDs.",
                "links": [{"label": "All Complaints", "url": url_for("complaints")}],
            })
        note = row["remarks"] or "No follow-up remarks yet."
        reply = (
            f"Complaint #{row['id']}: {row['title']}\n"
            f"Status: {row['status']} | Priority: {row['priority']}\n"
            f"Department: {row['department']} ({row['assigned_to'] or 'Unassigned'})\n"
            f"Location: {row['building']} · {row['room']}\n"
            f"Latest Note: {note}"
        )
        return jsonify({
            "reply": reply,
            "links": [{"label": f"Open Complaint #{row['id']}", "url": url_for("view_complaint", complaint_id=row["id"])}],
        })

    # 2. Live database summary / counts
    if any(k in msg for k in ["summary", "stat", "how many", "total", "open", "pending", "resolved", "progress", "count", "report"]):
        if not logged_in:
            return jsonify({
                "reply": "Please sign in to see live complaint counts and department summaries.",
                "links": [{"label": "Go to Login", "url": url_for("login")}],
            })
        conn = get_connection()
        total = conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0]
        open_c = conn.execute("SELECT COUNT(*) FROM complaints WHERE status = 'Open'").fetchone()[0]
        prog_c = conn.execute("SELECT COUNT(*) FROM complaints WHERE status = 'In Progress'").fetchone()[0]
        res_c = conn.execute("SELECT COUNT(*) FROM complaints WHERE status = 'Resolved'").fetchone()[0]
        high_c = conn.execute("SELECT COUNT(*) FROM complaints WHERE priority = 'High' AND status != 'Resolved'").fetchone()[0]
        flagged = conn.execute(
            "SELECT COUNT(*) FROM complaints WHERE image_verdict IN ('Suspicious (Review Needed)', 'Likely Fake / Edited')"
        ).fetchone()[0]
        conn.close()
        rate = round((res_c / total) * 100) if total else 0
        reply = (
            f"Live Campus Summary:\n"
            f"• Total complaints: {total}\n"
            f"• Open: {open_c} ({high_c} high priority pending)\n"
            f"• In Progress: {prog_c}\n"
            f"• Resolved: {res_c} ({rate}% resolution rate)\n"
            f"• Flagged photos: {flagged}"
        )
        links = [
            {"label": "View Dashboard", "url": url_for("dashboard")},
            {"label": "Open Issues", "url": url_for("complaints", status="Open")},
        ]
        return jsonify({"reply": reply, "links": links})

    # 3. Category & department officer lookup
    category_keywords = {
        "water": ("Drinking Water", "CIVIL"),
        "cooler": ("Drinking Water", "CIVIL"),
        "purifier": ("Drinking Water", "CIVIL"),
        "sanitation": ("Sanitation", "CIVIL"),
        "washroom": ("Sanitation", "CIVIL"),
        "toilet": ("Sanitation", "CIVIL"),
        "drain": ("Sanitation", "CIVIL"),
        "dustbin": ("Sanitation", "CIVIL"),
        "bus": ("Transportation", "MECH"),
        "transport": ("Transportation", "MECH"),
        "route": ("Transportation", "MECH"),
        "wifi": ("IT & Wi-Fi", "IT"),
        "wi-fi": ("IT & Wi-Fi", "IT"),
        "internet": ("IT & Wi-Fi", "IT"),
        "network": ("IT & Wi-Fi", "IT"),
        "lan": ("IT & Wi-Fi", "IT"),
        "fan": ("Electrical & Fans/AC", "EEE"),
        "light": ("Electrical & Fans/AC", "EEE"),
        "power": ("Electrical & Fans/AC", "EEE"),
        "ac ": ("Electrical & Fans/AC", "EEE"),
        "electric": ("Electrical & Fans/AC", "EEE"),
        "classroom": ("Classrooms", "CSE"),
        "projector": ("Classrooms", "CSE"),
        "bench": ("Classrooms", "CSE"),
        "desk": ("Classrooms", "CSE"),
        "lab": ("Laboratories", "CSE"),
        "library": ("Library", "IT"),
        "hostel": ("Hostel & Canteen", "CIVIL"),
        "canteen": ("Hostel & Canteen", "CIVIL"),
    }
    for kw, (cat_name, dept_code) in category_keywords.items():
        if kw in msg or msg.strip() == "ac":
            officer = DEPT_OFFICERS[dept_code]
            links = [{"label": f"Report {cat_name}", "url": url_for("add_complaint")}] if logged_in else []
            return jsonify({
                "reply": (
                    f"{cat_name} issues are routed to the {dept_code} department by default.\n"
                    f"Officer In-Charge: {officer}."
                ),
                "links": links,
            })

    # Direct department mention (CSE, ECE, EEE, MECH, CIVIL, IT, CSM, CSD)
    for dept in DEPARTMENTS:
        if re.search(rf"\b{dept.lower()}\b", msg):
            links = [{"label": f"View {dept} Complaints", "url": url_for("complaints", department=dept)}] if logged_in else []
            return jsonify({
                "reply": f"{dept} Department Officer In-Charge:\n{DEPT_OFFICERS[dept]}.",
                "links": links,
            })

    if any(k in msg for k in ["officer", "department", "who handles", "responsible", "contact", "hod", "incharge", "in-charge"]):
        lines = "\n".join(f"• {d}: {o}" for d, o in DEPT_OFFICERS.items())
        return jsonify({
            "reply": f"Here are the responsible officers by department:\n{lines}",
            "links": [{"label": "Submit Complaint", "url": url_for("add_complaint")}] if logged_in else [],
        })

    # 4. How to submit a complaint
    if any(k in msg for k in ["submit", "add", "file", "new complaint", "raise", "how to report"]):
        return jsonify({
            "reply": (
                "To submit a grievance:\n"
                "1. Open Submit Complaint (+ Submit).\n"
                "2. Enter title, description, category (auto-suggests department), building & room.\n"
                "3. Optionally attach a proof photo — it's checked automatically!\n"
                "The responsible department officer is assigned right away."
            ),
            "links": [{"label": "Submit Complaint", "url": url_for("add_complaint")}] if logged_in else [{"label": "Login First", "url": url_for("login")}],
        })

    # 5. Photo Checker / Fake detection / Google Lens
    if any(k in msg for k in ["photo", "image", "fake", "edited", "ela", "lens", "google lens", "exif", "duplicate", "ai"]):
        return jsonify({
            "reply": (
                "The Photo Checker screens evidence photos with 4 checks (0–100 suspicion score):\n"
                "• Duplicate Check (SHA-256) — +60 pts if reused\n"
                "• EXIF & AI Metadata — +55 AI / +40 editor / +5 missing EXIF\n"
                "• Error Level Analysis (ELA) — detects uneven edits\n"
                "• Noise & Resolution — flags tiny or overly smooth images\n\n"
                "Tip: Use 'Copy Image → Open Google Lens' inside Photo Checker to reverse-search any photo online."
            ),
            "links": [{"label": "Open Photo Checker", "url": url_for("check_image")}] if logged_in else [],
        })

    # 6. Roles / Login / Register
    if any(k in msg for k in ["login", "sign in", "admin", "student", "role", "password", "register", "account"]):
        return jsonify({
            "reply": (
                "Role Permissions:\n"
                "• Student: View dashboard, submit complaints with photos, filter 'My Complaints', track status, use Photo Checker.\n"
                "• Admin: Full access — update status, priority, department, officer, remarks, replace photos, and delete records.\n"
                "Demo account cards are available directly on the Login page."
            ),
            "links": [] if logged_in else [
                {"label": "Login Page", "url": url_for("login")},
                {"label": "Student Register", "url": url_for("register")},
            ],
        })

    # 7. Feedback / Ratings
    if any(k in msg for k in ["feedback", "rating", "review", "suggestion", "rate"]):
        return jsonify({
            "reply": (
                "You can share a 1–5 star rating and suggestion on the Feedback page. "
                "Your input helps improve campus resolution speed and portal features!"
            ),
            "links": [{"label": "Open Feedback", "url": url_for("feedback")}] if logged_in else [{"label": "Login First", "url": url_for("login")}],
        })

    # 8. Greetings / Help menu
    if any(k in msg for k in ["hi", "hello", "hey", "help", "menu", "what can you do", "namaste"]):
        return jsonify({
            "reply": (
                "Hello! I'm your Campus Grievance Assistant. You can ask me:\n"
                "• 'summary' — live open / in-progress / resolved counts\n"
                "• 'status #1' — check any complaint by ID\n"
                "• 'who handles water' or 'ECE officer' — department ownership\n"
                "• 'how to submit' — step-by-step complaint guide\n"
                "• 'photo checker' or 'google lens' — fake photo detection help"
            ),
            "links": [{"label": "Dashboard", "url": url_for("dashboard")}] if logged_in else [],
        })

    # Fallback
    return jsonify({
        "reply": (
            "I didn't quite catch that. Try asking:\n"
            "• 'summary' (live complaint counts)\n"
            "• 'status #1' (lookup by ID)\n"
            "• 'who handles sanitation'\n"
            "• 'how to submit'\n"
            "• 'photo checker' or 'google lens'"
        ),
        "links": [],
    })


# ---------------------------------------------------------
# ROUTE 9: Feedback & Ratings (Student & Faculty)
# ---------------------------------------------------------
@app.route("/feedback", methods=["GET", "POST"])
@login_required
def feedback():
    if request.method == "POST":
        topic = request.form.get("topic", "General Portal")
        raw_rating = request.form.get("rating", "")
        message = request.form.get("message", "").strip()

        if topic not in FEEDBACK_TOPICS:
            topic = "General Portal"
        if not raw_rating.isdigit() or not (1 <= int(raw_rating) <= 5):
            flash("Please select a star rating between 1 and 5.", "error")
            return redirect(url_for("feedback"))
        if not message:
            flash("Please enter your feedback message.", "error")
            return redirect(url_for("feedback"))

        conn = get_connection()
        conn.execute(
            """
            INSERT INTO feedback (user_name, user_role, username, topic, rating, message, created_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["full_name"],
                session["role"],
                session["username"],
                topic,
                int(raw_rating),
                message,
                date.today().isoformat(),
            ),
        )
        conn.commit()
        conn.close()

        flash("Thank you! Your feedback has been submitted.", "success")
        return redirect(url_for("feedback"))

    conn = get_connection()
    rows = conn.execute("SELECT * FROM feedback ORDER BY created_date DESC, id DESC").fetchall()
    total_fb = len(rows)
    avg_rating = round(sum(r["rating"] for r in rows) / total_fb, 1) if total_fb else 0.0
    five_star = sum(1 for r in rows if r["rating"] == 5)
    positive_count = sum(1 for r in rows if r["rating"] >= 4)
    conn.close()

    return render_template(
        "feedback.html",
        feedback_list=rows,
        topics=FEEDBACK_TOPICS,
        total_fb=total_fb,
        avg_rating=avg_rating,
        five_star=five_star,
        positive_count=positive_count,
    )


@app.route("/feedback/delete/<int:feedback_id>", methods=["POST"])
@admin_required
def delete_feedback(feedback_id):
    conn = get_connection()
    conn.execute("DELETE FROM feedback WHERE id = ?", (feedback_id,))
    conn.commit()
    conn.close()
    flash(f"Feedback #{feedback_id} deleted.", "info")
    return redirect(url_for("feedback"))


# Create/migrate database and seed demo users/samples automatically on startup
init_database()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5055, debug=False)
