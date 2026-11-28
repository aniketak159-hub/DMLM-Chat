import sys
import base64
import requests

API_KEY = sys.argv[1]
BASE = "https://kiraai.vn/api/v1"

prompt = sys.argv[2] if len(sys.argv) > 2 else "A cinematic scene at sunset"
model = sys.argv[3] if len(sys.argv) > 3 else "kira-3.0-image"
aspect = sys.argv[4] if len(sys.argv) > 4 else "16:9"

r = requests.post(
    f"{BASE}/images/generations",
    headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
    json={"prompt": prompt, "model": model, "aspect_ratio": aspect},
    timeout=120,
)
print("status:", r.status_code)
data = r.json()

if "data" in data:
    img = data["data"][0]
    b64 = img.get("b64_json") or img.get("url")
    mime = img.get("mime_type", "image/png")
    ext = "png" if "png" in mime else "jpg"
    raw = base64.b64decode(b64.split(",", 1)[-1]) if "," in b64 else base64.b64decode(b64)
    name = f"output.{ext}"
    with open(name, "wb") as f:
        f.write(raw)
    print("saved:", name)
else:
    print(data)