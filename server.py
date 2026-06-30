#!/usr/bin/env python3
"""
Ray-Ban Meta Glasses Bridge Server

Receives media from the Meta Wearables SDK on a paired phone,
forwards it to a Hermes Agent webhook, and returns the agent response.
"""

import os
import sys
import json
import uuid
import time
import logging
from pathlib import Path

import yaml
import requests
from flask import Flask, request, jsonify

# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

def load_config(path: str = "config.yaml") -> dict:
    """Load config from YAML file, falling back to defaults."""
    defaults = {
        "hermes": {"url": "http://localhost:8644/webhooks/rayban", "secret": ""},
        "server": {"host": "0.0.0.0", "port": 9000},
        "storage": {"enabled": False, "directory": "./captures"},
        "log_level": "INFO",
    }
    config_path = Path(path)
    if config_path.exists():
        with open(config_path, "r") as f:
            user = yaml.safe_load(f) or {}
        # Deep-merge user config over defaults
        for key in defaults:
            if key in user:
                if isinstance(defaults[key], dict) and isinstance(user[key], dict):
                    defaults[key].update(user[key])
                else:
                    defaults[key] = user[key]
    return defaults

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

config = load_config()
app = Flask(__name__)

log_level = getattr(logging, config["log_level"].upper(), logging.INFO)
logging.basicConfig(
    level=log_level,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("rayban-bridge")

HERMES_URL = config["hermes"]["url"]
HERMES_SECRET = config["hermes"].get("secret", "")
SERVER_HOST = config["server"]["host"]
SERVER_PORT = config["server"]["port"]
STORAGE_ENABLED = config["storage"]["enabled"]
STORAGE_DIR = Path(config["storage"]["directory"])

if STORAGE_ENABLED:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def save_capture(data: bytes, content_type: str) -> str | None:
    """Optionally save captured media to disk."""
    if not STORAGE_ENABLED:
        return None
    ext = "jpg" if "image" in content_type else "wav"
    filename = f"{uuid.uuid4().hex}.{ext}"
    filepath = STORAGE_DIR / filename
    filepath.write_bytes(data)
    log.info("Saved capture: %s", filepath)
    return str(filepath)


def forward_to_hermes(media_file, event_type: str = "capture") -> dict:
    """Forward captured media to the Hermes webhook adapter."""
    headers = {}
    if HERMES_SECRET:
        import hmac
        import hashlib

        # Read file bytes for HMAC
        media_file.seek(0)
        body = media_file.read()
        media_file.seek(0)
        sig = hmac.new(
            HERMES_SECRET.encode(),
            body,
            hashlib.sha256,
        ).hexdigest()
        headers["X-Hermes-Signature"] = f"sha256={sig}"

    # Build a minimal JSON envelope alongside the file
    envelope = json.dumps({"event_type": event_type, "source": "rayban-bridge"})

    try:
        resp = requests.post(
            HERMES_URL,
            files={
                "media": (
                    f"capture_{uuid.uuid4().hex}.bin",
                    media_file,
                    "application/octet-stream",
                )
            },
            data={"envelope": envelope},
            headers=headers,
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as e:
        log.error("Failed to forward to Hermes: %s", e)
        return {"error": str(e), "status": "forward_failed"}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/health", methods=["GET"])
def health():
    """Simple health check."""
    return jsonify({"status": "ok", "service": "rayban-bridge"})


@app.route("/capture/photo", methods=["POST"])
def capture_photo():
    """Receive a photo from the Meta Wearables SDK.

    Expects a multipart/form-data POST with a 'photo' file field.
    Optionally includes 'metadata' as a JSON string (e.g. timestamp, location).
    """
    log.info("Received photo capture request")

    if "photo" not in request.files:
        return jsonify({"error": "No photo provided"}), 400

    photo_file = request.files["photo"]
    metadata_str = request.form.get("metadata", "{}")
    try:
        metadata = json.loads(metadata_str)
    except json.JSONDecodeError:
        metadata = {}

    # Save locally if storage is enabled
    save_capture(photo_file.read(), photo_file.content_type or "image/jpeg")

    # Forward to Hermes
    result = forward_to_hermes(photo_file, event_type="photo_capture")

    return jsonify({
        "status": "processed",
        "hermes_response": result,
        "metadata": metadata,
        "timestamp": time.time(),
    })


@app.route("/capture/audio", methods=["POST"])
def capture_audio():
    """Receive an audio clip from the Meta Wearables SDK.

    Expects a multipart/form-data POST with an 'audio' file field.
    """
    log.info("Received audio capture request")

    if "audio" not in request.files:
        return jsonify({"error": "No audio provided"}), 400

    audio_file = request.files["audio"]

    # Save locally if storage is enabled
    save_capture(audio_file.read(), audio_file.content_type or "audio/wav")

    # Forward to Hermes
    result = forward_to_hermes(audio_file, event_type="audio_capture")

    return jsonify({
        "status": "processed",
        "hermes_response": result,
        "timestamp": time.time(),
    })


@app.route("/capture/transcribe", methods=["POST"])
def capture_transcribe():
    """Receive a transcription + optional media from the SDK.

    Useful when the phone app handles speech-to-text locally
    and just sends the text + metadata to Hermes.
    """
    log.info("Received transcription request")

    text = request.form.get("transcript", "").strip()
    metadata_str = request.form.get("metadata", "{}")
    try:
        metadata = json.loads(metadata_str)
    except json.JSONDecodeError:
        metadata = {}

    if not text:
        return jsonify({"error": "No transcript provided"}), 400

    # Build a simple text envelope for Hermes
    envelope = json.dumps({
        "event_type": "transcription",
        "transcript": text,
        **metadata,
    })

    try:
        headers = {}
        if HERMES_SECRET:
            import hmac, hashlib
            sig = hmac.new(
                HERMES_SECRET.encode(),
                envelope.encode(),
                hashlib.sha256,
            ).hexdigest()
            headers["X-Hermes-Signature"] = f"sha256={sig}"

        resp = requests.post(
            HERMES_URL,
            data=envelope,
            headers={**headers, "Content-Type": "application/json"},
            timeout=120,
        )
        resp.raise_for_status()
        response_body = resp.json()
    except requests.RequestException as e:
        log.error("Failed to forward transcription: %s", e)
        response_body = {"error": str(e)}

    return jsonify({
        "status": "processed",
        "hermes_response": response_body,
        "transcript": text,
        "metadata": metadata,
        "timestamp": time.time(),
    })


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    log.info("Starting Ray-Ban Bridge Server on %s:%s", SERVER_HOST, SERVER_PORT)
    log.info("Hermes webhook target: %s", HERMES_URL)
    app.run(host=SERVER_HOST, port=SERVER_PORT, debug=False)
