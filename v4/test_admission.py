import unittest, socket, threading, time
from concurrent.futures import ThreadPoolExecutor
from tool_broker import Admission
from seat_memory import ledger, match


class AdmissionTest(unittest.TestCase):
    def test_fifo_disconnect_and_heartbeat(self):
        pool = Admission(1)
        sockets = [socket.socketpair() for _ in range(4)]
        self.addCleanup(lambda:[s.close() for pair in sockets for s in pair])
        ticks, started = [[] for _ in sockets], []
        def collect(i):
            with pool.reserve(sockets[i][0], ticks[i].append, 0.01):
                started.append(i)
        with ThreadPoolExecutor(3) as threads:
            with pool.reserve(sockets[0][0], None):
                futures = []
                for i in range(1,4):
                    futures.append(threads.submit(collect, i))
                    with pool.cv:
                        self.assertTrue(pool.cv.wait_for(lambda:len(pool.queue)==i, 0.1))
                sockets[2][1].close()
                with self.assertRaises(ConnectionAbortedError):
                    futures[1].result(timeout=1)
                time.sleep(0.05)
                self.assertGreater(len(ticks[1]),2)
                self.assertEqual(ticks[3][-1]['queued'],2)
            futures[0].result()
            futures[2].result()
        self.assertEqual(started,[1,3])
        self.assertFalse(pool.queue)
        self.assertEqual(pool.active,0)

    def test_private_index(self):
        rows=[dict(tool='exec',status='done',stage='查看试验日志第一行',fingerprint='old'),
              dict(tool='exec',status='failed',stage='失败',fingerprint='new')]
        self.assertIsNotNone(match(rows,'查看试验日志 第一行','x'))
        self.assertIsNone(match(rows,'other','new'))
        self.assertNotIn('old', ledger(rows))
        self.assertNotIn('失败', ledger(rows))
