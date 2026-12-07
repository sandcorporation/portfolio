"""Media: files in object storage that documents and portfolio covers refer to by id.

Two ways in, both ending in `complete_upload`:
- `start_upload` -> the client PUTs to the presigned URL -> `complete_upload` (MCP tools, #24).
- `upload` for a server that already holds the bytes (Django admin).
A media item is referenceable only once `complete_upload` confirmed the object is in the bucket.
"""

import copy
import logging
import posixpath
import uuid
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from adapters.image_size import image_size
from adapters.storage import (
    Bucket,
    ObjectStorage,
    PresignedUpload,
    StorageNotConfigured,
    get_storage,
)
from content.models import (
    BlogPost,
    Media,
    PortfolioItem,
    Proposal,
    ProposalRevision,
    Service,
    SiteProfile,
    media_kind,
)
from documents.validation import JSON
from services.errors import Rejected

ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}
ALLOWED_AV_TYPES = {
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/aac": ".aac",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
}
ALLOWED_TYPES = ALLOWED_IMAGE_TYPES | ALLOWED_AV_TYPES
MAX_SIZE = 20 * 1024 * 1024  # images
MAX_AV_SIZE = 100 * 1024 * 1024  # audio and video: demo clips, not whole recordings
UPLOAD_URL_TTL = timedelta(minutes=15)
# Private media URLs: long enough to start a clip and seek around without a refresh, short enough
# that a copied link stops working soon after the session ends. The page asks again on expiry.
PRIVATE_URL_TTL = timedelta(minutes=10)


class InvalidUpload(Exception):
    """The file is not something we store (type or size). The message is for the person."""


@dataclass(frozen=True)
class UploadTicket:
    media: Media
    upload: PresignedUpload


def validate_upload(content_type: str, size: int) -> None:
    if content_type not in ALLOWED_TYPES:
        allowed = ", ".join(sorted(ALLOWED_TYPES))
        raise InvalidUpload(f"{content_type or '알 수 없는 형식'}은 올릴 수 없습니다 ({allowed})")
    if size <= 0:
        raise InvalidUpload("빈 파일입니다")
    limit = MAX_SIZE if content_type in ALLOWED_IMAGE_TYPES else MAX_AV_SIZE
    if size > limit:
        raise InvalidUpload(f"{limit // (1024 * 1024)}MB를 넘는 파일은 올릴 수 없습니다")


def _bucket(media: Media) -> Bucket:
    return Bucket.PUBLIC if media.is_public else Bucket.PRIVATE


def _new_media(filename: str, content_type: str, size: int, is_public: bool) -> Media:
    validate_upload(content_type, size)
    # The key never contains the person's file name: unguessable and safe in any URL.
    key = f"{uuid.uuid4().hex}{ALLOWED_TYPES[content_type]}"
    return Media.objects.create(
        is_public=is_public,
        object_key=key,
        content_type=content_type,
        size=size,
        original_filename=posixpath.basename(filename.replace("\\", "/"))[:255] or "file",
    )


def start_upload(
    filename: str,
    content_type: str,
    size: int,
    *,
    is_public: bool,
    storage: ObjectStorage | None = None,
) -> UploadTicket:
    """Create a pending media item and a presigned PUT URL for it."""
    storage = storage or get_storage()
    media = _new_media(filename, content_type, size, is_public)
    presigned = storage.presign_put(_bucket(media), media.object_key, content_type, UPLOAD_URL_TTL)
    return UploadTicket(media=media, upload=presigned)


def complete_upload(media_id: int, *, storage: ObjectStorage | None = None) -> Media:
    """Confirm the object is in the bucket with the promised type and size, then mark it done."""
    storage = storage or get_storage()
    media = Media.objects.get(pk=media_id)
    if media.is_complete:
        return media
    stored = storage.head(_bucket(media), media.object_key)
    if stored is None:
        raise InvalidUpload("업로드된 파일을 찾을 수 없습니다")
    if stored.content_type != media.content_type or stored.size != media.size:
        storage.delete(_bucket(media), media.object_key)
        media.delete()
        raise InvalidUpload("업로드된 파일이 약속한 형식·크기와 다릅니다")
    media.uploaded_at = timezone.now()
    media.save(update_fields=["uploaded_at"])
    read_image_size(media, storage=storage)
    return media


