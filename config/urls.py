from django.contrib import admin
from django.urls import include, path

from crm.views.acceso import entrar_en_admin

urlpatterns = [
    path("admin/login/", entrar_en_admin),
    path("admin/", admin.site.urls),
    path("", include("crm.urls")),
]
