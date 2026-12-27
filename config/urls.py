from django.contrib import admin
from django.urls import include, path

from crm.views.acceso import entrar_en_admin

handler500 = "crm.seguridad.error_500"

urlpatterns = [
    path("admin/login/", entrar_en_admin),
    path("admin/", admin.site.urls),
    path("", include("crm.urls")),
]