log = logging.getLogger(__name__)
HEADER_BYTES = 64 * 1024  # enough for the size fields of PNG, GIF, WebP and almost every JPEG
SIZE_READ_SECONDS = 2
SIZE_RETRY_SECONDS = 3600


def read_image_size(
    media: Media, *, storage: ObjectStorage | None = None, timeout: float | None = None
) -> tuple[int, int] | None:
    """Read an image's width and height from the first bytes of its object and save them.

    Never raises: an unknown format, a storage error or a timeout leave the size empty (#123)."""
    if media_kind(media.content_type) != "image":
        return None
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        storage = storage or get_storage()
        head = pool.submit(
            storage.read_head, _bucket(media), media.object_key, HEADER_BYTES
        ).result(timeout=SIZE_READ_SECONDS if timeout is None else timeout)
    except Exception as exc:  # best effort: includes StorageNotConfigured and the timeout
        log.warning("image size not read for media %s: %r", media.pk, exc)
        return None
    finally:
        pool.shutdown(wait=False)
    size = image_size(head)
    if size is not None:
        media.width, media.height = size
        media.save(update_fields=["width", "height"])
    return size


# Recommended cover size (#133). The detail page shows the cover across the reading column plus
# its 80px wings (frontend/src/styles.css `.page.post` --post-column/--post-wide, about 900px at
# desktop widths) with `max-height: 80vh` and `object-fit: contain` (sandcorp-design
# `.sc-prose-cover`): a squarer image is capped by that height and leaves empty sides. At 2:1 or
# wider the image is at most half as tall as it is wide, so it fills the width on any screen;
# 1800px is twice the column, enough for a high-density screen.
COVER_MIN_WIDTH = 1800
COVER_MIN_RATIO = 2.0


def cover_size_warning(media: Media | None) -> str | None:
    """A sentence when a cover image is narrower or squarer than recommended, else None.
    Unknown sizes pass silently: a cover is never refused for its size."""
    if media is None or not (media.width and media.height):
        return None
    if media.width >= COVER_MIN_WIDTH and media.width / media.height >= COVER_MIN_RATIO:
        return None
    return (
        f"대표 이미지 {media.width}x{media.height}(미디어 {media.pk})는 권장보다 좁거나 정사각형에 "
        f"가깝습니다. 권장: 가로 {COVER_MIN_WIDTH}px 이상, 가로:세로 {COVER_MIN_RATIO:g}:1 이상"
        "(예: 2400x950). 본문 폭을 다 채우지 못하고 양옆이 빌 수 있습니다. 저장은 되었습니다."
    )


def fill_missing_size(media: Media) -> tuple[int, int] | None:
    """The image's size for a public page's preview tags. A media item uploaded before sizes
    were stored is read once here; a failed read is not retried for an hour (#123)."""
    if media.width and media.height:
        return media.width, media.height
    retry_key = f"media:size-retry:{media.pk}"
    if media_kind(media.content_type) != "image" or cache.get(retry_key):
        return None
    size = read_image_size(media)
    if size is None:
        cache.set(retry_key, 1, SIZE_RETRY_SECONDS)
    return size


def upload(
    filename: str,
    content_type: str,
    data: bytes,
    *,
    is_public: bool,
    storage: ObjectStorage | None = None,
) -> Media:
    """Store bytes the server already has (Django admin) and mark the media complete."""
    storage = storage or get_storage()
    media = _new_media(filename, content_type, len(data), is_public)
    try:
        storage.put(_bucket(media), media.object_key, data, content_type)
    except Exception:
        media.delete()
        raise
    return complete_upload(media.pk, storage=storage)


def list_media(*, public_only: bool = False, complete_only: bool = True) -> list[Media]:
    items = Media.objects.all()
    if public_only:
        items = items.filter(is_public=True)
    if complete_only:
        items = items.filter(uploaded_at__isnull=False)
    return list(items)


