#!/usr/bin/env python3
"""Runs this folder's models with spike 3's runner:  python3 run.py --jar tla2tools.jar [--bugs|--reach|--holds]"""
import importlib.util, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))                       # this folder's plan.py, not spike 3's
spec = importlib.util.spec_from_file_location("runner", HERE.parent / "03-models" / "run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
runner.HERE = HERE
runner.main()
