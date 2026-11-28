#!/usr/bin/env python3
"""
Kira AI Chat Test Module
Simple test for chat functionality
"""

import sys
import json
import base64
import requests

if len(sys.argv) < 2:
    print("Usage: python kira_test.py <api_key> [model] [--prompt text]")
    sys.exit(1)

API_KEY = sys.argv[1]
BASE = "https://kiraai.vn/api/v1"

# Default model
model = "deepseek-v4-flash-sale"
prompt = "Hello"

# Parse arguments
messages = None
i = 2
while i < len(sys.argv):
    if sys.argv[i] == "--prompt" and i + 1 < len(sys.argv):
        prompt = sys.argv[i + 1]
        i += 2
    elif sys.argv[i] == "--messages" and i + 1 < len(sys.argv):
        messages = json.loads(sys.argv[i + 1])
        i += 2
    else:
        model = sys.argv[i]
        i += 1

# Use provided messages or default to prompt
if messages is None:
    messages = [{"role": "user", "content": prompt}]

r = requests.post(
    f"{BASE}/chat/completions",
    headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
    json={
        "model": model,
        "messages": messages,
    },
    timeout=120,
)

if r.status_code == 200:
    data = r.json()
    if "choices" in data:
        print(data["choices"][0]["message"]["content"])
    else:
        print(json.dumps(data))
else:
    error_data = r.json() if r.text else {"error": "Unknown error"}
    print(json.dumps(error_data), file=sys.stderr)
    sys.exit(1)