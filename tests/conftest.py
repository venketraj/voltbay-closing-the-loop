import os, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
os.environ["VB_SLOW_FACTOR"] = "0"
os.environ["VB_AUDIT_AT"] = "off"
