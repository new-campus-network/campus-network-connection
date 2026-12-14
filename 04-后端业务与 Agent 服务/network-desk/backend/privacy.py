"""Local redaction before any report or model boundary."""

import re
import ipaddress
from urllib.parse import urlsplit


def redact(text):
    text = re.sub(r'(?im)^(authorization|cookie|set-cookie)\s*:.*$', '[REDACTED HEADER]', str(text))
    text = re.sub(r'(?i)\b(?:sk-[a-z0-9_-]{8,}|gh[pousr]_[a-z0-9_]{8,})\b', '[REDACTED]', str(text))
    text = re.sub(r'(?i)(password|passwd|upass|token|secret|api[_ -]?key|pairing_code|配对码|username|user_account|账号|学号|密码|密钥)\s*[=:：]\s*[^\s,;，；]+',
                  lambda match: match[1] + '=[REDACTED]', text)
    text = re.sub(r'\b(?:\d{1,3}\.){3}\d{1,3}\b', '[IP]', text)
    text = re.sub(r'(?i)\b(?:[a-f0-9]{2}[:-]){5}[a-f0-9]{2}\b', '[MAC]', text)
    def clean_ipv6(match):
        try:
            return '[IP]' if ipaddress.ip_address(match[0]).version == 6 else match[0]
        except ValueError:
            return match[0]
    text = re.sub(r'(?i)\b(?:[a-f0-9]{1,4}:){2,}[a-f0-9:]+\b', clean_ipv6, text)
    def clean_url(match):
        try:
            parsed = urlsplit(match[0])
            return parsed.scheme + '://' + (parsed.hostname or '[HOST]') + parsed.path
        except ValueError:
            return '[URL]'
    return re.sub(r'https?://[^\s<>]+', clean_url, text)


def redact_value(value):
    """Redact leaves while preserving contract containers and reason enums."""
    if isinstance(value, dict):
        result={}
        for key,item in value.items():
            sensitive=bool(re.search(r'(?i)password|secret|token|api.?key|pairing_code|username|ssid|gateway|auth_url',key))
            if sensitive and isinstance(item,str):result[key]='[REDACTED]'
            elif sensitive and isinstance(item,dict) and set(item)=={'value','reason'}:
                result[key]={'value':'[REDACTED]' if isinstance(item['value'],str) else item['value'], 'reason':item['reason']}
            else:result[key]=redact_value(item)
        return result
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    return redact(value) if isinstance(value, str) else value
