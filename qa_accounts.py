"""Set up isolated load testing only. Never run this command on a live service."""

import sys
from accounts import put, disable, authdb

names = [f"bench{i:02d}" for i in range(8)]
if __name__ == "__main__":
    if sys.argv[1:] == ["create-test-only"]:
        with authdb() as c:
            if c.execute("select count(*) from users").fetchone()[0]:
                raise SystemExit("Requires an empty test environment")
        password = sys.stdin.readline().strip()
        for name in names:
            put(name, password, "reviewer")
    elif sys.argv[1:] == ["disable"]:
        for name in names:
            disable(name)
    else:
        raise SystemExit("Choose create-test-only or disable")
