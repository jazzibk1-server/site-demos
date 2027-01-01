#!/usr/bin/env python3
"""Copy the built preview sites from dist/ to the repository root, where GitHub Pages serves them from main.

Run after build_sites.py:  python3 factory/publish.py
Then commit and push main. Only three folders and one file are touched: us/, uk/, lookup/ and config.json.
Each run replaces them whole, so a business that was removed or filtered out loses its page.
The shared files (assets/, claim/, edit/, remove/) already live at the root and are not copied.
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
FOLDERS = ("us", "uk", "lookup")


def main():
    if not os.path.isfile(os.path.join(DIST, "config.json")):
        sys.exit("publish: dist/ is missing or incomplete. Run python3 factory/build_sites.py first.")
    pages = 0
    for name in FOLDERS:
        src, dst = os.path.join(DIST, name), os.path.join(ROOT, name)
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        if os.path.isdir(src):
            shutil.copytree(src, dst)
            pages += sum(f == "index.html" for _, _, fs in os.walk(dst) for f in fs)
    shutil.copyfile(os.path.join(DIST, "config.json"), os.path.join(ROOT, "config.json"))
    for name, text in ((".nojekyll", ""),):
        path = os.path.join(ROOT, name)
        if not os.path.exists(path):
            open(path, "w").write(text)
    print(f"publish: {pages} preview pages copied to the repository root. Commit and push main to go live.")


if __name__ == "__main__":
    main()
