"""Inside the ephemeral namespace only. The parent treats every byte as untrusted."""

import os
from pathlib import Path
import stat
import subprocess
import sys
import zipfile

root = Path("/output")
with Path("/tmp/console").open("wb") as log:
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", *sys.argv[1:]],
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=log,
    )
with zipfile.ZipFile(sys.stdout.buffer, "w") as z:
    with Path("/tmp/console").open("rb") as f:
        z.writestr("console.txt", f.read(16384))
    for directory, _, files in os.walk(root):
        for name in files:
            path = Path(directory) / name
            if stat.S_ISREG(path.lstat().st_mode) and path.suffix.lower() in {
                ".json",
                ".csv",
                ".md",
                ".txt",
                ".html",
                ".tsv",
            }:
                z.write(path, "output/" + str(path.relative_to(root)))
sys.exit(result.returncode)
