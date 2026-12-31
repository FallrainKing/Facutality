import json
import sys
import unittest
from unittest.mock import Mock, patch

# Import with an offline adapter, even when application secrets are absent.
with patch.dict(sys.modules, db=Mock()):
    import trace_projection as projection


class ProjectionTest(unittest.TestCase):
    def test_single_source(self):
        meta=json.dumps(dict(progress=[dict(ts=5,tool="view",status="started",action_id="a",fingerprint="secret",output_path="/private")]))
        self.assertNotIn("secret",str(projection.visible_run(meta)))
        self.assertNotIn("private",str(projection.visible_run(meta)))
        event=dict(kind="native.progress",ts=10,meta=dict(action_id="a",run_id="r",tool="view",status="done"))
        receipt=dict(tool="view",status="done",detail="/tmp/sample.png",ts=7)
        with patch.object(projection, "rows", return_value=[dict(id="r",meta=meta,receipts=json.dumps([receipt,receipt]))]):
            projection.label_views(None,None,[event])
            self.assertNotIn("source_name",event["meta"])
        with patch.object(projection, "rows", return_value=[dict(id="r",meta=meta,receipts=json.dumps([receipt]))]):
            projection.label_views(None,None,[event])
            self.assertEqual("sample.png",event["meta"]["source_name"])
