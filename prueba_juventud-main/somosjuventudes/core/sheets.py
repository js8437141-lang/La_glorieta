"""Capa de acceso a Google Sheets (cada pestaña = una tabla)."""
import base64, json, threading, uuid
from datetime import datetime
import gspread
from django.conf import settings
from django.core.cache import cache
from google.oauth2.service_account import Credentials

LOCK = threading.Lock()
_book = None
HEADERS = {
    "usuarios": ["id", "nombre", "email", "password", "rol", "creado", "estado", "asignaciones"],
    "secciones": ["id", "nombre", "padre", "estado"],
    "propuestas": ["id", "seccion", "email", "texto", "estado", "creado"],
    "eventos": ["id", "titulo", "categoria", "descripcion", "fecha", "lugar", "precio", "cupos", "imagen", "publicado", "campos", "fotos", "abre", "cierra"],
    "inscripciones": ["id", "evento_id", "email", "cantidad", "total", "fecha", "datos"],
    "imagenes": ["id", "parte", "datos"],
    "novedades": ["id", "titulo", "texto", "fecha", "seccion", "fotos"],
}

def book():
    global _book
    if _book is None:
        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        if settings.GOOGLE_CREDENTIALS_JSON:
            creds = Credentials.from_service_account_info(json.loads(settings.GOOGLE_CREDENTIALS_JSON), scopes=scopes)
        else:
            creds = Credentials.from_service_account_file(settings.GOOGLE_CREDENTIALS_FILE, scopes=scopes)
        libro = gspread.authorize(creds).open_by_key(settings.GOOGLE_SHEET_ID)
        existentes = {w.title for w in libro.worksheets()}
        for nombre, cols in HEADERS.items():  # crea las pestañas que falten
            if nombre not in existentes:
                libro.add_worksheet(nombre, 1000, len(cols)).append_row(cols)
            else:  # si falta alguna columna nueva, se agrega sola al encabezado
                ws = libro.worksheet(nombre)
                actual = ws.row_values(1)
                nuevas = [c for c in cols if c not in actual]
                if nuevas:
                    faltan = len(actual) + len(nuevas) - ws.col_count
                    if faltan > 0:  # primero hay que agrandar la hoja
                        ws.add_cols(faltan)
                    for n, c in enumerate(nuevas, len(actual) + 1):
                        ws.update_cell(1, n, c)
        _book = libro  # solo se guarda si la preparación terminó bien
    return _book

def rows(tabla):
    clave = f"sheet:{tabla}"
    datos = cache.get(clave)
    if datos is None:
        datos = book().worksheet(tabla).get_all_records(numericise_ignore=["all"])
        cache.set(clave, datos, settings.SHEETS_CACHE_SECONDS)
    return datos

def add(tabla, datos):
    datos.setdefault("id", uuid.uuid4().hex[:8])
    datos.setdefault("fecha" if tabla in ("inscripciones", "novedades") else "creado",
                     datetime.now().strftime("%Y-%m-%d %H:%M"))
    book().worksheet(tabla).append_row([str(datos.get(c, "")) for c in HEADERS[tabla]])
    cache.delete(f"sheet:{tabla}")
    return datos

def update(tabla, id_, cambios):
    """Reescribe la fila respetando el orden real de las columnas de la hoja."""
    ws = book().worksheet(tabla)
    cols = ws.row_values(1)
    celda = ws.find(id_, in_column=1)
    if not celda:
        return False
    fila = ws.row_values(celda.row)
    fila += [""] * (len(cols) - len(fila))
    for k, v in cambios.items():
        fila[cols.index(k)] = str(v)
    ws.update(values=[fila], range_name=f"A{celda.row}", value_input_option="RAW")
    cache.delete(f"sheet:{tabla}")
    return True

def fresh(tabla):
    """Lectura directa, sin caché (para verificar cupos)."""
    return book().worksheet(tabla).get_all_records(numericise_ignore=["all"])

def remove(tabla, id_):
    ws = book().worksheet(tabla)
    celda = ws.find(id_, in_column=1)
    if celda:
        ws.delete_rows(celda.row)
    cache.delete(f"sheet:{tabla}")


# ---------- Fotos guardadas dentro de la propia Sheet (pestaña "imagenes") ----------
CHUNK = 45000  # una celda de Google Sheets admite hasta 50.000 caracteres

def guardar_imagenes(lista_b64):
    """Guarda cada foto (base64) cortada en trozos. Devuelve los ids."""
    ids, filas = [], []
    for b64 in lista_b64:
        iid = uuid.uuid4().hex[:12]
        ids.append(iid)
        for n, i in enumerate(range(0, len(b64), CHUNK)):
            filas.append([iid, n, b64[i:i + CHUNK]])
    if filas:
        book().worksheet("imagenes").append_rows(filas, value_input_option="RAW")
        cache.delete("img-col")
    return ids

def leer_imagen(iid):
    """Devuelve los bytes de la foto o None si no existe."""
    ws = book().worksheet("imagenes")
    for intento in (0, 1):
        col = cache.get("img-col") if intento == 0 else None
        if col is None:
            col = ws.col_values(1)
            cache.set("img-col", col, 120)
        filas = [n + 1 for n, v in enumerate(col) if v == iid]
        if not filas:
            continue  # tal vez la lista guardada está vieja: se vuelve a leer
        datos = [r for r in ws.get(f"A{min(filas)}:C{max(filas)}") if len(r) >= 3 and r[0] == iid]
        if len(datos) == len(filas):  # si no coincide, las filas cambiaron de lugar
            datos.sort(key=lambda r: int(r[1]))
            return base64.b64decode("".join(r[2] for r in datos))
    return None

def borrar_imagenes(ids):
    ids = set(ids)
    if not ids:
        return
    ws = book().worksheet("imagenes")
    filas = sorted((n + 1 for n, v in enumerate(ws.col_values(1)) if v in ids), reverse=True)
    grupos = []
    for f in filas:  # junta filas contiguas y borra de abajo hacia arriba
        if grupos and f == grupos[-1][0] - 1:
            grupos[-1][0] = f
        else:
            grupos.append([f, f])
    for a, b in grupos:
        ws.delete_rows(a, b)
    cache.delete("img-col")
