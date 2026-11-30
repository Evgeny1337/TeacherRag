import os

from django.http.request import HttpRequest
from ninja.security import APIKeyHeader


class ApiKeyAuth(APIKeyHeader):
    auth_key = os.environ.get("UPDATE_SECRET")
    param_name = "X-Api-Key"

    def authenticate(self, request: HttpRequest, key: str | None = None):
        if self.auth_key and key == self.auth_key:
            return key
        return None
