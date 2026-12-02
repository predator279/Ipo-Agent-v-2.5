r"""
One-time fix: unprotect all Past IPOs in ipo_cache_registry that have protected=True.
This makes them eligible for the evict_old_ipos() LRU eviction (limit=10).

Run once from the project root:
    .venv\Scripts\python.exe scripts\unprotect_past_ipos.py
"""
import sys, os, toml

# Load secrets
secrets_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".streamlit", "secrets.toml")
if os.path.exists(secrets_path):
    with open(secrets_path) as f:
        for k, v in toml.load(f).items():
            os.environ[k] = str(v)
    print("Loaded secrets.toml")

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from supabase_client import get_supabase

sb = get_supabase()
if not sb:
    print("ERROR: Supabase not configured.")
    sys.exit(1)

res = sb.table("ipo_cache_registry").select("ipo_name, status, protected").execute()
if not res.data:
    print("No records found.")
    sys.exit(0)

stuck = [r for r in res.data if r["status"] == "Past" and r.get("protected", False)]
print(f"Found {len(stuck)} Past IPO(s) with protected=True that will be unprotected:")

for r in stuck:
    name = r["ipo_name"]
    sb.table("ipo_cache_registry").update({"protected": False}).eq("ipo_name", name).execute()
    print(f"  [OK] Unprotected: {name}")

print(f"\nDone. Now run nightly_precache.py to trigger eviction (keeps latest 10).")
