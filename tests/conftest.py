"""Never use the deployed workspace for tests, even when collection order changes."""

import os
from tempfile import TemporaryDirectory

_TEMP = TemporaryDirectory(prefix="facutality-test-")
os.environ["FAC_DATA"] = _TEMP.name
