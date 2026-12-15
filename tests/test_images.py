"""Exercise PNG and Windows clipboard data without changing the user's clipboard."""
import ctypes as ct
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import BmpImagePlugin, Image
from b2962b_image import copy_image, dib_bytes, save_png


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new('RGB', (7, 5), '#101E32')
        self.image.putpixel((2, 0), (5, 10, 255))
        self.image.putpixel((5, 4), (250, 0, 10))

    def test_dib_rows_channels_padding(self):
        image = BmpImagePlugin.DibImageFile(BytesIO(dib_bytes(self.image)))
        self.assertEqual(self.image.size, image.size)
        self.assertEqual(self.image.tobytes(), image.tobytes())

    @unittest.skipUnless(hasattr(ct, 'WinDLL'), 'Windows memory API')
    def test_clipboard_transfer(self):
        # Real movable Windows memory, with an isolated recipient instead of user32.
        native = ct.WinDLL
        receiver = Mock()
        receiver.OpenClipboard.return_value = True
        receiver.EmptyClipboard.return_value = True
        receiver.SetClipboardData.return_value = 1
        k = native('kernel32')
        k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [ct.c_void_p]
        k.GlobalLock.restype = ct.c_void_p
        with patch.object(ct, 'WinDLL', side_effect=lambda name, **kw: receiver if name=='user32' else k):
            copy_image(self.image, 123)
        receiver.OpenClipboard.assert_called_once_with(123)
        receiver.CloseClipboard.assert_called_once()
        fmt, handle = receiver.SetClipboardData.call_args.args
        try:
            self.assertEqual(fmt, 8)
            data = dib_bytes(self.image)
            ptr = k.GlobalLock(handle)
            self.assertTrue(ptr)
            try:
                self.assertEqual(ct.string_at(ptr, len(data)), data)
            finally:
                k.GlobalUnlock(handle)
        finally:
            k.GlobalFree(handle)

    def test_png_preserves_resolution_and_previous_file(self):
        with TemporaryDirectory() as folder:
            path = Path(folder, '图片.png')
            self.image.info['dpi'] = (300, 300)
            save_png(self.image, path)
            with patch.object(self.image, 'save', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    save_png(self.image, path)
            self.assertEqual(list(path.parent.iterdir()), [path])
            with Image.open(path) as image:
                self.assertAlmostEqual(image.info['dpi'][0], 300, places=1)
                self.assertEqual(self.image.tobytes(), image.tobytes())
