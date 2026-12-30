import socket
import ssl
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address, ip_network
from tempfile import SpooledTemporaryFile
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit

from app.audio import MAX_FILE_BYTES, AudioLimit


class AudioDownloadError(ValueError):
    pass


_PRIVATE_NETWORKS = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))
_REDIRECTS = {301, 302, 303, 307, 308}
_DOWNLOAD_SECONDS = 30
_MAX_URL_LENGTH = 8192


def _normalized_host(host: str) -> str:
    return host.rstrip(".").encode("idna").decode("ascii").lower()


def _allowed_address(address: str, trusted_host: bool) -> bool:
    ip = ip_address(address)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.is_loopback:
        return trusted_host
    if ip.is_multicast or ip.is_link_local or ip.is_unspecified or ip.is_reserved:
        return False
    if ip.is_global:
        return True
    return trusted_host and any(ip in network for network in _PRIVATE_NETWORKS)


def _connect(host: str, port: int, trusted_host: bool, deadline: float) -> socket.socket:
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    last_error: OSError | None = None
    for family, kind, protocol, _, address in addresses:
        if not _allowed_address(address[0], trusted_host):
            continue
        timeout = min(10, deadline - monotonic())
        if timeout <= 0:
            raise TimeoutError
        connection = socket.socket(family, kind, protocol)
        try:
            # Connect to the address already checked above without resolving the hostname again.
            connection.settimeout(timeout)
            connection.connect(address)
            return connection
        except OSError as error:
            connection.close()
            last_error = error
    if last_error is not None:
        raise last_error
    raise AudioDownloadError("音频链接指向未授权的网络地址。")


@contextmanager
def open_audio_url(source: str, trusted_hosts: list[str]):
    deadline = monotonic() + _DOWNLOAD_SECONDS
    trusted = {_normalized_host(host) for host in trusted_hosts}
    with SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b") as audio:
        for _ in range(6):
            try:
                if len(source) > _MAX_URL_LENGTH or any(ord(char) < 32 for char in source):
                    raise ValueError
                url = urlsplit(source)
                if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
                    raise ValueError
                host = _normalized_host(url.hostname)
                explicit_port = url.port
                port = explicit_port if explicit_port is not None else (443 if url.scheme == "https" else 80)
                if not host or not port or any(char in host for char in "\\%"):
                    raise ValueError
                authority = f"[{host}]" if ":" in host else host
                if explicit_port is not None:
                    authority = f"{authority}:{port}"
                target = quote(url.path or "/", safe="/%:@!$&'()*+,;=")
                if url.query:
                    target += "?" + quote(url.query, safe="/?%:@!$&'()*+,;=")
            except ValueError as error:
                raise AudioDownloadError("请提供有效的 HTTP 或 HTTPS 音频链接。") from error

            try:
                with closing(HTTPConnection(host, port)) as connection:
                    connection.sock = _connect(host, port, host in trusted, deadline)
                    if url.scheme == "https":
                        connection.sock = ssl.create_default_context().wrap_socket(connection.sock, server_hostname=host)
                    connection.request("GET", target, headers={"Host": authority})
                    with connection.getresponse() as response:
                        location = response.getheader("Location")
                        if response.status in _REDIRECTS and location:
                            source = urljoin(source, location)
                            continue
                        if not 200 <= response.status < 300:
                            raise AudioDownloadError(f"音频链接返回 HTTP {response.status}。")
                        if response.length is not None and response.length > MAX_FILE_BYTES:
                            raise AudioLimit("文件不能超过 25 MiB。")
                        remaining = MAX_FILE_BYTES
                        while True:
                            if monotonic() >= deadline:
                                raise TimeoutError
                            block = response.read1(min(64 * 1024, remaining + 1))
                            if not block:
                                if response.length:
                                    raise AudioDownloadError("音频下载未完成。")
                                break
                            remaining -= len(block)
                            if remaining < 0:
                                raise AudioLimit("文件不能超过 25 MiB。")
                            audio.write(block)
            except TimeoutError as error:
                raise AudioDownloadError("下载音频超时。") from error
            except (OSError, HTTPException) as error:
                raise AudioDownloadError("无法下载链接中的音频。") from error

            audio.seek(0)
            yield audio
            return
        raise AudioDownloadError("音频链接重定向次数过多。")
