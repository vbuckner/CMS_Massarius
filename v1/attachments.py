"""Saves the attachments worth keeping to disk, while a scan reads Outlook:
PDFs, spreadsheets and screenshot-sized pictures (not the little signature logos).

    <attachmentsPath>\\<mailbox>\\<yyyy-mm>\\<yyyymmdd-hhmm>_<id>_<name>

Outlook is only read: SaveAsFile writes a copy to disk, the email is not changed.
The files come from outside, so: only those types are kept, the names are cleaned, nothing is ever opened or run,
and each file is marked "from the internet" so Office opens it in Protected View.
The same content (e.g. one email in three mailboxes, a banner in every email) is saved once.
"""
import hashlib
import re
import struct
from pathlib import Path

OL_BY_VALUE = 1                     # OlAttachmentType: an ordinary file
DOCUMENTS = {".pdf": "pdf", ".xlsx": "excel", ".xls": "excel", ".xlsm": "excel", ".xlsb": "excel", ".csv": "excel"}
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}
# a picture counts as a screenshot, not as a signature logo or banner, from this size on
MIN_PICTURE_BYTES = 15_000
MIN_PICTURE_HEIGHT = 150
MIN_PICTURE_PIXELS = 150_000        # e.g. 500 x 300; a 600 x 200 signature banner stays below it


def kind_of(file_name):
    """'pdf', 'excel', 'picture' or None (not kept)."""
    suffix = Path(str(file_name or "").replace("\\", "/")).suffix.lower()
    return DOCUMENTS.get(suffix) or ("picture" if suffix in PICTURES else None)


def safe_name(name, limit=80):
    """A file name that cannot leave its folder or upset Windows."""
    name = str(name or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f‪-‮⁦-⁩]+', " ", name)
    name = " ".join(name.split()).strip(" .")
    suffix = Path(name).suffix[:10]
    stem = name[:len(name) - len(suffix)] if suffix else name
    return (stem[:limit - len(suffix)].strip(" .") or "file") + suffix.lower()


def image_size(data):
    """(width, height) of a PNG, GIF, BMP or JPEG, else None."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", data[6:10])
        if data[:2] == b"BM":
            width, height = struct.unpack("<ii", data[18:26])
            return width, abs(height)
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3):          # start of frame: holds the size
                    height, width = struct.unpack(">HH", data[i + 5:i + 9])
                    return width, height
                if marker == 0xFF or marker == 0x01 or 0xD0 <= marker <= 0xD9:
                    i += 1 if marker == 0xFF else 2
                    continue
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except struct.error:
        return None
    return None


def is_screenshot(data):
    if len(data) < MIN_PICTURE_BYTES:
        return False
    size = image_size(data)
    if size is None:
        return len(data) >= 100_000
    width, height = size
    return height >= MIN_PICTURE_HEIGHT and width * height >= MIN_PICTURE_PIXELS


class Keeper:
    """Saves the wanted attachments of the emails a scan reads. known: {sha256: path} of files saved earlier."""

    def __init__(self, root, known=None):
        self.root = Path(root)
        self.known = dict(known or {})
        self.saved = self.reused = self.failed = 0
        self._n = 0

    def folder(self, account, received):
        box = safe_name(str(account).replace("|", " "), 60) if account else "mailbox"
        return self.root / box.replace("@", " at ") / (received.strftime("%Y-%m") if received else "undated")

    def keep(self, item, account, received):
        """[{file_name, kind, size, sha256, path}] for this Outlook email. Never raises: a file that cannot be saved
        is counted and the scan goes on."""
        out = []
        try:
            count = item.Attachments.Count
        except Exception:
            return out
        for i in range(1, count + 1):
            try:
                found = self._one(item.Attachments.Item(i), account, received)
                if found:
                    out.append(found)
            except Exception:
                self.failed += 1
        return out

    def _one(self, attachment, account, received):
        if getattr(attachment, "Type", OL_BY_VALUE) != OL_BY_VALUE:
            return None                         # an attached email or embedded object, not a file
        original = attachment.FileName
        kind = kind_of(original)
        if not kind:
            return None
        if kind == "picture" and 0 < getattr(attachment, "Size", 0) < MIN_PICTURE_BYTES:
            return None
        self.root.mkdir(parents=True, exist_ok=True)
        self._n += 1
        temp = self.root / f"_saving{self._n}.tmp"
        try:
            attachment.SaveAsFile(str(temp.resolve()))
            data = temp.read_bytes()
            if kind == "picture" and not is_screenshot(data):
                return None
            digest = hashlib.sha256(data).hexdigest()
            result = {"file_name": original, "kind": kind, "size": len(data), "sha256": digest}
            earlier = self.known.get(digest)
            if earlier and Path(earlier).is_file():
                self.reused += 1
                return dict(result, path=earlier)
            folder = self.folder(account, received)
            folder.mkdir(parents=True, exist_ok=True)
            stamp = received.strftime("%Y%m%d-%H%M") if received else "undated"
            target = folder / f"{stamp}_{digest[:8]}_{safe_name(original)}"
            temp.replace(target)
            mark_from_internet(target)
            self.known[digest] = str(target)
            self.saved += 1
            return dict(result, path=str(target))
        finally:
            if temp.exists():
                temp.unlink()


def mark_from_internet(path):
    """Windows' "mark of the web" (an NTFS side stream): Office then opens the file read-only in Protected View."""
    try:
        with open(f"{path}:Zone.Identifier", "w", encoding="ascii") as stream:
            stream.write("[ZoneTransfer]\nZoneId=3\n")
    except OSError:
        pass




