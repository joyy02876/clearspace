"""Run the recommender from the command line on any folder, using a THROWAWAY database.
    python tools/recommend_demo.py C:\\Users\\you\\AppData\\Local
Read-only: scans metadata only, prints what the rules found, changes nothing."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from clearspace.core.database import Database  # noqa: E402
from clearspace.core.formatting import human_size  # noqa: E402
from clearspace.core.index import FileIndex  # noqa: E402
from clearspace.recommend.engine import analyze, summarize  # noqa: E402

root = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~")
with tempfile.TemporaryDirectory() as tmp:
    db = Database(os.path.join(tmp, "demo.db"))
    st = FileIndex(db).index(root)
    print(f"Indexed {st.scan.files:,} files in {st.scan.duration:.1f}s ({len(st.scan.errors)} unreadable locations)")
    recs = analyze(db, root)
    for r in recs[:25]:
        print(f"\n[{r.classification.value}] {r.size_text:>10}  conf {int(r.confidence * 100)}%  {r.path}")
        print(f"   {r.explanation}")
    s = summarize(recs)
    print("\nTotals:", {c.value: (n, human_size(b)) for c, (n, b) in s.items()})
    db.close()
