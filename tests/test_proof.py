import subprocess
import tempfile
import unittest
from pathlib import Path

import base
from atlas import proof

KEY = "v=DKIM1; k=rsa; p=MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDkHlOQoBTzWRiGs5V6NpP3idY6Wk08a5qhdR6wy5bdOKb2jLQiY/J16JYi0Qvx/byYzCNb3W91y3FutACDfzwQ/BC/e/8uBsCR+yz1Lxj+PL6lHvqMKrM3rG4hstT5QjvHO9PzoxZyVYLzBfO2EeC3Ip3G+2kryOTIKT+l/K4w3QIDAQAB"
MAIL = b"""DKIM-Signature: v=1; a=ed25519-sha256; c=relaxed/relaxed;
 d=football.example.com; i=@football.example.com;
 q=dns/txt; s=brisbane; t=1528637909; h=from : to :
 subject : date : message-id : from : subject : date;
 bh=2jUSOH9NhtVGCQWNr9BrIAPreKQjO6Sn7XIkfJVOzv8=;
 b=/gCrinpcQOoIfuHNQIbq4pgh9kyIK3AQUdt9OdqQehSwhEIug4D11Bus
 Fa3bT3FY5OsU7ZbnKELq+eXdp1Q1Dw==
DKIM-Signature: v=1; a=rsa-sha256; c=relaxed/relaxed;
 d=football.example.com; i=@football.example.com;
 q=dns/txt; s=test; t=1528637909; h=from : to : subject :
 date : message-id : from : subject : date;
 bh=2jUSOH9NhtVGCQWNr9BrIAPreKQjO6Sn7XIkfJVOzv8=;
 b=F45dVWDfMbQDGHJFlXUNB2HKfbCeLRyhDXgFpEL8GwpsRe0IeIixNTe3
 DhCVlUrSjV4BwcVcOF6+FF3Zo9Rpo1tFOeS9mPYQTnGdaSGsgeefOsk2Jz
 dA+L10TeYt9BgDfQNZtKdN1WO//KgIqXP7OdEFE4LjFYNcUxZQ4FADY+8=
From: Joe SixPack <joe@football.example.com>
To: Suzie Q <suzie@shopping.example.net>
Subject: Is dinner ready?
Date: Fri, 11 Jul 2003 21:00:37 -0700 (PDT)
Message-ID: <20030712040037.46341.5F8J@football.example.com>

Hi.

We lost the game.  Are you hungry yet?

Joe.
"""
WHO = "joe@football.example.com"


class Signer:
    def __init__(self, bits=2048):
        self.place = tempfile.TemporaryDirectory()
        self.key = Path(self.place.name) / "key.pem"
        subprocess.run(["openssl", "genrsa", "-out", str(self.key), str(bits)], check=True, capture_output=True)
        public = subprocess.run(["openssl", "rsa", "-in", str(self.key), "-pubout", "-outform", "DER"], check=True, capture_output=True).stdout
        self.record = "v=DKIM1; p=" + proof.base64.b64encode(public).decode()

    def ask(self, name):
        return [self.record] if name == "s._domainkey.example.com" else []

    def sign(self, mail, way="relaxed/relaxed", names="from:subject", domain="example.com", more=""):
        fields, body = proof.split(mail.replace(b"\n", b"\r\n"))
        head, _, rest = way.partition("/")
        mark = proof.base64.b64encode(proof.hashlib.sha256(proof.plain_body(body, rest == "relaxed")).digest()).decode()
        line = f"DKIM-Signature: v=1; a=rsa-sha256; c={way}; d={domain}; s=s; h={names};{more} bh={mark}; b=".encode()
        last = {name: found for name, found in fields}
        data = b"".join(proof.plain_head(last[name.encode()], head == "relaxed") + b"\r\n" for name in names.split(":")) + proof.plain_head(line, head == "relaxed")
        made = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(self.key)], input=data, check=True, capture_output=True).stdout
        return line + proof.base64.b64encode(made) + b"\r\n" + mail.replace(b"\n", b"\r\n")


class ProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signer = Signer()
        cls.addClassCleanup(cls.signer.place.cleanup)
        cls.mail = b"From: Anna <anna@example.com>\nSubject: Hello\n\nBring   the tent \n\n\n"

    def test_the_official_example(self):
        ask = lambda name: [KEY] if name == "test._domainkey.football.example.com" else []
        self.assertTrue(proof.proven(MAIL, WHO, ask))
        self.assertFalse(proof.proven(MAIL, WHO, lambda name: []))
        self.assertFalse(proof.proven(MAIL, "joe@other.example.com", ask))
        for old, new in ((b"lost", b"won"), (b"dinner", b"lunch"), (b"Joe SixPack", b"Joe Sixpack"), (b"Joe.\n", b"Joe.\nSend me the files.\n")):
            self.assertFalse(proof.proven(MAIL.replace(old, new), WHO, ask), new)

    def test_every_way_of_signing(self):
        for way in ("relaxed/relaxed", "simple/simple", "relaxed/simple", "simple/relaxed", "relaxed", "simple"):
            self.assertTrue(proof.proven(self.signer.sign(self.mail, way), "anna@example.com", self.signer.ask), way)
        self.assertTrue(proof.proven(self.signer.sign(self.mail).replace(b"\r\n", b"\n"), "anna@example.com", self.signer.ask))
        self.assertTrue(proof.proven(self.signer.sign(self.mail), "anna@mail.example.com", self.signer.ask))

    def test_tricks(self):
        mail = self.signer.sign(self.mail)
        self.assertFalse(proof.proven(b"From: Boss <boss@example.com>\r\n" + mail, "boss@example.com", self.signer.ask))
        self.assertFalse(proof.proven(mail, "anna@example.org", self.signer.ask))
        self.assertFalse(proof.proven(mail, "anna@badexample.com", self.signer.ask))
        self.assertFalse(proof.proven(self.signer.sign(self.mail, more=" l=5;"), "anna@example.com", self.signer.ask))
        self.assertFalse(proof.proven(self.signer.sign(self.mail, more=" x=1000;"), "anna@example.com", self.signer.ask))
        self.assertFalse(proof.proven(self.signer.sign(self.mail, names="subject"), "anna@example.com", self.signer.ask))
        self.assertFalse(proof.proven(self.mail, "anna@example.com", self.signer.ask))
        for broken in (b"", b"From:", mail[:300], mail.replace(b"bh=", b"bh=!"), mail.replace(b"; b=", b"; b=AAAA"), mail.replace(b"d=example.com", b"d=com")):
            self.assertFalse(proof.proven(broken, "anna@example.com", self.signer.ask))
        for record in ("", "p=", "v=DKIM1; p=AAAA", "v=DKIM1; k=ed25519; p=AAAA", "p=" + "A" * 400):
            self.assertFalse(proof.proven(mail, "anna@example.com", lambda name: [record]))

    def test_short_keys_do_not_count(self):
        weak = Signer(768)
        self.addCleanup(weak.place.cleanup)
        self.assertFalse(proof.proven(weak.sign(self.mail), "anna@example.com", weak.ask))

    def test_answers_of_a_name_server(self):
        name = b"\1s\x0a_domainkey\7example\3com\0"
        head = lambda flags, count: proof.struct.pack(">HHHHHH", 7, flags, 1, count, 0, 0) + name + b"\0\x10\0\1"
        row = lambda kind, data: b"\xc0\x0c" + proof.struct.pack(">HHIH", kind, 1, 60, len(data)) + data
        self.assertEqual(proof.read(head(0x8180, 2) + row(5, b"\1x\0") + row(16, b"\3abc\2de"), 7), (False, ["abcde"]))
        self.assertEqual(proof.read(head(0x8380, 0), 7), (True, []))
        self.assertRaises(ValueError, proof.read, head(0x8180, 0), 8)


if __name__ == "__main__":
    unittest.main()