def public_url(media: Media, *, storage: ObjectStorage | None = None) -> str | None:
    """The public URL of a finished public media item; None for private, unfinished or when
    storage is not configured."""
    if not (media.is_public and media.is_complete):
        return None
    try:
        return (storage or get_storage()).public_url(media.object_key)
    except StorageNotConfigured:
        return None


class MediaInUse(Rejected):
    """The media cannot be deleted: published revisions or live pages still show it."""


@dataclass(frozen=True)
class MediaUsage:
    """Where one media item is used. `revisions` are document numbers (published or revoked: they
    never change), `drafts` are proposal addresses and draft blog posts (still editable), `pages`
    are live portfolio items, published blog posts and the profile."""

    revisions: tuple[str, ...] = ()
    drafts: tuple[str, ...] = ()
    pages: tuple[str, ...] = ()

    @property
    def blocks_delete(self) -> bool:
        return bool(self.revisions or self.pages)

    @property
    def is_used(self) -> bool:
        return bool(self.revisions or self.drafts or self.pages)

    def refusal(self) -> str:
        parts = []
        if self.revisions:
            parts.append("발행 리비전 " + ", ".join(self.revisions))
        if self.pages:
            parts.append("페이지 " + ", ".join(self.pages))
        return "다음에서 쓰고 있어 지울 수 없습니다: " + " / ".join(parts)


def usage_of(media_ids: Iterable[int]) -> dict[int, MediaUsage]:
    """Where each media item is used. One pass over revisions, proposals, portfolio, blog posts and
    profile     however many ids are asked, so a bulk delete costs the same as a single one."""
    keys = dict(Media.objects.filter(pk__in=set(media_ids)).values_list("object_key", "pk"))
    found: dict[int, dict[str, list[str]]] = {
        pk: {"revisions": [], "drafts": [], "pages": []} for pk in keys.values()
    }

    def note(kind: str, label: str, document: dict[str, JSON], cover_id: int | None = None) -> None:
        refs = media_refs(document)
        hit = {pk for pk in refs.ids if pk in found}
        hit |= {keys[k] for k in refs.public_keys if k in keys}
        if cover_id in found:
            hit.add(cover_id)
        for pk in hit:
            found[pk][kind].append(label)

    for number, document in ProposalRevision.objects.values_list("doc_number", "document"):
        note("revisions", number, document)
    for slug, document in Proposal.objects.values_list("slug", "document"):
        note("drafts", slug, document)
    for title, cover_id, body in PortfolioItem.objects.values_list("title", "cover_id", "body"):
        note("pages", f"포트폴리오 「{title}」", body, cover_id)
    posts = BlogPost.objects.values_list("title", "status", "cover_id", "body")
    for title, status, cover_id, body in posts:
        kind = "pages" if status == BlogPost.Status.PUBLISHED else "drafts"
        note(kind, f"블로그 「{title}」", body, cover_id)
    for name, cover_id, figure_id, card_id in Service.objects.values_list(
        "name", "cover_id", "figure_id", "card_id"
    ):
        for image_id in (cover_id, figure_id, card_id):
            if image_id in found:
                found[image_id]["pages"].append(f"서비스 「{name}」")
    profile = SiteProfile.objects.first()
    if profile is not None:
        for field in SiteProfile.DOCUMENT_FIELDS:
            note("pages", "회사 프로필", getattr(profile, field))
    return {
        pk: MediaUsage(
            tuple(dict.fromkeys(f["revisions"])),
            tuple(dict.fromkeys(f["drafts"])),
            tuple(dict.fromkeys(f["pages"])),
        )
        for pk, f in found.items()
    }


def delete_media(media: Media, *, storage: ObjectStorage | None = None) -> None:
    """Delete the bucket object and the row. Refused while a published revision or a live page
    uses it; a media item only drafts use may go (the draft then shows it as no longer served)."""
    usage = usage_of([media.pk]).get(media.pk, MediaUsage())
    if usage.blocks_delete:
        raise MediaInUse.at("media", usage.refusal())
    (storage or get_storage()).delete(_bucket(media), media.object_key)
    media.delete()


