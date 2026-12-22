"""Errors that carry a message for the UI. Messages are German because the UI is."""


class AppError(Exception):
    status_code = 500

    def __init__(self, message: str, *, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


class NotFound(AppError):
    status_code = 404


class Conflict(AppError):
    status_code = 409


class Invalid(AppError):
    status_code = 422


class Unauthorized(AppError):
    status_code = 401


class Forbidden(AppError):
    status_code = 403


class UpstreamError(AppError):
    """Spotify or YouTube could not be reached or answered unexpectedly."""

    status_code = 502


class Unavailable(AppError):
    status_code = 503


class ResolveFailed(AppError):
    """No acceptable YouTube video was found for a track."""

    status_code = 409


class DownloadFailed(AppError):
    status_code = 502
