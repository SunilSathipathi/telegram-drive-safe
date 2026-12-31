from types import SimpleNamespace
import os
from unittest.mock import patch


def observe_mount(test):
    """Keep the real WinFsp mount. Expose the same operations for hosted write tests."""
    from tele_safe_drive.cloud import driver
    api = driver()
    callbacks = []
    if os.environ.get("TSD_HOSTED_READONLY") == "1":
        mount = api.FUSE
        def record(ops, *args, **kwargs):
            callbacks.append(ops)
            return mount(ops, *args, **kwargs)
        hook = patch.object(api, "FUSE", record)
        hook.start()
        test.addCleanup(hook.stop)
    return callbacks


def copy_through_callbacks(ops, path, data):
    handle = ops.create(path, 0o666)
    ops.truncate(path, len(data), handle)
    for offset in range(0, len(data), 65536):
        part = data[offset:offset+65536]
        if ops.write(path, part, offset, handle) != len(part):
            raise IOError("Short write")
    ops.release(path, handle)

class Client:
    def __init__(self, *args, **kwargs):
        self.posts = []

    def connect(self): pass
    def disconnect(self): pass
    def is_user_authorized(self): return True
    def get_me(self): return SimpleNamespace(id=111, first_name="Demo")
    def iter_dialogs(self):
        entity = SimpleNamespace(id=222, broadcast=True, creator=True, username=None, title="Test")
        return [SimpleNamespace(is_channel=True, entity=entity)]

    def iter_messages(self, entity):
        return reversed(self.posts)

    def send_file(self, entity, buf, caption, force_document):
        msg = SimpleNamespace(id=len(self.posts)+1, raw_text=caption, document=True, content=buf.read())
        self.posts.append(msg)
        return msg

    def get_messages(self, entity, ids): return self.posts[ids-1]
    def download_media(self, msg, file): return msg.content
