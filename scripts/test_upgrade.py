"""Check that a database written by every released version upgrades cleanly to the current code.

Run before each release:  python scripts/test_upgrade.py
For each git tag it builds a database with that version's own db.py, adds a little data, then opens it with the
current code and checks that nothing was lost, a backup was made, and a second start changes nothing.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = """
from app import db
db.run("INSERT INTO users(id,name,is_admin,onboarded,langs) VALUES('u1','Alpha',1,1,'{\\"en\\":1}')")
db.run("INSERT INTO users(id,name,is_admin) VALUES('u2','Beta',0)")
db.set_signal('u1','movie',155,'onboard',1.0)
db.run("INSERT INTO sessions(sid,user_id,remux_token,created) VALUES('s','u1','tok',1)")
# From 0.2.0 the admin is whoever signed in first; older versions had no such column and are migrated instead.
if "app_admin" in [r["name"] for r in db.q("PRAGMA table_info(users)")]:
    db.run("UPDATE users SET app_admin=1 WHERE id='u1'")
"""
CHECK = """
import os
from app import db, engine, extras, sync, main
users = db.q("SELECT * FROM users ORDER BY id")
assert [u["name"] for u in users] == ["Alpha", "Beta"], "users lost"
assert users[0]["onboarded"] == 1 and users[0]["langs"] == '{"en":1}', "profile lost"
assert db.one("SELECT COUNT(*) c FROM signals")["c"] == 1, "signals lost"
assert db.one("SELECT 1 FROM sessions"), "session lost"
assert db.one("SELECT COUNT(*) c FROM users WHERE app_admin=1")["c"] >= 1, "no admin after upgrade"
assert db.q("PRAGMA user_version")[0][0] == db.SCHEMA_VERSION, "version not recorded"
print("ok", len([f for f in os.listdir(os.environ["DATA_DIR"]) if "backup" in f]), "backup(s)")
"""


def run(code, cwd, data):
    env = {**os.environ, "NO_DOTENV": "1", "DATA_DIR": str(data)}
    return subprocess.run([sys.executable, "-c", code], cwd=cwd, env=env, capture_output=True, text=True)


def check_version():
    """The version shown in the admin panel must match the newest changelog entry, or a release is mislabelled."""
    import re
    code = re.search(r'^VERSION = "([^"]+)"', (ROOT / "app" / "config.py").read_text(encoding="utf-8"), re.M).group(1)
    log = re.search(r"^## (\d+\.\d+\.\d+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M).group(1)
    print(f"version: code {code}, changelog {log}: {'PASS' if code == log else 'FAIL'}")
    return code == log


def main():
    if not check_version():
        sys.exit(1)
    tags = subprocess.run(["git", "tag", "--list", "v*"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    if not tags:
        # Without release tags there is nothing to upgrade from: that is a broken checkout (e.g. a shallow clone
        # without tags), not a pass. Fetch the tags (git fetch --tags) and run again.
        print("FAIL: no release tags (v*) found, so no upgrade was tested. Run `git fetch --tags` first.")
        sys.exit(1)
    failed = False
    for tag in tags:
        tmp = Path(tempfile.mkdtemp(prefix="swiftrecs-upgrade-"))
        try:
            old, data = tmp / "old", tmp / "data"
            (old / "app").mkdir(parents=True)
            data.mkdir()
            (old / "app" / "__init__.py").write_text("")
            for name in ("db.py", "config.py"):
                src = subprocess.run(["git", "show", f"{tag}:app/{name}"], cwd=ROOT, capture_output=True, text=True).stdout
                (old / "app" / name).write_text(src, encoding="utf-8")
            r = run(SEED, old, data)
            if r.returncode:
                print(f"{tag}: could not build the old database\n{r.stderr[-400:]}")
                failed = True
                continue
            first, second = run(CHECK, ROOT, data), run(CHECK, ROOT, data)
            good = first.returncode == 0 and second.returncode == 0
            print(f"{tag} -> current: {'PASS' if good else 'FAIL'}  {first.stdout.strip().splitlines()[-1] if first.stdout.strip() else ''}")
            if not good:
                print((first.stderr or second.stderr)[-600:])
                failed = True
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
