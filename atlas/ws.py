import base64
import hashlib
import os
import socket
import ssl
import struct
import threading
import urllib.parse


class Closed(ConnectionError):
    pass


class WebSocket:
    def __init__(self, url, timeout=30, headers=None):
        parts = urllib.parse.urlsplit(url)
        secure = parts.scheme == "wss"
        port = parts.port or (443 if secure else 80)
        raw = socket.create_connection((parts.hostname, port), timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=parts.hostname) if secure else raw
        self.lock = threading.Lock()
        self.buffer = b""
        key = base64.b64encode(os.urandom(16)).decode()
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        host = parts.hostname if port in (80, 443) else f"{parts.hostname}:{port}"
        lines = [f"GET {path} HTTP/1.1", f"Host: {host}", "Upgrade: websocket", "Connection: Upgrade", f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
        lines += [f"{name}: {value}" for name, value in (headers or {}).items()]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        while b"\r\n\r\n" not in self.buffer:
            block = self.sock.recv(4096)
            if not block:
                raise Closed("No answer")
            self.buffer += block
        head, self.buffer = self.buffer.split(b"\r\n\r\n", 1)
        expected = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if b" 101 " not in head.split(b"\r\n", 1)[0] or expected not in head:
            raise Closed("The server refused the connection")

    def settimeout(self, seconds):
        self.sock.settimeout(seconds)

    def _take(self, size):
        while len(self.buffer) < size:
            block = self.sock.recv(65536)
            if not block:
                raise Closed("Connection closed")
            self.buffer += block
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data

    def _frame(self, code, data):
        mask = os.urandom(4)
        size = len(data)
        head = bytes([0x80 | code])
        if size < 126:
            head += bytes([0x80 | size])
        elif size < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", size)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", size)
        repeated = mask * (size // 4 + 1)
        body = (int.from_bytes(data, "big") ^ int.from_bytes(repeated[:size], "big")).to_bytes(size, "big") if size else b""
        with self.lock:
            self.sock.sendall(head + mask + body)

    def send(self, text):
        self._frame(*((2, text) if isinstance(text, bytes) else (1, text.encode())))

    def receive(self):
        message, kind = b"", 1
        while True:
            first, second = self._peek_head()
            patience = self.sock.gettimeout()
            self.sock.settimeout(60)
            size = second & 127
            if size == 126:
                size = struct.unpack(">H", self._take(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._take(8))[0]
            mask = self._take(4) if second & 128 else b""
            data = self._take(size)
            self.sock.settimeout(patience)
            if mask:
                data = bytes(byte ^ mask[place % 4] for place, byte in enumerate(data))
            code = first & 15
            if code == 8:
                raise Closed(f"Closed {struct.unpack('>H', data[:2])[0] if len(data) >= 2 else ''}")
            if code == 9:
                self._frame(10, data)
                continue
            if code == 10:
                continue
            if code in (1, 2):
                kind, message = code, data
            else:
                message += data
            if first & 128:
                return message.decode("utf-8", "replace") if kind == 1 else message

    def _peek_head(self):
        while len(self.buffer) < 2:
            block = self.sock.recv(65536)
            if not block:
                raise Closed("Connection closed")
            self.buffer += block
        head, self.buffer = self.buffer[:2], self.buffer[2:]
        return head[0], head[1]

    def close(self):
        try:
            self._frame(8, struct.pack(">H", 1000))
        except OSError:
            pass
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
