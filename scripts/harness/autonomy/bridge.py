"""File protocol for trusted gateways to already-running workers and reviewers.

Give each gateway only its own inbox. Never expose the control directory or both
inboxes to an untrusted agent. The gateway is responsible for authentication,
isolation, billing caps and cancellation of remote work.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from .manifest import read_json


def exchange(inbox: Path, request: dict, active, deadline: float) -> dict:
    inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    if inbox.is_symlink() or inbox.stat().st_mode & 0o007:
        raise RuntimeError("insecure mailbox")
    nonce = uuid.uuid4().hex
    outbound = inbox / (nonce + ".request.json")
    incoming = inbox / (nonce + ".reply.json")
    temp = outbound.with_suffix(".tmp")
    try:
        with temp.open("x", encoding="utf-8") as stream:
            json.dump(dict(request, request_id=nonce, expires=deadline), stream)
        os.replace(temp, outbound)
        while time.time() < deadline and active():
            if incoming.exists():
                if incoming.is_symlink() or not incoming.is_file():
                    raise RuntimeError("invalid reply")
                reply = read_json(incoming)
                if not isinstance(reply, dict) or reply.get("request_id") != nonce:
                    raise RuntimeError("reply does not match request")
                return reply
            time.sleep(0.15)
        raise RuntimeError("expired request")
    finally:
        for entry in (outbound, incoming, temp):
            entry.unlink(missing_ok=True)
