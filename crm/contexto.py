from django.conf import settings
from django.utils import timezone

from .models import Plazo
from .services import ia


def general(request):
    """Datos que necesitan todas las pantallas."""
    if not request.user.is_authenticated:
        return {"nombre_app": settings.NOMBRE_APP}
    return {
        "nombre_app": settings.NOMBRE_APP,
        "ia_disponible": ia.disponible(),
        "max_subida_mb": settings.MAX_SUBIDA_MB,
        "plazos_vencidos": Plazo.objects.de(request.user).pendientes().filter(vence__lt=timezone.localdate()).count(),
    }
