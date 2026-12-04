"""v0.28.1: the key driver finds Studio's pygame window by its class (WM_NAME is empty under Studio)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pygame_keys  # noqa: E402


class W:
    def __init__(self, name="", cls=(), kids=()):
        self.n, self.c, self.k = name, cls, list(kids)

    def get_wm_name(self):
        return self.n

    def get_wm_class(self):
        return self.c

    def query_tree(self):
        return type("T", (), {"children": self.k})()


class D:
    def __init__(self, root):
        self.r = root

    def screen(self):
        return type("S", (), {"root": self.r})()


def test_find_by_class_when_name_is_empty():
    target = W("", ("pygame_manual.py", "pygame_manual.py"))
    root = W("", (), [W("firefox", ("Navigator", "firefox")), W("", (), [target])])
    assert pygame_keys.find_window(D(root)) is target


def test_none_when_absent():
    assert pygame_keys.find_window(D(W("", (), [W("x", ("a", "b"))]))) is None
