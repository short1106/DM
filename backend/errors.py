"""Errors that carry a message for the UI. Messages are German because the UI is."""


class AppError(Exception):
    """`outage` marks failures of a whole source, as opposed to a single item."""

    status_code = 500
    code: str | None = None
    # This one recording is blocked or was removed, others may still work.
    gone = False

    def __init__(
        self, message: str, *, retry_after: int | None = None, outage: bool = False
    ) -> None:
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after
        self.outage = outage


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


class InviteRequired(Forbidden):
    code = "invite_required"


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            f"Zu viele Anfragen. Versuche es in {retry_after} Sekunden erneut.",
            retry_after=retry_after,
        )


class UpstreamError(AppError):
    """An external source could not be reached or answered unexpectedly."""

    status_code = 502


class Unavailable(AppError):
    status_code = 503


class ResolveFailed(AppError):
    """No source has an acceptable version of a track."""

    status_code = 409


class DownloadFailed(AppError):
    status_code = 502


class BotCheck(DownloadFailed):
    """YouTube wants a sign-in. `code` is `cookies_missing` or `cookies_expired`."""

    def __init__(self, code: str, *, outage: bool, detail: str | None = None) -> None:
        reason, advice = {
            "cookies_missing": (
                "Es sind keine Cookies hinterlegt.",
                "Trage in den Einstellungen ein Browser-Profil oder eine cookies.txt ein.",
            ),
            "cookies_expired": (
                "Die Cookies sind abgelaufen.",
                "Melde dich im Browser-Profil neu bei YouTube an oder ersetze die cookies.txt.",
            ),
        }[code]
        advice = detail or advice
        super().__init__(
            f"YouTube blockiert die Anfrage mit einer Bot-Abfrage. {reason} {advice}",
            outage=outage,
        )
        self.code = code
