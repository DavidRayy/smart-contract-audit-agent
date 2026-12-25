import os
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(BASE_DIR, "data")
HERMES_DIR = os.environ.get("CONFIG_DIR") or os.path.join(BASE_DIR, "config")
FOUNDRY_DIR = os.environ.get("FOUNDRY_DIR") or os.path.join(BASE_DIR, "foundry_runner")
FORGE_BIN = os.environ.get("FORGE_BIN") or "forge"
SLITHER_BIN = os.environ.get("SLITHER_BIN") or "slither"
ADERYN_BIN = os.environ.get("ADERYN_BIN") or "aderyn"
DEFIHACKLABS_README = os.environ.get("DEFIHACKLABS_README") or os.path.join(BASE_DIR, "defihacklabs", "README.md")
