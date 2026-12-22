"""
Image Authenticity Checker (Simple Forensics for B.Tech Project)
----------------------------------------------------------------
Uses 4 classic, explainable checks with Pillow + NumPy (works 100% offline):
  1. Duplicate Hash Check    -> Flags exact copies already uploaded in another complaint
  2. Metadata / EXIF Check   -> Looks for editing/AI software tags vs. camera info
  3. Error Level Analysis    -> Re-saves as JPEG & checks for unevenly edited regions
  4. Noise & Size Check      -> Detects unusually smooth/synthetic images or tiny crops

Scoring is intentionally FAIR to real photos shared via WhatsApp/social media:
  - Missing EXIF alone only adds +5 points (NOT flagged as fake!)
  - Real editing/AI tags, duplicate uploads, or strong ELA anomalies drive high scores.
  - 0-34  : Likely Authentic
  - 35-64 : Suspicious (Review Needed)
  - 65-100: Likely Fake / Edited
"""

import hashlib
import io
import os
import numpy as np
from PIL import Image, ImageChops, ImageEnhance, ExifTags

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

# Keywords commonly left behind by photo editors or AI image generators
SUSPICIOUS_SOFTWARE = [
    "photoshop", "gimp", "canva", "snapseed", "picsart", "lightroom",
    "affinity", "pixlr", "paint.net", "corel", "illustrator", "inkscape",
    "midjourney", "stable diffusion", "dall-e", "dalle", "firefly",
    "flux", "imagen", "gemini", "chatgpt", "openai", "comfyui",
    "automatic1111", "leonardo", "bing image", "ai generated", "c2pa",
    "faceapp", "remini",
]

# PNG/JPEG metadata keys often used by AI generators
AI_META_KEYS = {"parameters", "prompt", "workflow", "dream", "sd-metadata", "c2pa"}


def is_allowed_file(filename):
    """Return True if the filename has an allowed image extension."""
    ext = os.path.splitext(filename)[1].lower()
    return ext in ALLOWED_EXTENSIONS


def compute_sha256(file_bytes):
    """Compute a unique fingerprint (SHA-256 hash) for duplicate detection."""
    return hashlib.sha256(file_bytes).hexdigest()


def _check_metadata(img, raw_bytes):
    """Check EXIF tags (IFD0 + SubIFD), PNG text chunks, and raw header bytes."""
    score = 0
    findings = []
    status = "pass"

    meta_text_parts = []
    camera_make = ""
    camera_model = ""
    date_taken = ""

    # 1. Read standard EXIF tags (IFD0 + Exif SubIFD)
    try:
        exif = img.getexif()
        if exif:
            for tag_id, value in exif.items():
                tag_name = str(ExifTags.TAGS.get(tag_id, tag_id))
                val_str = str(value).strip()
                meta_text_parts.append(f"{tag_name}: {val_str}")
                if tag_name == "Make" and val_str:
                    camera_make = val_str
                elif tag_name == "Model" and val_str:
                    camera_model = val_str
                elif tag_name in ("DateTimeOriginal", "DateTime") and val_str:
                    date_taken = val_str
            try:
                sub_ifd = exif.get_ifd(0x8769)
                for tag_id, value in (sub_ifd or {}).items():
                    tag_name = str(ExifTags.TAGS.get(tag_id, tag_id))
                    val_str = str(value).strip()
                    meta_text_parts.append(f"{tag_name}: {val_str}")
                    if tag_name == "DateTimeOriginal" and val_str and not date_taken:
                        date_taken = val_str
                    elif tag_name in ("LensMake", "LensModel") and val_str and not camera_model:
                        camera_model = val_str
            except Exception:
                pass
    except Exception:
        pass

    # 2. Read image.info dictionary (PNG text chunks, JPEG comments, etc.)
    ai_key_found = None
    for k, v in (img.info or {}).items():
        key_lower = str(k).lower()
        if key_lower in AI_META_KEYS:
            ai_key_found = str(k)
        if isinstance(v, (str, int, float)):
            meta_text_parts.append(f"{k}: {v}")
        elif isinstance(v, bytes) and len(v) < 20000:
            meta_text_parts.append(v.decode("latin-1", errors="ignore"))

    # 3. Scan the first 64 KB of raw bytes for XMP/C2PA/editor strings
    header_text = raw_bytes[:65536].decode("latin-1", errors="ignore").lower()
    combined_lower = " ".join(meta_text_parts).lower() + " " + header_text

    # Check AI-specific metadata keys
    if ai_key_found:
        score += 55
        status = "fail"
        findings.append(f"AI generator metadata field found ('{ai_key_found}').")

    # Check known editing / AI software names
    matched_tools = [tool.title() for tool in SUSPICIOUS_SOFTWARE if tool in combined_lower]
    if matched_tools:
        unique_tools = ", ".join(sorted(set(matched_tools))[:3])
        score += 40
        if status != "fail":
            status = "warn"
        findings.append(f"Editing / AI software signature detected: {unique_tools}.")

    # Check camera presence (helpful indicator of real phone/camera photo)
    if camera_make or camera_model:
        cam = f"{camera_make} {camera_model}".strip()
        findings.append(f"Camera metadata found: {cam}" + (f" ({date_taken})" if date_taken else "") + ".")
    else:
        score += 5
        if status == "pass":
            status = "info"
        findings.append(
            "No camera Make/Model EXIF data (+5 pts). This is normal for WhatsApp, "
            "social media, or screenshot photos and does NOT mean it is fake."
        )

    card = {
        "name": "EXIF & AI Metadata",
        "status": status,
        "points": score,
        "detail": " ".join(findings),
    }
    return score, findings, card


