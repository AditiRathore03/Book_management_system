class AppError(Exception):
    """Base for all application errors that map to a machine-readable error code.

    The frontend branches on `error.code`, never on message text — see README Part 3
    notes on the stock-out UI state.
    """

    status_code: int = 400
    code: str = "APP_ERROR"

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class ValidationAppError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"


class EmailTakenError(AppError):
    status_code = 409
    code = "EMAIL_TAKEN"


class InvalidCredentialsError(AppError):
    status_code = 401
    code = "INVALID_CREDENTIALS"


class TokenExpiredError(AppError):
    status_code = 401
    code = "TOKEN_EXPIRED"


class TokenInvalidError(AppError):
    status_code = 401
    code = "TOKEN_INVALID"


class RefreshReusedError(AppError):
    status_code = 401
    code = "REFRESH_REUSED"


class BookNotFoundError(AppError):
    status_code = 404
    code = "BOOK_NOT_FOUND"


class UserNotFoundError(AppError):
    status_code = 404
    code = "USER_NOT_FOUND"


class OutOfStockError(AppError):
    status_code = 409
    code = "OUT_OF_STOCK"


class AlreadyReservedError(AppError):
    status_code = 409
    code = "ALREADY_RESERVED"


class DuplicateReviewError(AppError):
    status_code = 409
    code = "DUPLICATE_REVIEW"


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"

    # Base class for all custom application errors

# Invalid request data

# Email already exists

# Incorrect email or password

# Access token has expired

# Invalid or tampered JWT token

# Refresh token has already been used

# Requested book not found

# Requested user not found

# Book is out of stock

# User has already reviewed this book

# User is not authorized to perform this action
