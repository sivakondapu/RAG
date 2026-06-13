"""
Create / recreate sample Clerk users for testing group-based document access control.

Usage:
    cd backend
    python scripts/create_test_users.py            # create or update users
    python scripts/create_test_users.py recreate   # delete old users and create fresh
    python scripts/create_test_users.py verify     # mark all emails verified

Test users (all use Gmail plus-addressing so verification codes go to one real inbox):
    sivaudemy1980+admin@gmail.com    groups: ["admin"]         -- bypasses all filters
    sivaudemy1980+hr@gmail.com       groups: ["hr"]            -- sees HR docs only
    sivaudemy1980+finance@gmail.com  groups: ["finance"]       -- sees Finance docs only
    sivaudemy1980+multi@gmail.com    groups: ["hr","finance"]  -- sees HR + Finance docs
    sivaudemy1980+general@gmail.com  groups: []                -- sees public docs only
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path


# ── Config ────────────────────────────────────────────────────────────────────

TEST_PASSWORD = "Nandini@2011!"
GMAIL_BASE    = "sivaudemy1980"   # change if your Gmail address is different

TEST_USERS = [
    {
        "first_name": "Siva",
        "last_name":  "Admin",
        "email":      f"{GMAIL_BASE}+admin@gmail.com",
        "groups":     ["admin"],
        "note":       "Admin -- bypasses all document filters",
    },
    {
        "first_name": "Siva",
        "last_name":  "HR",
        "email":      f"{GMAIL_BASE}+hr@gmail.com",
        "groups":     ["hr"],
        "note":       "HR staff -- sees HR documents only",
    },
    {
        "first_name": "Siva",
        "last_name":  "Finance",
        "email":      f"{GMAIL_BASE}+finance@gmail.com",
        "groups":     ["finance"],
        "note":       "Finance staff -- sees Finance documents only",
    },
    {
        "first_name": "Siva",
        "last_name":  "Multi",
        "email":      f"{GMAIL_BASE}+multi@gmail.com",
        "groups":     ["hr", "finance"],
        "note":       "Multi-department -- sees HR + Finance documents",
    },
    {
        "first_name": "Siva",
        "last_name":  "General",
        "email":      f"{GMAIL_BASE}+general@gmail.com",
        "groups":     [],
        "note":       "General user -- sees public documents only",
    },
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def load_secret_key() -> str:
    key = os.environ.get("CLERK_SECRET_KEY", "")
    if not key:
        env_path = Path(__file__).parent.parent / ".env"
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if line.startswith("CLERK_SECRET_KEY=") and not line.endswith("_here"):
                    key = line.split("=", 1)[1].strip()
                    break
    if not key:
        print("ERROR: CLERK_SECRET_KEY not found.")
        print("Set it in backend/.env or export CLERK_SECRET_KEY=sk_test_...")
        sys.exit(1)
    return key


def clerk_request(method: str, path: str, secret_key: str, body: dict | None = None) -> dict:
    url  = f"https://api.clerk.com/v1{path}"
    data = json.dumps(body).encode() if body else None
    req  = urllib.request.Request(
        url, data=data, method=method,
        headers={
            "Authorization": f"Bearer {secret_key}",
            "Content-Type":  "application/json",
            "User-Agent":    "python-clerk-setup/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()
        raise RuntimeError(f"Clerk API {method} {path} -> {exc.code}: {detail}") from exc


def find_by_email(email: str, secret_key: str) -> dict | None:
    encoded = urllib.parse.quote(email)
    result  = clerk_request("GET", f"/users?email_address[]={encoded}&limit=5", secret_key)
    users   = result if isinstance(result, list) else result.get("data", [])
    for u in users:
        for addr in u.get("email_addresses", []):
            if addr.get("email_address", "").lower() == email.lower():
                return u
    return None


# ── Commands ──────────────────────────────────────────────────────────────────

def create_or_update_user(user: dict, secret_key: str) -> tuple[str, str]:
    payload = {
        "email_address":        [user["email"]],
        "password":             TEST_PASSWORD,
        "first_name":           user["first_name"],
        "last_name":            user["last_name"],
        "public_metadata":      {"groups": user["groups"]},
        "skip_password_checks": True,
    }
    try:
        result = clerk_request("POST", "/users", secret_key, payload)
        return result["id"], "created"
    except RuntimeError as exc:
        if "422" not in str(exc):
            raise
        u = find_by_email(user["email"], secret_key)
        if not u:
            raise RuntimeError(f"Email exists but could not locate user: {user['email']}") from exc
        # Update password + metadata
        clerk_request("PATCH", f"/users/{u['id']}", secret_key, {
            "password":             TEST_PASSWORD,
            "public_metadata":      {"groups": user["groups"]},
            "skip_password_checks": True,
        })
        return u["id"], "updated"


def delete_all_users(secret_key: str) -> None:
    print("Deleting existing test users...\n")
    for user in TEST_USERS:
        u = find_by_email(user["email"], secret_key)
        if not u:
            print(f"  [NOT FOUND] {user['email']}")
            continue
        try:
            clerk_request("DELETE", f"/users/{u['id']}", secret_key)
            print(f"  [DELETED  ] {user['email']}")
        except RuntimeError as exc:
            print(f"  [FAILED   ] {user['email']} - {exc}")
    print()


def verify_all_emails(secret_key: str) -> None:
    print("Verifying email addresses for all test users...\n")
    for user in TEST_USERS:
        u = find_by_email(user["email"], secret_key)
        if not u:
            print(f"  [NOT FOUND ] {user['email']}")
            continue
        for addr in u.get("email_addresses", []):
            if addr.get("email_address", "").lower() != user["email"].lower():
                continue
            if addr.get("verification", {}).get("status") == "verified":
                print(f"  [ALREADY OK] {user['email']}")
            else:
                try:
                    clerk_request("PATCH", f"/email_addresses/{addr['id']}", secret_key, {"verified": True})
                    print(f"  [VERIFIED  ] {user['email']}")
                except RuntimeError as exc:
                    print(f"  [FAILED    ] {user['email']} - {exc}")
            break
    print("\nDone.")


def create_all_users(secret_key: str) -> None:
    print("Creating / updating test users...\n")
    for user in TEST_USERS:
        try:
            user_id, action = create_or_update_user(user, secret_key)
            print(f"  [{action.upper():7}] {user['email']:<40} groups={user['groups']}")
        except RuntimeError as exc:
            print(f"  [FAILED ] {user['email']:<40} - {exc}")

    print(f"""
------------------------------------------------------------------
  Test users ready.  Password for all: {TEST_PASSWORD}
------------------------------------------------------------------
  {GMAIL_BASE}+admin@gmail.com    -> admin         (all documents)
  {GMAIL_BASE}+hr@gmail.com       -> hr            (HR docs only)
  {GMAIL_BASE}+finance@gmail.com  -> finance       (Finance only)
  {GMAIL_BASE}+multi@gmail.com    -> hr + finance  (HR + Finance)
  {GMAIL_BASE}+general@gmail.com  -> (none)        (public docs only)
------------------------------------------------------------------
  All verification codes arrive at: {GMAIL_BASE}@gmail.com
------------------------------------------------------------------
""")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    secret_key = load_secret_key()
    print(f"Using key: {secret_key[:12]}{'*' * 20}\n")

    cmd = sys.argv[1] if len(sys.argv) > 1 else "create"

    if cmd == "recreate":
        delete_all_users(secret_key)
        create_all_users(secret_key)
    elif cmd == "verify":
        verify_all_emails(secret_key)
    else:
        create_all_users(secret_key)


if __name__ == "__main__":
    main()