def _compute_ela(img, jpeg_quality=90):
    """
    Error Level Analysis (ELA):
    Re-saves image as JPEG and measures pixel differences.
    Automatically falls back to quality 75 if quality 90 shows almost zero difference.
    """
    score = 0
    findings = []
    status = "pass"

    rgb = img.convert("RGB")
    buffer = io.BytesIO()
    rgb.save(buffer, format="JPEG", quality=jpeg_quality)
    buffer.seek(0)
    resaved = Image.open(buffer).convert("RGB")

    diff = ImageChops.difference(rgb, resaved)
    diff_arr = np.asarray(diff, dtype=np.float32)

    used_quality = jpeg_quality
    if float(diff_arr.mean()) < 0.25 and jpeg_quality > 75:
        used_quality = 75
        buffer = io.BytesIO()
        rgb.save(buffer, format="JPEG", quality=used_quality)
        buffer.seek(0)
        resaved = Image.open(buffer).convert("RGB")
        diff = ImageChops.difference(rgb, resaved)
        diff_arr = np.asarray(diff, dtype=np.float32)

    gray_err = diff_arr.mean(axis=2)
    mean_err = float(gray_err.mean())
    std_err = float(gray_err.std())
    p99_err = float(np.percentile(gray_err, 99))

    # Measure regional inconsistency using an 8x8 block grid
    h, w = gray_err.shape
    bh = max(h // 8, 1)
    bw = max(w // 8, 1)
    block_means = []
    for r in range(0, h - bh + 1, bh):
        for c in range(0, w - bw + 1, bw):
            block_means.append(float(gray_err[r:r + bh, c:c + bw].mean()))

    block_max = float(np.max(block_means)) if block_means else 0.0
    block_median = float(np.median(block_means)) if block_means else 0.0
    inconsistency_ratio = (block_max / (block_median + 0.5)) if block_means else 1.0

    # Create a bright, easy-to-see ELA heatmap
    scale = 18.0
    extrema = diff.getextrema()
    max_diff = max(ex[1] for ex in extrema)
    if max_diff > 0:
        scale = min(255.0 / max_diff, 25.0)
    ela_visual = ImageEnhance.Brightness(diff).enhance(scale)

    if inconsistency_ratio >= 4.2 and block_max >= 5.0:
        score += 35
        status = "fail"
        findings.append(
            f"High ELA inconsistency across regions (ratio {inconsistency_ratio:.1f}x at Q{used_quality}) — possible copy-paste or local edit."
        )
    elif inconsistency_ratio >= 2.8 and block_max >= 4.0:
        score += 18
        status = "warn"
        findings.append(
            f"Moderate ELA difference across regions (ratio {inconsistency_ratio:.1f}x at Q{used_quality}) — some areas compressed differently."
        )
    elif block_max < 1.0:
        findings.append(
            f"Uniform compression (mean {mean_err:.2f} at Q{used_quality}) — no uneven edited spots detected."
        )
    else:
        safe_ratio = max(1.0, inconsistency_ratio)
        findings.append(
            f"Uniform compression (mean {mean_err:.1f}, ratio {safe_ratio:.1f}x at Q{used_quality}) — looks consistent."
        )

    if std_err > 12.0 or p99_err > 45.0:
        score += 8
        if status == "pass":
            status = "warn"
        findings.append("Sharp localized compression spikes detected in the ELA map.")

    ela_visual.thumbnail((900, 900))
    card = {
        "name": "Error Level Analysis (ELA)",
        "status": status,
        "points": score,
        "detail": " ".join(findings),
    }
    return score, findings, ela_visual, card


def _check_noise_and_size(img):
    """Check resolution and simple high-frequency noise (to catch synthetic/tiny images)."""
    score = 0
    findings = []
    status = "pass"

    w, h = img.size
    if w < 300 or h < 300:
        score += 8
        status = "warn"
        findings.append(f"Very small resolution ({w}×{h} px) — may be a thumbnail or cropped screenshot.")
    else:
        findings.append(f"Normal resolution ({w}×{h} px).")

    gray = np.asarray(img.convert("L").resize((min(w, 512), min(h, 512))), dtype=np.float32)
    if gray.shape[0] > 4 and gray.shape[1] > 4:
        laplacian_like = (
            -4 * gray[1:-1, 1:-1]
            + gray[:-2, 1:-1]
            + gray[2:, 1:-1]
            + gray[1:-1, :-2]
            + gray[1:-1, 2:]
        )
        noise_var = float(np.var(laplacian_like))
        if noise_var < 4.0:
            score += 10
            if status == "pass":
                status = "info"
            findings.append(f"Very smooth surface texture (noise {noise_var:.1f}) — typical of flat graphics, heavy filters, or synthetic images.")
        elif noise_var > 2500.0:
            score += 6
            if status == "pass":
                status = "info"
            findings.append(f"Very high edge sharpness/noise ({noise_var:.0f}).")
        else:
            findings.append(f"Natural texture/noise level ({noise_var:.1f}).")

    card = {
        "name": "Noise & Resolution",
        "status": status,
        "points": score,
        "detail": " ".join(findings),
    }
    return score, findings, card


def analyze_image(file_bytes, duplicate_complaint_id=None):
    """
    Run all 4 authenticity checks on uploaded image bytes.

    Returns a dict with verdict, score (0-100), summary, reasons (list[str]),
    checks (structured scorecard dicts), ela_image, sha256, width, height, format.
    """
    img = Image.open(io.BytesIO(file_bytes))
    img_format = img.format or "UNKNOWN"
    img.load()

    sha256 = compute_sha256(file_bytes)
    total_score = 0
    reasons = []
    checks = []

    # 1. Duplicate check
    if duplicate_complaint_id is not None:
        dup_pts = 60
        total_score += dup_pts
        dup_msg = f"Exact same photo was already uploaded in Complaint #{duplicate_complaint_id}."
        reasons.append(f"Duplicate photo detected! {dup_msg}")
        checks.append({
            "name": "Duplicate Check (SHA-256)",
            "status": "fail",
            "points": dup_pts,
            "detail": dup_msg,
        })
    else:
        dup_msg = "Unique photo — not previously uploaded in another complaint."
        reasons.append(dup_msg)
        checks.append({
            "name": "Duplicate Check (SHA-256)",
            "status": "pass",
            "points": 0,
            "detail": dup_msg,
        })

    # 2. Metadata / EXIF check
    meta_score, meta_reasons, meta_card = _check_metadata(img, file_bytes)
    total_score += meta_score
    reasons.extend(meta_reasons)
    checks.append(meta_card)

    # 3. Error Level Analysis (ELA)
    ela_score, ela_reasons, ela_image, ela_card = _compute_ela(img)
    total_score += ela_score
    reasons.extend(ela_reasons)
    checks.append(ela_card)

    # 4. Noise & Resolution check
    noise_score, noise_reasons, noise_card = _check_noise_and_size(img)
    total_score += noise_score
    reasons.extend(noise_reasons)
    checks.append(noise_card)

    final_score = max(0, min(100, int(round(total_score))))

    if final_score >= 65:
        verdict = "Likely Fake / Edited"
        summary = "Strong signs of AI generation, heavy editing, or duplicate reuse. Ask the reporter for the original unedited photo."
    elif final_score >= 35:
        verdict = "Suspicious (Review Needed)"
        summary = "Some warning signs were found (such as editing software tags or uneven compression). Admin should review manually."
    else:
        verdict = "Likely Authentic"
        summary = "No strong signs of editing, AI generation, or reuse were detected."

    return {
        "verdict": verdict,
        "summary": summary,
        "score": final_score,
        "reasons": reasons,
        "checks": checks,
        "ela_image": ela_image,
        "sha256": sha256,
        "width": img.size[0],
        "height": img.size[1],
        "format": img_format,
    }
