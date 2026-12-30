"""Offline tests for file-only restoration. No container or real archive needed."""

import base64
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import workspace_resume as resume

RID = "a01234" * 4


class ResumeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Path(tmp.name)
        patcher = patch.object(resume, "STORE", self.store)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = resume.archive_path(RID)
        self.files = {}
        self.calls = []

    def call(self, action, *, path, data, append):
        self.assertEqual(action, "write")
        block = base64.b64decode(data, validate=True)
        self.assertLessEqual(len(block), resume.CHUNK)
        self.calls.append((path, append))
        if not append:
            self.files[path] = b""
        self.files[path] += block
        return dict(ok=True, bytes=len(block), total=len(self.files[path]))

    def archive(self, *entries):
        with tarfile.open(self.path, "w:gz", format=tarfile.GNU_FORMAT) as arc:
            for entry in entries:
                if isinstance(entry, tarfile.TarInfo):
                    arc.addfile(entry)
                    continue
                name, data = entry
                info = tarfile.TarInfo(name)
                info.size = len(data)
                arc.addfile(info, io.BytesIO(data))

    def test_restore(self):
        data = bytes(range(256)) * 4096 + b"\x00"
        folder = tarfile.TarInfo("work/job/")
        folder.type = tarfile.DIRTYPE
        self.archive(
            folder,
            ("work/job/picture.bin", data),
            ("work/output/记录/测试.json", b"{}"),
            ("tmp/empty.txt", b""),
        )
        raw = self.path.read_bytes()
        summary = resume.restore(self, RID)
        self.assertEqual(
            self.files,
            {
                "/work/job/picture.bin": data,
                "/work/output/记录/测试.json": b"{}",
                "/tmp/empty.txt": b"",
            },
        )
        self.assertEqual(
            self.calls[:2],
            [("/work/job/picture.bin", False), ("/work/job/picture.bin", True)],
        )
        self.assertEqual(
            summary, dict(files=3, bytes=len(data) + 2, paths=list(self.files))
        )
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(list(self.store.iterdir()), [self.path])

    def test_save_restore_and_prior_snapshot(self):
        self.archive(("work/job/old", b"preserved"))
        prior = self.path.read_bytes()
        source = {
            "/work/job/表格/新.csv": b"A" * (resume.CHUNK + 1),
            "/work/output/final.txt": b"",
            "/tmp/detail": b"B",
        }

        def call(verb, *, path, **args):
            if verb == "list":
                sizes = {
                    k[len(path) + 1 :]: len(v)
                    for k, v in source.items()
                    if k.startswith(path + "/")
                }
                return dict(ok=True, files=list(sizes), sizes=sizes)
            self.assertEqual(verb, "read")
            offset = args["offset"]
            part = source[path][offset : offset + args["limit"]]
            return dict(
                ok=True,
                data=base64.b64encode(part),
                total=len(source[path]),
                next=offset + len(part),
            )

        worker = Mock()
        worker.call.side_effect = call
        self.assertEqual(resume.save(worker, RID), len(source))
        first = resume.archive_path(RID)
        self.assertNotEqual(first, self.path)
        self.assertEqual(first.stat().st_mode & 0o777, 0o600)
        resume.restore(self, RID)
        self.assertEqual(self.files, source)
        source["/tmp/detail"] = b"next"
        resume.save(worker, RID)
        self.assertNotEqual(resume.archive_path(RID), first)
        self.assertTrue(first.exists())
        self.assertEqual(self.path.read_bytes(), prior)
        resume.restore(self, RID)
        self.assertEqual(self.files, source)

    def test_bad_save_keeps_known_snapshot(self):
        self.archive(("work/job/data", b"prior"))
        worker = Mock()
        for name in ("../elsewhere", "/file", "wrong-size"):
            worker.call.side_effect = [
                dict(ok=True, files=[name], sizes={name: 1}),
                dict(ok=True, total=2, next=2, data="YWE="),
            ]
            with self.assertRaises(ValueError):
                resume.save(worker, RID)
            self.assertEqual(list(self.store.iterdir()), [self.path])
        resume.restore(self, RID)
        self.assertEqual(self.files, {"/work/job/data": b"prior"})

    def test_paths_are_only_a_preview(self):
        self.archive(*[(f"tmp/file{i}", b"x") for i in range(81)])
        result = resume.restore(self, RID)
        self.assertEqual(result["files"], 81)
        self.assertEqual(result["bytes"], 81)
        self.assertLessEqual(len(result["paths"]), 64)

    def test_invalid_archive(self):
        for rid in ["a" * 23, "a" * 25, None, "../" + RID, "g" * 24]:
            self.assertRaises(ValueError, resume.archive_path, rid)
        self.assertRaisesRegex(ValueError, "缺少", resume.restore, self, RID)
        self.archive(("tmp/f", b"ok"))
        self.path.write_bytes(self.path.read_bytes()[:-4])
        self.assertRaises(ValueError, resume.restore, self, RID)
        self.path.write_bytes(b"not a gzip")
        self.assertRaises(ValueError, resume.restore, self, RID)
        other = self.path.rename(self.store / "other")
        self.path.symlink_to(other)
        self.assertRaises(ValueError, resume.restore, self, RID)

    def test_rejected_members(self):
        for name in [
            "work/output/../../evil",
            "/tmp/foo",
            "tmp/a/../b",
            "work/skills/1/test",
            "work/jobx/foo",
            "work/job",
            "tmp/a\\b",
        ]:
            with self.subTest(name=name):
                self.archive((name, b"no"))
                self.assertRaises(ValueError, resume.restore, self, RID)
        for kind in [
            tarfile.SYMTYPE,
            tarfile.LNKTYPE,
            tarfile.CHRTYPE,
            tarfile.FIFOTYPE,
        ]:
            info = tarfile.TarInfo("tmp/a")
            info.type = kind
            info.linkname = "tmp/b"
            self.archive(info)
            self.assertRaises(ValueError, resume.restore, self, RID)
        self.assertFalse(self.calls)
        self.archive(("tmp/file", b"A"), ("tmp/./file", b"B"))
        self.assertRaises(ValueError, resume.restore, self, RID)

    def test_write_failure(self):
        self.archive(("work/job/file", b"abc"))
        for result in [dict(ok=False), dict(ok=True, total=2), dict(ok=True, bytes=2)]:
            worker = Mock()
            worker.call.return_value = result
            self.assertRaisesRegex(ValueError, "写入", resume.restore, worker, RID)
            self.assertTrue(self.path.is_file())


if __name__ == "__main__":
    unittest.main()
