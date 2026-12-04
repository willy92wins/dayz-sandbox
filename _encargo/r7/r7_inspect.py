import json
import os
import sys


def summarize(obj, depth=0, maxdepth=4):
    pad = "  " * depth
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)) and depth < maxdepth:
                if isinstance(v, list):
                    print(f"{pad}{k}: list[{len(v)}]")
                    if v and depth + 1 < maxdepth:
                        summarize(v[0], depth + 1, maxdepth)
                else:
                    print(f"{pad}{k}: dict({len(v)})")
                    summarize(v, depth + 1, maxdepth)
            elif isinstance(v, list):
                print(f"{pad}{k}: list[{len(v)}] {v if len(v) < 8 else v[:4]}")
            else:
                print(f"{pad}{k}: {v!r}")
    elif isinstance(obj, list):
        print(f"{pad}list[{len(obj)}]")


def main():
    for path in sys.argv[1:]:
        print("=" * 20, path)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        summarize(data)


if __name__ == "__main__":
    main()
