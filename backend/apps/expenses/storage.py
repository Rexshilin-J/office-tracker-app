"""Database-backed private file storage.

Render's disk is ephemeral (wiped on every deploy / restart), so documents are
stored as bytes in PostgreSQL instead. They then survive redeploys and are
covered by your normal database backups. Files are capped at 10 MB each.

Switch back to the local disk with EXPENSE_DOCS_STORAGE=filesystem (needs a
persistent disk), or replace this with S3-compatible storage in settings.STORAGES.
"""
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class DatabaseStorage(Storage):
    @staticmethod
    def _rows():
        from .models import StoredFile  # lazy: models import this module

        return StoredFile.objects

    def _open(self, name, mode="rb"):
        if any(m in mode for m in "wa+"):
            raise ValueError("DatabaseStorage files are read-only once saved.")
        content = self._rows().filter(name=name).values_list("content", flat=True).first()
        if content is None:
            raise FileNotFoundError(name)
        return ContentFile(bytes(content), name=name)  # bytes(): Postgres returns a memoryview

    def _save(self, name, content):
        content.seek(0)
        data = b"".join(content.chunks())
        self._rows().update_or_create(name=name, defaults={"content": data, "size": len(data)})
        return name

    def delete(self, name):
        if name:
            self._rows().filter(name=name).delete()

    def exists(self, name):
        return self._rows().filter(name=name).exists()

    def size(self, name):
        size = self._rows().filter(name=name).values_list("size", flat=True).first()
        if size is None:
            raise FileNotFoundError(name)
        return size

    def url(self, name):
        raise NotImplementedError("Private storage: files are only served through the authenticated API.")
