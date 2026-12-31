from types import SimpleNamespace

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
