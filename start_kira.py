#!/usr/bin/env python3
"""
Kira AI Launcher - Starts the server and opens browser
Double-click this file to run!
"""
import os
import sys
import time
import webbrowser
import subprocess
import threading

# Change to project directory
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJECT_DIR)

def open_browser():
    """Open browser after a short delay"""
    time.sleep(2)
    webbrowser.open('http://localhost:5000')

if __name__ == '__main__':
    print("=" * 50)
    print("  Starting Kira AI Server...")
    print("=" * 50)
    print(f"  Working directory: {PROJECT_DIR}")
    print("  Opening browser at http://localhost:5000")
    print("=" * 50)

    # Start browser in background thread
    browser_thread = threading.Thread(target=open_browser, daemon=True)
    browser_thread.start()

    # Start the Flask server
    try:
        subprocess.run([sys.executable, 'kira_server.py'], check=True)
    except KeyboardInterrupt:
        print("\n\nServer stopped.")
    except subprocess.CalledProcessError as e:
        print(f"\nError: {e}")
        input("Press Enter to exit...")