def private_url(
    media: Media, *, storage: ObjectStorage | None = None, download: bool = False
) -> str | None:
    """A presigned GET URL (PRIVATE_URL_TTL) for a finished media item of either bucket. Only for
    a reader the caller has already let in (proposal session, signed preview)."""
    if not media.is_complete:
        return None
    try:
        storage = storage or get_storage()
    except StorageNotConfigured:
        return None
    name = media.original_filename if download else None
    return storage.presign_get(
        _bucket(media), media.object_key, PRIVATE_URL_TTL, download_name=name
    )


@dataclass(frozen=True)
class _Ref:
    """One media reference inside a document: entry[id_key] is the media id, entry[url_key] is
    where the server writes the URL when serving."""

    entry: dict[str, JSON]
    id_key: str
    url_key: str

    @property
    def media_id(self) -> int | None:
        value = self.entry.get(self.id_key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None


def _refs(document: dict[str, JSON]) -> list[_Ref]:
    refs: list[_Ref] = []
    for tab in _list(document.get("tabs")):
        for raw in _list(_dict(tab).get("blocks")):
            block = _dict(raw)
            kind = block.get("type")
            if kind == "gallery":
                refs += [_Ref(_dict(i), "media_id", "url") for i in _list(block.get("images"))]
            elif kind == "audio-compare":
                tracks = [block.get("original"), *_list(block.get("tracks"))]
                refs += [_Ref(_dict(t), "media_id", "url") for t in tracks]
            elif kind == "video":
                refs.append(_Ref(block, "media_id", "url"))
                refs.append(_Ref(block, "poster_media_id", "poster_url"))
    return refs


@dataclass(frozen=True)
class MediaRefs:
    ids: set[int]  # media ids named by blocks
    public_keys: set[str]  # object keys of public URLs frozen into the document (case-ref covers)


def media_refs(document: dict[str, JSON]) -> MediaRefs:
    """Every media a stored document depends on: the one place that knows which block fields
    hold media. A case-ref's frozen `cover_url` counts: deleting that object breaks the image."""
    keys: set[str] = set()
    for tab in _list(document.get("tabs")):
        for raw in _list(_dict(tab).get("blocks")):
            block = _dict(raw)
            if block.get("type") != "case-ref":
                continue
            for item in _list(block.get("items")):
                url = _dict(_dict(item).get("case")).get("cover_url")
                if isinstance(url, str) and url:
                    keys.add(url.rsplit("/", 1)[-1])  # keys never contain a slash
    return MediaRefs({r.media_id for r in _refs(document) if r.media_id is not None}, keys)


def referenced_media_ids(document: dict[str, JSON]) -> set[int]:
    return media_refs(document).ids


def resolve_document(document: dict[str, JSON], *, private: bool = False) -> dict[str, JSON]:
    """A copy of a stored document with each media reference's URL filled in.

    Public media gets its public URL. Private media gets a short-lived presigned URL only when
    `private` (the caller checked the proposal session or preview link); otherwise none.
    References whose media is gone get no URL, and the renderers say so or skip them.
    """
    resolved = copy.deepcopy(document)
    refs = _refs(resolved)
    ids = {ref.media_id for ref in refs if ref.media_id is not None}
    media = {m.pk: m for m in Media.objects.filter(pk__in=ids)}
    try:
        storage = get_storage() if media else None
    except StorageNotConfigured:
        storage = None  # the site still renders; media without a url is skipped
    for ref in refs:
        found = media.get(ref.media_id) if ref.media_id is not None else None
        if not (found and storage):
            continue
        if found.is_public:
            ref.entry[ref.url_key] = public_url(found, storage=storage)
        elif private:
            ref.entry[ref.url_key] = private_url(found, storage=storage)
    return resolved


def document_media_url(
    document: dict[str, JSON], media_id: int, *, download: bool = False
) -> str | None:
    """A fresh URL for media the document refers to, or None (not referenced by this document,
    gone, unfinished). The caller has checked that the reader may see `document`."""
    if media_id not in referenced_media_ids(document):
        return None
    found = Media.objects.filter(pk=media_id).first()
    if found is None:
        return None
    if found.is_public and not download:
        return public_url(found)
    return private_url(found, download=download)


def _list(value: JSON) -> list[JSON]:
    return value if isinstance(value, list) else []


def _dict(value: JSON) -> dict[str, JSON]:
    return value if isinstance(value, dict) else {}
