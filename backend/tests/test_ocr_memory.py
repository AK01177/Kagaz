"""Reading text out of images must stay within a small, predictable amount of memory."""
import threading
import time

import pytest
from PIL import Image

from services import ocr


class FakeEngine:
    def __init__(self, pause=0.0):
        self.shapes = []
        self.running = 0
        self.most_at_once = 0
        self.pause = pause
        self._guard = threading.Lock()

    def ocr(self, picture, cls=True):
        with self._guard:
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        time.sleep(self.pause)
        self.shapes.append(picture.shape)
        with self._guard:
            self.running -= 1
        return [[[[[0, 0], [1, 0], [1, 1], [0, 1]], ("hello", 0.99)]]]


@pytest.fixture
def engine(monkeypatch):
    fake = FakeEngine()
    monkeypatch.setattr(ocr, "_get_ocr", lambda: fake)
    monkeypatch.setattr(ocr, "_PADDLE_AVAILABLE", True)
    return fake


def make_image(tmp_path, size, suffix=".png"):
    path = tmp_path / f"image{suffix}"
    Image.new("RGB", size, "white").save(path)
    return path


@pytest.mark.parametrize("size, longest_side", [
    ((4000, 3000), 1280),
    ((2400, 3400), 1280),
    ((800, 600), 800),  # smaller than the limit: unchanged
])
def test_large_images_are_shrunk_before_reading(tmp_path, engine, size, longest_side):
    assert ocr.extract_text_from_file(make_image(tmp_path, size)) == "hello"

    height, width, _channels = engine.shapes[0]
    assert max(height, width) == longest_side
    assert abs(width / height - size[0] / size[1]) < 0.01  # the proportions are kept


def test_large_jpeg_is_shrunk_too(tmp_path, engine):
    ocr.extract_text_from_file(make_image(tmp_path, (5000, 4000), ".jpg"))

    assert max(engine.shapes[0][:2]) <= ocr.MAX_OCR_SIDE


def test_only_one_image_is_read_at_a_time(tmp_path, monkeypatch):
    slow = FakeEngine(pause=0.15)
    monkeypatch.setattr(ocr, "_get_ocr", lambda: slow)
    monkeypatch.setattr(ocr, "_PADDLE_AVAILABLE", True)
    path = make_image(tmp_path, (600, 600))

    workers = [threading.Thread(target=ocr.extract_text_from_file, args=(path,)) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert len(slow.shapes) == 4
    assert slow.most_at_once == 1
