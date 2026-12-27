"""Many short workers that use the network manager must end cleanly: this hung QGIS with Qt 6 and plain threads."""
import time
import unittest

from tests import env
from tests.test_ai import Fake
from forestry_toolkit import net
from forestry_toolkit.threads import Worker


class Workers(unittest.TestCase):
    def test_network_in_many_workers(self):
        fake, answers = Fake(), []
        fake.replies = [(200, {"number": i}) for i in range(12)]
        self.addCleanup(fake.server_close)
        self.addCleanup(fake.shutdown)

        def work():
            answers.append(net.get_json(f"http://127.0.0.1:{fake.server_port}/", timeout_s=5)["number"])
        for i in range(12):
            Worker(work)
            until = time.time() + 20
            while len(answers) <= i or Worker._alive:
                self.assertLess(time.time(), until, "hangs")
                env.APP.processEvents()
                time.sleep(0.005)
        self.assertEqual(answers, list(range(12)))


if __name__ == "__main__":
    unittest.main()
