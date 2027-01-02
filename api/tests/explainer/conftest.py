"""Test configuration for explainer tests.

Sets required environment variables before importing modules that need them.
"""

import os

# Required settings for config.py to load
os.environ.setdefault("OUTPLAYED_MEDIA_DIR", "/tmp/fake_media")
os.environ.setdefault("WORKSPACE_DIR", "/tmp/fake_workspace")
