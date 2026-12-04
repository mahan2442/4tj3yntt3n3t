# -*- coding: utf-8 -*-
"""
ROYAL - Bale channel owner promotion bot, adapted for Render Web Service.
Environment variables:
  TOKEN    = Bale bot token
  OWNER_ID = Numeric Bale user ID of the bot owner
"""

import os
import time
import logging
import threading
import requests
from flask import Flask, jsonify

TOKEN = os.getenv("TOKEN", "").strip()
OWNER_ID_RAW = os.getenv("OWNER_ID", "").strip()

try:
    OWNER_ID = int(OWNER_ID_RAW)
except (TypeError, ValueError):
    OWNER_ID = 0

API_BASE = f"https://tapi.bale.ai/bot{TOKEN}/"
POLL_TIMEOUT = 25
RETRY_DELAY = 5
REQUEST_TIMEOUT = 40

OWNER_PERMISSIONS = {
    "can_be_edited": True,
    "can_change_info": True,
    "can_post_messages": True,
    "can_edit_messages": True,
    "can_delete_messages": True,
    "can_invite_users": True,
    "can_restrict_members": True,
    "can_pin_messages": True,
    "can_promote_members": True,
    "can_send_messages": True,
    "can_send_media_messages": True,
    "can_reply_to_story": True,
    "can_send_link_message": True,
    "can_send_forwarded_message": True,
    "can_see_members": True,
    "can_add_story": True,
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
log = logging.getLogger("royal-bale")

app = Flask(__name__)
poller_started = False
poller_lock = threading.Lock()


def api_call(method, payload=None):
    response = requests.post(
        API_BASE + method,
        json=payload or {},
        timeout=REQUEST_TIMEOUT
    )
    response.raise_for_status()
    data = response.json()
    if not data.get("ok", False):
        raise RuntimeError(data.get("description", f"{method} failed"))
    return data.get("result")


def handle_update(update):
    change = update.get("my_chat_member")
    if not isinstance(change, dict):
        return

    chat = change.get("chat") or {}
    new_member = change.get("new_chat_member") or {}

    if chat.get("type") != "channel":
        return
    if new_member.get("status") != "administrator":
        return

    if not new_member.get("can_promote_members", False):
        log.warning(
            "Bot is admin in %s but does not have can_promote_members.",
            chat.get("title") or chat.get("id")
        )
        return

    chat_id = chat.get("id")
    if chat_id is None:
        log.error("Channel ID missing from membership update.")
        return

    request_data = {
        "chat_id": chat_id,
        "user_id": OWNER_ID,
        **OWNER_PERMISSIONS,
    }

    try:
        result = api_call("promoteChatMember", request_data)
        if result:
            log.info("Promotion request succeeded for owner %s in channel %s.",
                     OWNER_ID, chat_id)
        else:
            log.warning("API did not confirm promotion in channel %s.", chat_id)
    except Exception:
        log.exception(
            "Promotion failed in channel %s. Check Bale API support, owner ID, "
            "and the permissions delegated to the bot.", chat_id
        )


def polling_loop():
    offset = None
    log.info("ROYAL polling loop started.")

    while True:
        try:
            payload = {
                "timeout": POLL_TIMEOUT,
                "allowed_updates": ["my_chat_member"],
            }
            if offset is not None:
                payload["offset"] = offset

            updates = api_call("getUpdates", payload) or []
            for update in updates:
                update_id = update.get("update_id")
                if isinstance(update_id, int):
                    offset = update_id + 1
                handle_update(update)

        except requests.RequestException as exc:
            log.error("Network error while polling Bale: %s", exc)
            time.sleep(RETRY_DELAY)
        except Exception:
            log.exception("Unexpected polling error.")
            time.sleep(RETRY_DELAY)


def start_poller_once():
    global poller_started
    with poller_lock:
        if poller_started:
            return
        poller_started = True
        thread = threading.Thread(target=polling_loop, name="bale-poller", daemon=True)
        thread.start()


@app.get("/")
def index():
    return jsonify({
        "name": "ROYAL",
        "service": "Bale bot",
        "status": "running",
        "health": "/health"
    })


@app.get("/health")
def health():
    return jsonify({"status": "ok", "bot_configured": bool(TOKEN and OWNER_ID > 0)}), 200


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Missing TOKEN environment variable.")
    if OWNER_ID <= 0:
        raise SystemExit("OWNER_ID must be a positive numeric Bale user ID.")

    start_poller_once()
    port = int(os.getenv("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
else:
    # Gunicorn imports this module; start the poller when the worker loads.
    if TOKEN and OWNER_ID > 0:
        start_poller_once()
