import os
import sys

# Make `models`, `generators`, `analyzers` importable, and never load a real model in tests.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("HF_MODE", "api")
os.environ.setdefault("HF_TOKEN", "")
