#!/usr/bin/env python3
"""Signs a small test IPA's paperwork with prepare.py against a stand-in for Apple's API, and checks that
nothing private reaches the (public) log, that packages are current and that actions are pinned.
Run: python3 -m venv v && v/bin/pip install --require-hashes -r scripts/requirements.txt && v/bin/python tests/test_security.py"""
import base64, datetime, glob, http.server, json, os, plistlib, re, subprocess, sys, tempfile, threading, unittest, zipfile
from importlib.metadata import version
import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

ROOT = os.environ.get("ROOT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
UDIDS = ["00008140-0A1B2C3D4E5F6071", "00008150-00FFEEDDCCBBAA99"]
KEY = ec.generate_private_key(ec.SECP256R1())
P8 = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
CA = ec.generate_private_key(ec.SECP256R1())


class Apple(http.server.BaseHTTPRequestHandler):
    tokens = []
    def log_message(self, *a): pass
    def reply(self, data):
        body = json.dumps({"data": data}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def auth(self):
        Apple.tokens.append(jwt.decode(self.headers["Authorization"][7:], KEY.public_key(), algorithms=["ES256"], audience="appstoreconnect-v1"))
    def do_GET(self): self.auth(); self.reply([])
    def do_POST(self):
        self.auth()
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["data"]
        a = dict(d["attributes"])
        if d["type"] == "certificates":
            csr = x509.load_pem_x509_csr(a["csrContent"].encode()); now = datetime.datetime.now(datetime.timezone.utc)
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test"), x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "TEAM123456")])
            cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(csr.public_key()).serial_number(7)
                    .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=300)).sign(CA, hashes.SHA256()))
            a["certificateContent"] = base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()
        if d["type"] == "profiles": a["profileContent"] = base64.b64encode(b"profile").decode()
        self.reply({"id": "x1", "type": d["type"], "attributes": a})


def run(udids, name="Test App", ext_id="com.test.app.widget"):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Apple)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(f"{tmp}/a.ipa", "w") as z:
            z.writestr("Payload/T.app/Info.plist", plistlib.dumps({"CFBundleIdentifier": "com.test.app", "CFBundleName": name}))
            z.writestr("Payload/T.app/PlugIns/W.appex/Info.plist", plistlib.dumps({"CFBundleIdentifier": ext_id}))
        env = dict(os.environ, ASC_API_BASE=f"http://127.0.0.1:{server.server_port}", ASC_KEY_ID="K", ASC_ISSUER_ID="I", ASC_PRIVATE_KEY=P8, DEVICE_UDID=udids)
        p = subprocess.run([sys.executable, f"{ROOT}/scripts/prepare.py", f"{tmp}/a.ipa", f"{tmp}/state.bin", f"{tmp}/out"], env=env, capture_output=True, text=True)
        files = sorted(os.path.relpath(f, tmp) for f in glob.glob(f"{tmp}/**", recursive=True) if os.path.isfile(f))
    server.shutdown(); server.server_close()
    return p.returncode, p.stdout + p.stderr, files


def shown(log):  # what a reader sees: add-mask lines are taken by the runner, not printed
    return "\n".join(l for l in log.splitlines() if not l.startswith("::add-mask::"))


class Security(unittest.TestCase):
    def test_signing_still_works(self):
        code, log, files = run(",".join(UDIDS))
        self.assertEqual(code, 0, log)
        self.assertIn("out/key.pem", files); self.assertEqual(sum(f.endswith(".mobileprovision") for f in files), 2)
        self.assertTrue(Apple.tokens)
    def test_device_ids_stay_out_of_the_log(self):
        _, log, _ = run(",".join(UDIDS))
        for u in UDIDS: self.assertNotIn(u, shown(log))
        _, log, _ = run(UDIDS[0] + ",00008150-NOT-RIGHT-12345678")
        self.assertNotIn("NOT-RIGHT", shown(log)); self.assertNotIn(UDIDS[0], shown(log))
    def test_an_ipa_cannot_write_log_commands(self):
        _, log, _ = run(UDIDS[0], name="Nice\n::error::fake")
        self.assertFalse([l for l in log.splitlines() if l.startswith("::error::fake")])
    def test_extension_id_is_checked(self):
        code, _, files = run(UDIDS[0], ext_id="com.test.app/../../../evil")
        self.assertNotEqual(code, 0); self.assertFalse([f for f in files if "evil" in f])
    def test_packages(self):
        v = lambda n: tuple(int(x) for x in version(n).split(".")[:3])
        self.assertGreaterEqual(v("pyjwt"), (2, 15, 0)); self.assertGreaterEqual(v("cryptography"), (50, 0, 0))
        w = open(f"{ROOT}/.github/workflows/sign-ipa.yml").read()
        self.assertIn("--require-hashes -r scripts/requirements.txt", w); self.assertNotRegex(w, r"pip install[^\n]*==")
    def test_actions_are_pinned(self):
        for f in glob.glob(f"{ROOT}/.github/workflows/*.yml"):
            for u in re.findall(r"uses:\s*(\S+)", open(f).read()): self.assertRegex(u, r"@[0-9a-f]{40}$", os.path.basename(f))


if __name__ == "__main__":
    unittest.main(warnings="ignore")
