"""Shared pacing for every Gemini HTTP attempt in this Director process."""
import math
import re
import threading
import time

import requests

from .ai_stream import send_stream

def model_name(model):
    name = str(model).strip().removeprefix("gemini:").removeprefix("models/")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError("Invalid Gemini model ID")
    # Only mirror Google's automatic redirects. Never change paid tiers on failure.
    return {
        "gemini-3.7-flash": "gemini-3.8-flash",
        "gemini-3.5-flash": "gemini-3.6-flash",
        "gemini-2.5-pro": "gemini-3.8-flash",
        "gemini-2.5-flash": "gemini-3.5-flash-lite",
        "gemini-4-argon": "gemini-4-carbon",
    }.get(name, name)


def model_url(model):
    return "https://generativelanguage.googleapis.com/v1beta/models/" + model_name(model)


_lock = threading.Lock()
_next_call = 0.0


def minute_quota_delay(response):
    if response is None or response.status_code != 429:
        return None
    body = response.text
    if re.search(r'per[ _-]*day|daily|limit:\s*0\b', body, re.I):
        return None
    if not re.search(r'per[ _-]*minute|requests/min|tokens/min', body, re.I):
        return None
    delays = [float(v) for v in re.findall(r'(?:retry in\s+|"retryDelay"\s*:\s*")([0-9]+(?:\.[0-9]+)?)s', body, re.I)]
    header = response.headers.get('Retry-After', '')
    if re.fullmatch(r'\d+(?:\.\d+)?', header):
        delays.append(float(header))
    return math.ceil(max(delays, default=60)) + 1


def post(url, **kwargs):
    global _next_call
    for attempt in range(4):
        while True:
            with _lock:
                now = time.monotonic()
                wait = _next_call - now
                if wait <= 0:
                    _next_call = now + 4.1
                    break
            time.sleep(wait)
        response = requests.post(url, **kwargs)
        delay = minute_quota_delay(response)
        if response.status_code == 503:
            retry_after = response.headers.get('Retry-After', '')
            delay = max(5 * 2**attempt, int(retry_after) if retry_after.isdecimal() else 0)
            reason = 'Gemini temporarily unavailable.'
        elif delay is not None:
            reason = 'Gemini minute limit reached.'
        else:
            return response
        with _lock:
            _next_call = max(_next_call, time.monotonic() + delay)
        if attempt == 3:
            return response
        response.close()
        send_stream('status', f'{reason} Retrying in {delay} seconds…')
