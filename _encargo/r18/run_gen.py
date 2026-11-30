import runpy
import sys

sys.exit(runpy.run_path("_encargo/r18/gen_fixture_r18.py", run_name="__main__") or 0)
