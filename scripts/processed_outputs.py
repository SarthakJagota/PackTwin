"""Publish generated files with the permissions of the processed-data directory."""

from contextlib import contextmanager
from uuid import uuid4


@contextmanager
def staged_outputs(directory):
    # TemporaryDirectory uses mode 0o700. On Windows, a rename can retain that
    # private ACL, leaving the desktop account unable to read a sandbox export.
    staging = directory / f".packtwin-{uuid4().hex}"
    staging.mkdir()
    try:
        yield staging
        for output in staging.iterdir():
            output.replace(directory / output.name)
    finally:
        for output in staging.iterdir():
            output.unlink()
        staging.rmdir()
