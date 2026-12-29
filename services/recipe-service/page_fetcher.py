"""Downloads a web page from an address that a user typed.

The server opens the link, so without care a user could make it open addresses that only
the server can reach, such as http://rabbitmq:15672 (server-side request forgery, SSRF).
Protection, repeated for every redirect:
  1. Only http and https, on their standard ports.
  2. The host name is looked up ONCE, and every address it has must be a public one.
  3. We connect to exactly the address that was checked. A second lookup could give another
     answer (DNS rebinding)."""
import ipaddress
import socket
import threading
import time
from urllib.parse import urljoin, urlsplit

import certifi
import urllib3

MAX_REDIRECTS = 5
MAX_BYTES = 3 * 1024 * 1024
MAX_SECONDS = 15                 # for the whole download
SOCKET_TIMEOUT = 5               # for one network operation
PORTS = {"http": 80, "https": 443}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; GroceryListRecipeImport/1.0)",
    "Accept": "text/html",
    "Accept-Encoding": "identity",   # no compression, so a small answer cannot unpack to a huge one
}

# At most this many downloads at once, so slow websites cannot use up all our threads
_slots = threading.BoundedSemaphore(3)


class FetchError(Exception):
    """The message is shown to the user."""


def _public_address(host, port):
    """Look up a host name and return one address, or raise if any of them is not public.
    IPv4 only: IPv6 has several ways to write an internal IPv4 address."""
    try:
        found = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise FetchError("Could not find that website") from None
    addresses = [ipaddress.ip_address(entry[4][0]) for entry in found]
    if not addresses or any(not a.is_global or a.is_multicast for a in addresses):
        raise FetchError("That address is not allowed")
    return str(addresses[0])


def _open(url, deadline):
    """Send one GET request, without following redirects."""
    try:
        parts = urlsplit(url)
        scheme, port = parts.scheme, parts.port
        host = (parts.hostname or "").encode("idna").decode()     # köket.se -> xn--kket-5qa.se
    except ValueError:
        raise FetchError("The link is not valid") from None
    if scheme not in PORTS or not host or parts.username is not None:
        raise FetchError("The link is not valid")
    if port not in (None, PORTS[scheme]):
        raise FetchError("That address is not allowed")

    address = _public_address(host, PORTS[scheme])
    options = {"port": PORTS[scheme], "timeout": SOCKET_TIMEOUT, "retries": False}
    if scheme == "https":
        # Connect to the checked address, but verify the certificate for the real host name
        pool = urllib3.HTTPSConnectionPool(
            address, server_hostname=host, assert_hostname=host, ca_certs=certifi.where(), **options)
    else:
        pool = urllib3.HTTPConnectionPool(address, **options)
    if time.monotonic() > deadline:
        raise FetchError("The website took too long to answer")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return pool.request("GET", path, headers={**HEADERS, "Host": host},
                        redirect=False, preload_content=False)


def _read_page(response, deadline):
    if response.status != 200:
        raise FetchError(f"The website refused the request (status {response.status})")
    content_type = response.headers.get("Content-Type", "").lower()
    if "html" not in content_type:
        raise FetchError("The link does not lead to a web page")
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise FetchError("The website answered in a format that cannot be read")

    body = bytearray()
    while chunk := response.read1(65536):
        body += chunk
        if len(body) > MAX_BYTES:
            raise FetchError("The page is too large")
        if time.monotonic() > deadline:
            raise FetchError("The website took too long to answer")

    charset = "utf-8"
    if "charset=" in content_type:
        charset = content_type.split("charset=")[1].split(";")[0].strip(" \"'")
    try:
        return body.decode(charset, errors="replace")
    except LookupError:            # a charset that Python does not know
        return body.decode("utf-8", errors="replace")


def fetch_page(url):
    """Return the page as text. Raises FetchError."""
    if not _slots.acquire(blocking=False):
        raise FetchError("Too many imports at the moment, try again soon")
    try:
        deadline = time.monotonic() + MAX_SECONDS
        for _ in range(MAX_REDIRECTS + 1):
            response = _open(url, deadline)
            try:
                location = response.headers.get("Location")
                if response.status not in (301, 302, 303, 307, 308) or not location:
                    return _read_page(response, deadline)
                url = urljoin(url, location)
            finally:
                response.close()
        raise FetchError("The link redirects too many times")
    except (urllib3.exceptions.HTTPError, OSError, ValueError):
        raise FetchError("Could not download the page") from None
    finally:
        _slots.release()
