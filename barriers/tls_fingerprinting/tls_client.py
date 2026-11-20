from curl_cffi import requests

DEFAULT_IMPERSONATE = "chrome131"


def create_layer2_session(impersonate: str = DEFAULT_IMPERSONATE) -> requests.Session:
    """Create a session that spoofs browser TLS (JA3/JA4) and HTTP/2 framing."""
    session = requests.Session(impersonate=impersonate)
    session.headers.update({
        "Accept-Language": "en-US,en;q=0.9",
    })
    return session


def fetch_layer2(
    url: str,
    impersonate: str = DEFAULT_IMPERSONATE,
    proxies: dict[str, str] | None = None,
    timeout: float = 15.0,
):
    """Send an HTTP/2 + TLS-impersonated request using curl_cffi."""
    with create_layer2_session(impersonate=impersonate) as session:
        return session.get(
            url,
            proxies=proxies,
            timeout=timeout,
        )


if __name__ == "__main__":
    resp = fetch_layer2("https://tls.peet.ws/api/all")
    if resp and resp.status_code == 200:
        payload = resp.json()
        print("Status:", resp.status_code)
        print("JA3:", payload.get("tls", {}).get("ja3"))
        print("HTTP/2 Akamai hash:", payload.get("http2", {}).get("akamai_hash"))
        print("HTTP version:", resp.http_version)

        print("HTTP/2 info:", payload.get("http2"))