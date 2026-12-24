"""
netcheck.py - internet check shared by the collector, run_digest.py and the catch-up.

is_online(host, port)   True if a TCP connection to host:port opens within 10 seconds
wait_for_internet(...)  checks, then waits and checks again every `interval` seconds,
                        up to `max_wait` seconds; logs each wait; True once online

Simulating an offline PC (tests only): pass check=offline_checker("always") or
offline_checker("once") instead of the real check.
"""

import socket
import threading
import time

GMAIL_SMTP = ("smtp.gmail.com", 465)     # what the email step needs
NEWS = ("news.google.com", 443)          # what the collector needs


def is_online(host, port, timeout=10):
    """The connection runs in a helper thread with a hard limit of timeout + 5 seconds:
    the socket timeout does not cover the DNS lookup, which can hang on a bad network."""
    result = {"ok": False}

    def attempt():
        try:
            with socket.create_connection((host, port), timeout=timeout):
                result["ok"] = True
        except OSError:
            pass

    t = threading.Thread(target=attempt, daemon=True)
    t.start()
    t.join(timeout + 5)
    return result["ok"] and not t.is_alive()


def offline_checker(mode):
    """Fake check for tests: 'always' offline, or offline only on the first 'once' check."""
    calls = {"n": 0}

    def check(host, port, timeout=10):
        calls["n"] += 1
        return mode == "once" and calls["n"] > 1
    return check


def wait_for_internet(host, port, interval, max_wait, log, check=None, sleep=time.sleep):
    """Returns True as soon as host:port answers; False after max_wait seconds offline."""
    check = check or is_online
    waited = 0
    while True:
        if check(host, port):
            if waited:
                log.info("Internet is back after %s (%s:%s answers)", _fmt(waited), host, port)
            return True
        if waited + interval > max_wait:
            log.error("OFFLINE: no internet access (%s:%s) for %s; giving up", host, port, _fmt(waited))
            return False
        log.warning("Offline (%s:%s does not answer); waiting %s before checking again "
                    "(waited %s of %s so far)", host, port, _fmt(interval), _fmt(waited), _fmt(max_wait))
        sleep(interval)
        waited += interval


def _fmt(seconds):
    seconds = int(seconds)
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{seconds // 3600} h"
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"
