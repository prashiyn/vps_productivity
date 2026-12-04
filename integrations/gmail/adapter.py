"""Gmail adapter — domain-wide delegation, gmail.readonly (MVP)."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"

# Second element of get_message(): None = success, else failure class for retry logic.
GmailFetchError = Literal["not_found", "transient"]
GmailFetchResult = tuple[dict[str, Any] | None, GmailFetchError | None]


class GmailAdapter(ABC):
    """Interface for mailbox-scoped Gmail access."""

    @abstractmethod
    def list_new_messages(
        self, mailbox: str, history_id: str | None
    ) -> tuple[list[str], str | None]:
        """Return (gmail_message_ids, new_history_id) for incremental pull."""

    @abstractmethod
    def get_message(self, mailbox: str, message_id: str) -> GmailFetchResult:
        """Fetch a full message payload (Gmail API format=full).

        Returns (message, None) on success, or (None, "not_found"|"transient") on failure.
        """

    @abstractmethod
    def get_attachment(self, mailbox: str, message_id: str, attachment_id: str) -> bytes:
        """Download a single attachment body."""


class NullGmailAdapter(GmailAdapter):
    """No-op when credentials are missing or unreadable."""

    def list_new_messages(
        self, mailbox: str, history_id: str | None
    ) -> tuple[list[str], str | None]:
        logger.warning("Gmail credentials missing; skipping list for %s", mailbox)
        return [], history_id

    def get_message(self, mailbox: str, message_id: str) -> GmailFetchResult:
        return None, "transient"

    def get_attachment(self, mailbox: str, message_id: str, attachment_id: str) -> bytes:
        return b""


class WorkspaceGmailAdapter(GmailAdapter):
    """Service-account adapter with domain-wide delegation (impersonate mailbox)."""

    def __init__(self, credentials_path: Path, bootstrap_query: str | None = None) -> None:
        self._credentials_path = credentials_path
        self._bootstrap_query = bootstrap_query
        self._clients: dict[str, Any] = {}

    def _bootstrap_query_value(self) -> str:
        if self._bootstrap_query:
            return self._bootstrap_query
        from app.core.config import get_settings

        return get_settings().gmail_bootstrap_query or "newer_than:365d"

    def _service(self, mailbox: str):
        if mailbox in self._clients:
            return self._clients[mailbox]
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds = service_account.Credentials.from_service_account_file(
            str(self._credentials_path),
            scopes=[GMAIL_READONLY_SCOPE],
        )
        delegated = creds.with_subject(mailbox)
        service = build("gmail", "v1", credentials=delegated, cache_discovery=False)
        self._clients[mailbox] = service
        return service

    def list_new_messages(
        self, mailbox: str, history_id: str | None
    ) -> tuple[list[str], str | None]:
        try:
            service = self._service(mailbox)
            if history_id:
                return self._list_via_history(service, mailbox, history_id)
            return self._bootstrap_list(service, mailbox)
        except Exception:
            logger.exception("Gmail list_new_messages failed for %s", mailbox)
            return [], history_id

    def _bootstrap_list(self, service, mailbox: str) -> tuple[list[str], str | None]:
        profile = service.users().getProfile(userId="me").execute()
        new_history_id = str(profile.get("historyId") or "") or None
        query = self._bootstrap_query_value()
        message_ids: list[str] = []
        page_token: str | None = None
        while True:
            resp = (
                service.users()
                .messages()
                .list(
                    userId="me",
                    q=query,
                    pageToken=page_token,
                    maxResults=100,
                )
                .execute()
            )
            for m in resp.get("messages") or []:
                mid = m.get("id")
                if mid:
                    message_ids.append(mid)
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        logger.info(
            "Gmail bootstrap for %s: q=%r messages=%d historyId=%s",
            mailbox,
            query,
            len(message_ids),
            new_history_id,
        )
        return message_ids, new_history_id

    def _list_via_history(
        self, service, mailbox: str, history_id: str
    ) -> tuple[list[str], str | None]:
        from googleapiclient.errors import HttpError

        message_ids: list[str] = []
        new_history_id = history_id
        page_token: str | None = None
        try:
            while True:
                resp = (
                    service.users()
                    .history()
                    .list(
                        userId="me",
                        startHistoryId=history_id,
                        historyTypes=["messageAdded"],
                        pageToken=page_token,
                    )
                    .execute()
                )
                for record in resp.get("history") or []:
                    for added in record.get("messagesAdded") or []:
                        msg = added.get("message") or {}
                        mid = msg.get("id")
                        if mid:
                            message_ids.append(mid)
                if "historyId" in resp:
                    new_history_id = str(resp["historyId"])
                page_token = resp.get("nextPageToken")
                if not page_token:
                    break
        except HttpError as exc:
            if exc.resp is not None and exc.resp.status == 404:
                logger.warning(
                    "Gmail historyId %s expired for %s; bootstrapping", history_id, mailbox
                )
                return self._bootstrap_list(service, mailbox)
            raise
        # de-dupe while preserving order
        seen: set[str] = set()
        unique: list[str] = []
        for mid in message_ids:
            if mid not in seen:
                seen.add(mid)
                unique.append(mid)
        return unique, new_history_id

    def get_message(self, mailbox: str, message_id: str) -> GmailFetchResult:
        from googleapiclient.errors import HttpError

        try:
            service = self._service(mailbox)
            msg = (
                service.users()
                .messages()
                .get(userId="me", id=message_id, format="full")
                .execute()
            )
            return msg, None
        except HttpError as exc:
            status = exc.resp.status if exc.resp is not None else None
            if status == 404:
                logger.info(
                    "Gmail get_message not_found %s/%s", mailbox, message_id
                )
                return None, "not_found"
            logger.exception(
                "Gmail get_message transient HttpError %s/%s status=%s",
                mailbox,
                message_id,
                status,
            )
            return None, "transient"
        except Exception:
            logger.exception("Gmail get_message failed %s/%s", mailbox, message_id)
            return None, "transient"

    def get_attachment(self, mailbox: str, message_id: str, attachment_id: str) -> bytes:
        import base64

        try:
            service = self._service(mailbox)
            resp = (
                service.users()
                .messages()
                .attachments()
                .get(userId="me", messageId=message_id, id=attachment_id)
                .execute()
            )
            data = resp.get("data") or ""
            return base64.urlsafe_b64decode(data.encode("utf-8"))
        except Exception:
            logger.exception(
                "Gmail get_attachment failed %s/%s/%s", mailbox, message_id, attachment_id
            )
            return b""


def resolve_credentials_path(path_str: str | None = None) -> Path:
    from app.core.config import get_settings

    raw = path_str or get_settings().gmail_credentials_path
    path = Path(raw)
    candidates = [
        path,
        Path("/app") / raw,
        Path("/app/config") / Path(raw).name,
        Path.cwd() / raw,
        Path.cwd().parent / raw,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return path


def get_gmail_adapter(credentials_path: str | None = None) -> GmailAdapter:
    from app.core.config import get_settings

    settings = get_settings()
    path = resolve_credentials_path(credentials_path)
    if not path.is_file():
        logger.warning("Gmail credentials not found at %s; using null adapter", path)
        return NullGmailAdapter()
    return WorkspaceGmailAdapter(path, bootstrap_query=settings.gmail_bootstrap_query)
