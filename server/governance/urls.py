from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

from core.client_download import download_client, download_wheel, index_project, index_root


def health(_request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("healthz", health),
    path("download/agov.pyz", download_client),
    path("download/<str:filename>", download_wheel),
    path("simple/", index_root),
    path("simple/<str:project>/", index_project),
    path("django-admin/", admin.site.urls),
    path("api/", include("core.urls")),
]
