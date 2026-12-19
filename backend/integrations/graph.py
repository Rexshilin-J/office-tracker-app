"""Tiny client for Meta's Graph API (standard library only - no extra package)."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

GRAPH_VERSION = os.getenv('META_GRAPH_VERSION', 'v27.0')


class GraphError(Exception):
    def __init__(self, message, status=0, retryable=False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


def graph_request(method, path, *, token, params=None, json_body=None, timeout=12):
    url = f'https://graph.facebook.com/{GRAPH_VERSION}/{path.lstrip("/")}'
    if params:
        url += '?' + urllib.parse.urlencode(params)
    data = json.dumps(json_body).encode() if json_body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Authorization', f'Bearer {token}')
    req.add_header('Accept', 'application/json')
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https host
            return json.loads(resp.read().decode() or '{}')
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get('error', {}).get('message', '')
        except Exception:  # noqa: BLE001
            msg = ''
        raise GraphError(msg or f'Meta replied HTTP {e.code}', status=e.code,
                         retryable=e.code >= 500 or e.code == 429)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise GraphError(f'Could not reach Meta ({e}).', retryable=True)
