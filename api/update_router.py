import json
from http import HTTPStatus
from pathlib import Path as PathLib

from django.http import HttpRequest, FileResponse
from ninja import Router, Status

from api.auth import ApiKeyAuth
from api.schemas import DetailResponseSchema, UpdateInfoSchema

update_router = Router(auth=ApiKeyAuth())


@update_router.get(
    "/info",
    response={
        HTTPStatus.OK: UpdateInfoSchema,
        HTTPStatus.NOT_FOUND: DetailResponseSchema,
        HTTPStatus.BAD_REQUEST: DetailResponseSchema,
        HTTPStatus.UNAUTHORIZED: DetailResponseSchema,
    },
)
def info(request: HttpRequest):
    target_file = PathLib("/var/www/updates/about.json")
    if not target_file.exists():
        return Status(HTTPStatus.NOT_FOUND, {"detail": "about.json не найден"})
    try:
        date = json.loads(target_file.read_text(encoding="utf-8"))["date"]
    except (json.JSONDecodeError, KeyError, OSError, TypeError):
        return Status(
            HTTPStatus.BAD_REQUEST,
            {"detail": "Не удалось прочитать дату обновления"},
        )
    return Status(HTTPStatus.OK, {"date": date})


#TODO X-Accel-Redirect на nginx
@update_router.get(
    "/download",
    response={
        HTTPStatus.NOT_FOUND: DetailResponseSchema,
        HTTPStatus.UNAUTHORIZED: DetailResponseSchema,
    }
)
def update(request: HttpRequest):
    target_file = PathLib("/var/www/updates/TeacherAgent.zip")
    if not target_file.exists():
        return Status(HTTPStatus.NOT_FOUND, {"detail": "Приложение не найдено"})
    return FileResponse(
        open(target_file, "rb"),
        content_type="application/zip",
        as_attachment=True,
        filename="TeacherAgent.zip",
    )

