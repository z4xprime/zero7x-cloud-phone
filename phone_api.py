import io, json, os, re, subprocess, sys, time, urllib.parse, xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PIL import Image

BIND = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8080

def adb(*args, binary=False):
    r = subprocess.run(["adb", *args], capture_output=True)
    return r.stdout if binary else r.stdout.decode("utf-8", "ignore").strip()

def get_ui():
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    xml_data = adb("shell", "cat", "/sdcard/ui.xml")
    items = []
    if "<hierarchy" not in xml_data:
        return items
    root = ET.fromstring(xml_data[xml_data.find("<hierarchy"):])
    for n in root.iter("node"):
        t, d, rid = n.attrib.get("text", ""), n.attrib.get("content-desc", ""), n.attrib.get("resource-id", "")
        b = n.attrib.get("bounds", "")
        m = re.findall(r"\d+", b)
        if (t or d or n.attrib.get("clickable") == "true") and len(m) == 4:
            x1, y1, x2, y2 = map(int, m)
            items.append({"text": t, "desc": d, "id": rid.split("/")[-1], "x": (x1+x2)//2, "y": (y1+y2)//2, "clickable": n.attrib.get("clickable") == "true"})
    return items

class H(BaseHTTPRequestHandler):
    def send_j(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        if u.path == "/ui":
            return self.send_j({"elements": get_ui()})
        if u.path == "/screenshot":
            raw = adb("exec-out", "screencap", "-p", binary=True)
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            w = int(q.get("w", [540])[0]); qual = int(q.get("q", [60])[0])
            img.thumbnail((w, w * 3))
            buf = io.BytesIO(); img.save(buf, "JPEG", quality=qual)
            self.send_response(200); self.send_header("Content-Type", "image/jpeg"); self.end_headers(); self.wfile.write(buf.getvalue()); return
        if u.path == "/download":
            p = q.get("path", [""])[0]
            adb("pull", p, "/tmp/dl_file")
            data = open("/tmp/dl_file", "rb").read() if os.path.exists("/tmp/dl_file") else b""
            self.send_response(200); self.send_header("Content-Type", "application/octet-stream"); self.end_headers(); self.wfile.write(data); return
        self.send_j({"status": "ok", "endpoints": ["/ui", "/screenshot", "/action", "/launch", "/wait_text", "/install_apk", "/upload", "/download", "/reboot"]})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        n = int(self.headers.get("Content-Length", 0)); body = self.rfile.read(n)
        if u.path == "/install_apk":
            open("/tmp/app.apk", "wb").write(body)
            return self.send_j({"out": adb("install", "-r", "/tmp/app.apk")})
        if u.path == "/upload":
            p = q.get("path", ["/sdcard/Download/file.bin"])[0]
            open("/tmp/up_file", "wb").write(body)
            return self.send_j({"out": adb("push", "/tmp/up_file", p)})
        data = json.loads(body or b"{}")
        if u.path == "/action":
            t = data.get("type")
            if t == "tap": adb("shell", "input", "tap", str(data["x"]), str(data["y"]))
            elif t == "tap_text":
                target = data["text"].lower()
                for el in get_ui():
                    if target in el["text"].lower() or target in el["desc"].lower():
                        adb("shell", "input", "tap", str(el["x"]), str(el["y"]))
                        return self.send_j({"tapped": el})
                return self.send_j({"error": "not_found"}, 404)
            elif t == "swipe": adb("shell", "input", "swipe", str(data["x1"]), str(data["y1"]), str(data["x2"]), str(data["y2"]), str(data.get("ms", 300)))
            elif t == "type": adb("shell", "input", "text", data["text"].replace(" ", "%s"))
            elif t == "key": adb("shell", "input", "keyevent", str(data["code"]))
            return self.send_j({"ok": True})
        if u.path == "/launch":
            return self.send_j({"out": adb("shell", "monkey", "-p", data["package"], "-c", "android.intent.category.LAUNCHER", "1")})
        if u.path == "/wait_text":
            target, end = data["text"].lower(), time.time() + int(data.get("timeout", 15))
            while time.time() < end:
                for el in get_ui():
                    if target in el["text"].lower() or target in el["desc"].lower():
                        return self.send_j({"found": True, "element": el})
                time.sleep(1)
            return self.send_j({"found": False}, 408)
        if u.path == "/reboot":
            adb("reboot"); return self.send_j({"ok": True})
        self.send_j({"error": "unknown"}, 404)

ThreadingHTTPServer((BIND, PORT), H).serve_forever()
