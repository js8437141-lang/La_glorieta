from django.urls import path
from . import roles, views as v
urlpatterns = [
    path("", v.inicio, name="inicio"),
    path("favicon.ico", v.favicon, name="favicon"),
    path("novedades/", v.novedades, name="novedades"),
    path("registro/", v.registro, name="registro"),
    path("ingresar/", v.ingresar, name="ingresar"),
    path("salir/", v.salir, name="salir"),
    path("publicar/", v.publicar, name="publicar"),
    path("publicar-novedad/", v.publicar_novedad, name="publicar_novedad"),
    path("editar-evento/<str:eid>/", v.publicar, name="editar_evento"),
    path("editar-novedad/<str:nid>/", v.publicar_novedad, name="editar_novedad"),
    path("img/<slug:iid>/", v.imagen, name="imagen"),
    path("panel/", roles.panel, name="panel"),
    path("proponer/", roles.proponer, name="proponer"),
    path("fotos/<str:tabla>/<str:id_>/", v.subir_fotos, name="subir_fotos"),
    path("gestionar/", v.gestionar, name="gestionar"),
    path("inscriptos/<str:eid>/", v.inscriptos, name="inscriptos"),
    path("inscriptos/<str:eid>/csv/", v.inscriptos_csv, name="inscriptos_csv"),
    path("evento/<str:eid>/", v.evento, name="evento"),
    path("mis-entradas/", v.mis_entradas, name="mis_entradas"),
    path("seccion/<slug:slug>/", v.seccion, name="seccion"),
]
