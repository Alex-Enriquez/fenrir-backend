from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path, include
from rest_framework.authtoken.views import obtain_auth_token
from perfil.views import MiPerfilView, RegistroView, LoginConLimiteView
from perfil.vistas_solicitudes import NotificacionesView, ResolverSolicitudView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('api.urls')),
    path('api/auth/login/', LoginConLimiteView.as_view()),
    path('api/perfil/', MiPerfilView.as_view()),
    path('api/auth/registro/', RegistroView.as_view()),
    path('api/notificaciones/', NotificacionesView.as_view()),
    path('api/solicitudes-acceso/<int:pk>/<str:accion>/', ResolverSolicitudView.as_view()),
]

# En desarrollo (runserver) Django sirve las fotos; en el servidor las sirve nginx.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
