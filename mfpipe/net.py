import time
import logging
import requests

log = logging.getLogger("mfpipe")
UA = {"User-Agent": "Mozilla/5.0 (mf-screener personal data pipeline)"}


def get(url: str, timeout: int = 120, retries: int = 3, stream: bool = False) -> requests.Response:
    """GET with retries and a back-off. Raises the last error if every attempt fails."""
    last = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, headers=UA, timeout=timeout, stream=stream)
            r.raise_for_status()
            return r
        except Exception as e:  # network errors, HTTP errors
            last = e
            log.warning("GET %s failed (attempt %d/%d): %s", url, attempt, retries, e)
            time.sleep(min(30, 5 * attempt))
    raise last


def download(url: str, path, timeout: int = 900) -> None:
    with get(url, timeout=timeout, stream=True) as r, open(path, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
