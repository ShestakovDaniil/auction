import hashlib


def demo_insecure_digest(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()
