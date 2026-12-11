"""All error responses have the same shape:
{"success": false, "message": "...", "errors": [{"field": "...", "message": "..."}]}
"""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

# replaces the framework's own short messages
DEFAULT_MESSAGES = {
    "Not authenticated": "Please log in to continue.",
    "Not Found": "The requested resource was not found.",
    "Method Not Allowed": "This action is not allowed.",
}

PATTERN_MESSAGES = {
    "country_code": "Enter a valid country code, for example +91.",
    "phone_number": "Enter a valid phone number using digits only.",
    "country": "Enter a 2-letter country code, for example IN.",
    "name": "Use lowercase letters, numbers or underscores (2 to 30 characters).",
}


def error_response(status: int, message: str, errors: list | None = None, headers=None):
    return JSONResponse({"success": False, "message": message, "errors": errors or []},
                        status_code=status, headers=headers)


def field_error(error: dict) -> dict:
    location = error.get("loc", ())
    field = location[-1] if len(location) > 1 and isinstance(location[-1], str) else None
    label = field.replace("_", " ").capitalize() if field else "Request"
    kind = error.get("type", "")
    context = error.get("ctx", {})

    if kind == "json_invalid":
        field, message = None, "The request body is not valid JSON."
    elif kind == "missing":
        message = f"{label} is required."
    elif kind == "string_too_short":
        message = f"{label} must be at least {context['min_length']} characters."
    elif kind == "string_too_long":
        message = f"{label} must be at most {context['max_length']} characters."
    elif kind == "string_pattern_mismatch":
        message = PATTERN_MESSAGES.get(field, f"{label} is not in the correct format.")
    elif kind in ("greater_than_equal", "less_than_equal"):
        low, high = (0, 99) if field == "jersey_number" else (None, None)
        message = (f"{label} must be between {low} and {high}." if low is not None
                   else f"{label} is not valid.")
    elif kind == "literal_error":
        message = f"Please select a valid {label.lower()}."
    elif kind == "extra_forbidden":
        message = f"{label} cannot be changed here."
    elif field == "email":
        message = "Please enter a valid email address."
    else:
        message = f"{label} is not valid."
    if kind == "value_error" and field and "password" in field:
        message = "Password is too long."
    return {"field": field, "message": message}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        message = DEFAULT_MESSAGES.get(error.detail, str(error.detail))
        return error_response(error.status_code, message, headers=error.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        errors = [field_error(e) for e in error.errors()]
        return error_response(422, errors[0]["message"], errors)

    @app.exception_handler(Exception)
    async def server_error(request: Request, error: Exception):
        # the real error is still printed in the server log
        return error_response(500, "Something went wrong on our side. Please try again.")
