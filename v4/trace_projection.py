"""Owner-visible display fields only. Never expose private command keys or full paths."""
import json
from pathlib import PurePosixPath
from db import rows


def visible_run(raw):
    run=json.loads(raw)
    for item in run.get("progress",[]):
        item.pop("fingerprint",None)
        item.pop("output_path",None)
    return run


def label_views(c, room, events):
    # Includes existing runs. Each workspace serializes tools under its own lock.
    selected={e["meta"]["action_id"]:e for e in events
              if e["kind"]=="native.progress" and e["meta"].get("tool")=="view"
              and e["meta"].get("action_id") and e["meta"].get("run_id") and e["meta"].get("status")=="done"}
    if not selected:
        return
    ids=tuple({e["meta"]["run_id"] for e in selected.values()})
    for run in rows(c,"select id,meta,json_extract(result,'$.receipts') receipts from native_runs "
                      "where room=%s and id in %s",room,ids):
        times={p["action_id"]:p["ts"] for p in json.loads(run["meta"]).get("progress",[])
               if p.get("tool")=="view" and p.get("status")=="started" and p.get("action_id") in selected}
        views=[x for x in json.loads(run["receipts"] or "[]") if x.get("tool")=="view" and x.get("status")=="done"]
        for key, start in times.items():
            e=selected[key]
            hits=[x for x in views if start<=x["ts"]<=e["ts"]]
            if len(hits)!=1 or not hits[0].get("detail") or e["meta"]["run_id"]!=run["id"]:
                continue
            name=PurePosixPath(hits[0]["detail"]).name
            if name and name.isprintable():
                e["meta"]["source_name"]=name[:120]
