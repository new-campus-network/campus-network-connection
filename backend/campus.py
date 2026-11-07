"""Campus guard using an explicitly selected, network-bound Dr.COM profile."""

import hashlib
import hmac
import threading
from urllib.parse import urlsplit

from core import auth, matching, netinfo


def sign_confirmation(key, preview_id):
    """Called by a trusted desktop host after the user approves a preview."""
    return hmac.new(key, ("cnm:campus-guard:" + preview_id).encode(), hashlib.sha256).hexdigest()


class CampusGuard:
    def __init__(self, profile):
        self.profile = dict(profile)
        self.stop_event = threading.Event()
        self.thread = None
        self.result = None
        self.persistent = False
        self.failure_reason = None

    @staticmethod
    def supports(profile, allow_legacy_http=False):
        if not matching.profile_has_credentials(profile) or matching.profile_is_wifi(profile):
            return False
        try:
            url = urlsplit(profile.get("auth_url") or "")
            return bool(
                (url.scheme == "https" or (allow_legacy_http and url.scheme == "http")) and url.hostname and url.username is None
                and (profile.get("ssid") or profile.get("gateway"))
            )
        except ValueError:
            return False

    def fingerprint(self):
        ssid = netinfo.get_ssid() if self.profile.get("ssid") else None
        gateway = netinfo.get_gateway()
        if not gateway or any(
            expected and expected != value
            for expected, value in (
                (self.profile.get("ssid"), ssid),
                (self.profile.get("gateway"), gateway),
            )
        ):
            return None
        return (ssid, gateway)

    def start(self, fingerprint, publish, *, persistent=True):
        self.persistent = persistent
        self.stop_event.clear()
        self.result = None
        self.failure_reason = None
        self.thread = threading.Thread(target=self.run, args=(fingerprint, publish), daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def run(self, fingerprint, publish):
        failures = 0
        while not self.stop_event.is_set():
            try:
                self.result = self.check_and_recover(fingerprint)
            except Exception:
                self.result = "unknown"
            publish(self.result)
            if not self.persistent or self.failure_reason in {'credential_error', 'interactive_required', 'session_conflict'}:
                self.stop_event.set()
                break
            failures = 0 if self.result == 'normal' else failures + 1
            delay = 60 if self.result == 'normal' else (600 if failures >= 4 else 15 * 2 ** (failures - 1))
            if failures >= 4:
                failures = 0
            if self.stop_event.wait(delay):
                break

    def check_and_recover(self, fingerprint):
        url = self.profile["auth_url"]
        if self.fingerprint() != fingerprint or not auth.auth_reachable(url, debounce=False):
            return "unknown"
        if not auth.check_auth(url):
            if self.stop_event.is_set() or self.fingerprint() != fingerprint:
                return "unknown"
            outcome = auth.try_login(self.profile, detail=True)
            if outcome in {'credential_error', 'interactive_required', 'session_conflict'}:
                self.failure_reason = outcome
                return 'abnormal'
        if self.stop_event.is_set() or self.fingerprint() != fingerprint:
            return "unknown"
        return "normal" if auth.check_auth(url) and auth.check_internet() else "abnormal"


def load_guard(*, allow_legacy_http=False):
    """Opt-in via trusted startup configuration, using the legacy secret store."""
    from core import config

    settings = config.load_config()
    active = settings.get("active_profile")
    profile = next((p for p in matching.profiles_snapshot(settings) if p.get("name") == active), None)
    return CampusGuard(profile) if CampusGuard.supports(profile, allow_legacy_http) else None
