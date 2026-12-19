r"""R-020b (D-067): add the `metadata.page` payload index to existing v2_ collections.

The financials stage fetches the other table chunks of a page (same-page siblings);
Qdrant Cloud refuses a page filter without this index. New collections get it when
they are indexed (chatbot_agent._get_vectorstore). Nothing is deleted.

    .venv\Scripts\python scripts\add_page_index.py           # dry run: list v2_ collections, index present/missing
    .venv\Scripts\python scripts\add_page_index.py --apply   # create it where missing
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PREFIX = "v2_"


def main(argv=None, client=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    from api.retrieval import PAGE_FIELD, ensure_page_index
    if client is None:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        from qdrant_client import QdrantClient
        client = QdrantClient(url=os.environ["QDRANT_URL"], api_key=os.environ["QDRANT_API_KEY"], timeout=60)

    names = sorted(c.name for c in client.get_collections().collections if c.name.startswith(PREFIX))
    missing = []
    for n in names:
        has = PAGE_FIELD in (client.get_collection(n).payload_schema or {})
        print(f"  {n} | page index {'present' if has else 'missing'}")
        if not has:
            missing.append(n)
    print(f"{len(names)} v2_ collections, {len(missing)} without the page index")
    if not args.apply:
        print("Dry run: nothing created. Re-run with --apply to create the missing indexes.")
        return 0
    for n in missing:
        ensure_page_index(client, n)
        print(f"  created page index on {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
