# Campus Grievance System — AITAM, Tekkali

A **simple, understandable B.Tech project** built with **Python, Flask, SQLite, Pillow, NumPy, HTML, and CSS** (works offline, zero external frameworks required).

## Features

- **Student vs. Faculty/Admin Login** (`/login`, `/register`, `/logout`) with hashed passwords (`werkzeug.security`)
- **Dashboard** (`/`) with KPI summary cards, Photo Verification banner, clickable CSS bar charts, and recent 6 complaints
- **All Complaints** (`/complaints`) with search, filters, `All Campus` / `My Complaints` tabs (Student), photo verdict badges, quick status dropdown & delete (Admin)
- **Submit Complaint** (`/add`) with category-to-department auto-suggestion, automatic officer assignment (`DEPT_OFFICERS`), and optional proof photo upload with live preview
- **Complaint Detail & Follow-Up** (`/complaint/<id>`) with side-by-side **Original Photo vs. ELA Tampering Map**, Google Lens copy/search buttons, and Admin update form (Student sees read-only tracking steps)
- **Fake / Edited Photo Checker** (`/check-image`) with a fair `0–100` suspicion score across 4 explainable checks (**Duplicate SHA-256**, **EXIF & AI Metadata**, **Error Level Analysis**, **Noise & Resolution**) plus **Google Lens** reverse image search
- **Feedback & Ratings** (`/feedback`) with 1–5 star ratings, topic selection, summary stats, and Admin moderation
- **Offline Campus Assistant Chatbot** (`Help Chat` floating button, `POST /api/chat`) for live summary counts, status lookup by ID, department officer info, and portal help

## Demo Accounts

| Role | Username | Password | Name |
|---|---|---|---|
| **Student** | `student` | `student123` | `Vyshnavi` |
| **Faculty / Admin** | `admin` | `admin123` | `Campus Admin` |

## Folder Structure

```text
campusgrievance/
├── app.py                # Main Flask backend & SQLite setup
├── image_checker.py      # Fake/edited image detection (Pillow + NumPy)
├── complaints.db         # SQLite database (users, complaints, feedback)
├── requirements.txt      # Flask, Pillow, numpy
├── start_dashboard.bat   # Double-click Windows launcher
├── README.md             # Project documentation
├── templates/
│   ├── base.html         # Navbar, footer, flash alerts & chatbot widget
│   ├── login.html        # Student / Faculty Login + demo accounts
│   ├── register.html     # Student registration
│   ├── dashboard.html    # KPI cards, bar charts & recent complaints
│   ├── complaints.html   # Search, filter & manage complaints
│   ├── add.html          # Submit complaint + photo upload
│   ├── view.html         # Details, ELA map, Google Lens & follow-up
│   ├── check_image.html  # Photo Checker + Google Lens search
│   └── feedback.html     # 1–5 star feedback & ratings
└── static/
    ├── style.css         # Blue/navy responsive stylesheet
    └── uploads/          # Saved evidence photos & ELA maps
```

## How to Run

Double-click **`start_dashboard.bat`**, or run inside the `campusgrievance` folder:
```powershell
pip install -r requirements.txt
python app.py
```
Then open **http://127.0.0.1:5055** in your browser.
