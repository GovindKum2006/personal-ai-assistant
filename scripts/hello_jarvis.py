"""Sample approved Python script that JARVIS can run safely on request."""

from datetime import datetime
import platform

print(f"Hello from approved JARVIS script! Time: {datetime.now().strftime('%H:%M:%S')}")
print(f"Running on Python {platform.python_version()} ({platform.system()} {platform.release()})")
