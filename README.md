# Ray-Ban Meta Glasses Bridge Server

A bridge between the Meta Wearables Device Access Toolkit and Hermes Agent webhooks.

## Architecture

```
[Ray-Ban Display Glasses]
        │
        │  (Bluetooth to phone)
        ▼
[Meta Wearables SDK on phone]
        │
        │  (HTTPS POST)
        ▼
[This Bridge Server]  ←  http://your-server:9000
        │
        │  (HTTP POST)
        ▼
[Hermes Webhook Adapter]  ←  http://your-server:8644/webhooks/rayban
        │
        │  (Agent processes, responds)
        ▼
[Your preferred delivery: Telegram, Discord, etc.]
```

## Quick Start

```bash
cd Documents/Projects/rayban-bridge-server
pip install -r requirements.txt
cp config.example.yaml config.yaml
# Edit config.yaml with your Hermes webhook URL and secrets
python server.py
```

## Endpoints

- `POST /capture/photo` — Upload a photo from the glasses
- `POST /capture/audio` — Upload an audio clip from the glasses
- `GET /health` — Health check

## Hermes Webhook Config

Add this to your `~/.hermes/config.yaml`:

```yaml
platforms:
  webhook:
    enabled: true
    extra:
      port: 8644
      secret: "your-hermes-secret"
      routes:
        rayban:
          events: ["capture"]
          secret: "your-bridge-secret"
          prompt: |
            Analyze this image/audio from Ray-Ban Meta glasses:
            {__raw__}
            Describe what's visible, identify any text or objects,
            and respond conversationally.
          skills: ["vision"]
          deliver: "telegram"
          deliver_extra:
            chat_id: "-1001234567890"
```
