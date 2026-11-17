#!/usr/bin/env python3
"""FDT administration CLI. Runs against FDT_DATA_DIR / FDT_DB_PATH with the same FDT_* environment as the API.

  gen-key                                  print a new random master key (base64, 32 bytes)
  create-user USER --role admin|clinician|viewer [--password-file F]
  set-role USER ROLE | reset-password USER [--password-file F] | disable-user USER | enable-user USER | list-users
  rotate-key --old-key-file F --new-key-file F   re-wrap all study data keys (data files untouched), one transaction
  verify-audit [--expect-seq N --expect-hash H]  verify the audit hash chain (exit 1 on problems)
  sweep-retention                          crypto-erase studies whose retain_until has passed
  set-retention STUDY_ID DATE|none
  erase-study STUDY_ID                     crypto-erase one study now
  migrate-legacy --owner USER [--keep-plaintext]   import a data dir created by the pre-v0.2 code
  export-study STUDY_ID OUT.zip [--include-originals]   de-identified export

Passwords are never accepted on the command line: use --password-file, the FDT_ADMIN_PASSWORD variable or the prompt.
"""
import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from fdt_api import admin, crypto
from fdt_api.audit import Actor
from fdt_api.auth import AuthError, AuthService
from fdt_api.config import ConfigError, Settings
from fdt_api.deident import DeidentificationRefused
from fdt_api.store import Store


def _password(a, confirm=True) -> str:
    if getattr(a, "password_file", None):
        return Path(a.password_file).read_text().strip()
    if os.environ.get("FDT_ADMIN_PASSWORD"):
        return os.environ["FDT_ADMIN_PASSWORD"]
    pw = getpass.getpass("Password: ")
    if confirm and getpass.getpass("Repeat: ") != pw:
        raise SystemExit("passwords differ")
    return pw


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gen-key")
    p = sub.add_parser("create-user"); p.add_argument("username"); p.add_argument("--role", default="clinician"); p.add_argument("--password-file")
    p = sub.add_parser("set-role"); p.add_argument("username"); p.add_argument("role")
    p = sub.add_parser("reset-password"); p.add_argument("username"); p.add_argument("--password-file")
    for n in ("disable-user", "enable-user"):
        p = sub.add_parser(n); p.add_argument("username")
    sub.add_parser("list-users")
    p = sub.add_parser("rotate-key"); p.add_argument("--old-key-file"); p.add_argument("--new-key-file", required=True)
    p = sub.add_parser("verify-audit"); p.add_argument("--expect-seq", type=int); p.add_argument("--expect-hash")
    sub.add_parser("sweep-retention")
    p = sub.add_parser("set-retention"); p.add_argument("study_id"); p.add_argument("until")
    p = sub.add_parser("erase-study"); p.add_argument("study_id")
    p = sub.add_parser("migrate-legacy"); p.add_argument("--owner", required=True); p.add_argument("--keep-plaintext", action="store_true")
    p = sub.add_parser("export-study"); p.add_argument("study_id"); p.add_argument("out"); p.add_argument("--include-originals", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "gen-key":
        print(crypto.generate_master_key_b64())
        return 0
    try:
        st = Settings()
        errs = [e for e in st.validate(for_server=False) if not (a.cmd in ("rotate-key", "list-users", "create-user", "set-role",
                                                                              "reset-password", "disable-user", "enable-user",
                                                                              "verify-audit") and "master key" in e)]
        if errs:
            raise ConfigError("\n  - ".join(errs))
        if a.cmd == "rotate-key":
            from fdt_api.db import Database
            db = Database(st.database_path)
            old = admin.read_key_file(a.old_key_file) if a.old_key_file else st.load_master_key()
            res = admin.rotate_master_key(db, old, admin.read_key_file(a.new_key_file))
            print(json.dumps(res))
            print("Now point FDT_MASTER_KEY / FDT_MASTER_KEY_FILE at the new key and restart API + workers. "
                  "Securely destroy the old key; back up the new one OFFLINE (without it every study is unrecoverable).")
            return 0
        if a.cmd in ("create-user", "set-role", "reset-password", "disable-user", "enable-user", "list-users", "verify-audit"):
            from fdt_api.audit import AuditLog
            from fdt_api.db import Database
            db = Database(st.database_path)
            auth = AuthService(db, st)
            audit = AuditLog(db)
            if a.cmd == "create-user":
                uid = auth.create_user(a.username, _password(a), a.role)
                audit.log(Actor.system("fdt_admin"), "user_created", object_type="user", object_id=uid, role=a.role)
                print(f"created {a.role} {a.username}")
            elif a.cmd == "set-role":
                auth.set_role(a.username, a.role); audit.log(Actor.system("fdt_admin"), "user_role_set", role_new=a.role)
                print("ok (all sessions of that user were revoked)")
            elif a.cmd == "reset-password":
                auth.reset_password(a.username, _password(a)); audit.log(Actor.system("fdt_admin"), "password_reset")
                print("ok (all sessions of that user were revoked)")
            elif a.cmd in ("disable-user", "enable-user"):
                auth.set_disabled(a.username, a.cmd == "disable-user"); audit.log(Actor.system("fdt_admin"), a.cmd.replace("-", "_"))
                print("ok")
            elif a.cmd == "list-users":
                for u in auth.list_users():
                    print(f"{u['username']:24} {u['role']:10} {'DISABLED' if u['disabled'] else 'active'}  {u['created_at']}")
            else:
                res = audit.verify(a.expect_seq, a.expect_hash)
                print(json.dumps(res, indent=1))
                if res["ok"]:
                    print(f"audit chain OK: {res['records']} records. Record head seq={res['head_seq']} hash={res['head_hash']} "
                          "somewhere else to detect tail truncation later (--expect-seq/--expect-hash).")
                return 0 if res["ok"] else 1
            return 0
        store = Store(st)
        if a.cmd == "sweep-retention":
            print(json.dumps({"erased": store.sweep_retention(Actor.system("fdt_admin"))}))
        elif a.cmd == "set-retention":
            store.set_retention(a.study_id, None if a.until.lower() == "none" else a.until)
            store.audit.log(Actor.system("fdt_admin"), "retention_set", study_id=a.study_id, retain_until=a.until)
        elif a.cmd == "erase-study":
            print("erased" if store.erase_study(a.study_id, Actor.system("fdt_admin"), reason="cli") else "no such study")
        elif a.cmd == "migrate-legacy":
            from fdt_api.legacy import migrate_legacy
            print(json.dumps(migrate_legacy(store, a.owner, AuthService(store.db, st), not a.keep_plaintext), indent=1))
        elif a.cmd == "export-study":
            print(json.dumps(admin.export_study_cli(store, a.study_id, Path(a.out), a.include_originals)))
        return 0
    except (ConfigError, AuthError, ValueError, DeidentificationRefused) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
