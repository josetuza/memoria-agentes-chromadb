import base64
import json
import os
import time
import traceback
from datetime import datetime
from typing import Optional

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
import chromadb

# ── Soporte opcional para extracción de texto de PDFs ──────
try:
    import pypdf
    PDF_DISPONIBLE = True
except ImportError:
    PDF_DISPONIBLE = False


#  CONFIGURACIÓN

CHROMA_PATH = "./chroma_data"   # Carpeta donde ChromaDB persiste los datos en disco


#  APLICACIÓN FASTAPI

app = FastAPI(
    title=" Memoria de Agentes",
    description=(
        "Servicio web para guardar y recuperar información de agentes usando ChromaDB.\n\n"
        "**Clientes disponibles:**\n"
        "- `python guardar.py`    → guarda texto o archivos\n"
        "- `python consultar.py`  → consulta y descarga datos"
    ),
    version="2.0.0"
)


#  CONEXIÓN A CHROMADB

def get_collection():
    """
    Retorna la colección de ChromaDB.
    Se conecta de forma persistente los datos sobreviven reinicios del servidor.
    Reintenta hasta 3 veces si hay error de conexión.
    """
    for intento in range(1, 4):
        try:
            client = chromadb.PersistentClient(path=CHROMA_PATH)
            return client.get_or_create_collection(
                name="agentes_memoria",
                metadata={"descripcion": "Memoria persistente de agentes"}
            )
        except Exception as e:
            if intento < 3:
                time.sleep(1)
            else:
                raise RuntimeError(f"ChromaDB no disponible tras 3 intentos: {e}")


def ejecutar_con_reintento(fn, intentos=3):
    """
    Ejecuta la función fn con hasta `intentos` reintentos automáticos.
    Usa backoff progresivo espera 1s, luego 2s entre intentos.
    Lanza RuntimeError si todos los intentos fallan.
    """
    ultimo_error = None
    for i in range(1, intentos + 1):
        try:
            return fn()
        except Exception as e:
            ultimo_error = e
            print(f"  [Intento {i}/{intentos}] Error: {e}")
            if i < intentos:
                time.sleep(i)
    raise RuntimeError(f"Falló tras {intentos} intentos. Último error: {ultimo_error}")


#  PROCESAMIENTO DE ARCHIVOS

def extraer_texto_pdf(contenido_bytes: bytes) -> str:
    """
    Extrae el texto de un PDF para indexarlo en ChromaDB.
    Permite hacer búsqueda semántica sobre el contenido del PDF.
    Requiere tener instalado pypdf.
    """
    if not PDF_DISPONIBLE:
        return "[PDF cargado — instala pypdf para búsqueda semántica]"
    try:
        import io
        reader = pypdf.PdfReader(io.BytesIO(contenido_bytes))
        texto = "".join(p.extract_text() or "" for p in reader.pages)
        return texto.strip() or "[PDF sin texto extraíble]"
    except Exception as e:
        return f"[Error extrayendo texto: {e}]"


def procesar_archivo(datos: bytes, nombre: str, mime: str) -> dict:
    """
    Procesa el archivo recibido según su extensión:
      - Extrae texto para indexación semántica en ChromaDB
      - Guarda el archivo completo en base64 para recuperarlo íntegro

    Retorna un dict con:
      texto_indexable : texto que ChromaDB convierte en vector para búsqueda
      archivo_b64     : el archivo original codificado en base64
      tipo_dato       : tipo detectado (pdf, texto, json, binario, etc.)
      nombre_archivo  : nombre original del archivo
      tamano_bytes    : peso del archivo
    """
    ext = nombre.lower().rsplit(".", 1)[-1] if "." in nombre else ""
    b64 = base64.b64encode(datos).decode("utf-8")

    if ext == "pdf" or "pdf" in mime:
        return {"texto_indexable": extraer_texto_pdf(datos), "archivo_b64": b64,
                "tipo_dato": "pdf", "nombre_archivo": nombre, "tamano_bytes": len(datos)}
    elif ext in ("txt", "md", "csv", "log"):
        return {"texto_indexable": datos.decode("utf-8", errors="replace"), "archivo_b64": b64,
                "tipo_dato": "texto", "nombre_archivo": nombre, "tamano_bytes": len(datos)}
    elif ext == "json":
        return {"texto_indexable": datos.decode("utf-8", errors="replace"), "archivo_b64": b64,
                "tipo_dato": "json", "nombre_archivo": nombre, "tamano_bytes": len(datos)}
    else:
        return {"texto_indexable": f"[Archivo: {nombre}]", "archivo_b64": b64,
                "tipo_dato": ext or "binario", "nombre_archivo": nombre, "tamano_bytes": len(datos)}


#  MODELO PARA RECUPERAR (recibe JSON)

class RecuperarRequest(BaseModel):
    """
    Cuerpo de la petición POST /recuperar.
    Todos los campos son opcionales: puedes combinar los que necesites.
    Si no envías ningún campo retorna todos los documentos (hasta el límite).
    """
    id_documento:          Optional[str]   = Field(None, description="ID exacto del documento")
    id_workflow_agentico:  Optional[str]   = Field(None, description="Filtrar por workflow")
    id_agente:             Optional[str]   = Field(None, description="Filtrar por agente")
    id_tarea:              Optional[str]   = Field(None, description="Filtrar por tarea")
    id_sesion:             Optional[str]   = Field(None, description="Filtrar por sesión")
    importancia_minima:    Optional[float] = Field(None, ge=0.0, le=1.0)
    timestamp_inicio:      Optional[float] = Field(None, description="UNIX timestamp inicio")
    timestamp_fin:         Optional[float] = Field(None, description="UNIX timestamp fin")
    texto_busqueda:        Optional[str]   = Field(None, description="Búsqueda semántica")
    incluir_archivo:       bool            = Field(False, description="Incluir base64 del archivo")
    limite:                int             = Field(10, ge=1, le=100)


#   GUARDAR ARCHIVO

@app.post("/guardar", summary="Guarda un archivo (PDF, TXT, DOCX, imagen, etc.)")
async def guardar_archivo(
    # Metadatos del agente — se envían como campos de formulario
    id_workflow_agentico: str   = Form(...),
    id_agente:            str   = Form(...),
    id_tarea:             str   = Form(...),
    id_sesion:            str   = Form(...),
    importancia:          float = Form(..., ge=0.0, le=1.0),
    id_documento:         Optional[str] = Form(None),
    # El archivo
    archivo: UploadFile = File(..., description="Archivo a guardar")
):
    """
    Guarda cualquier archivo junto con los metadatos del agente.

    - Usa **multipart/form-data** (no JSON puro).
    - El archivo se guarda íntegro en base64 para poder descargarlo después.
    - Si es PDF o TXT también extrae el texto para búsqueda semántica.
    - El cliente guardar.py ya maneja este formato automáticamente.
    """
    try:
        datos = await archivo.read()
        if not datos:
            raise HTTPException(status_code=400, detail={"estado": "error", "mensaje": "El archivo está vacío"})
        info = procesar_archivo(datos, archivo.filename or "sin_nombre", archivo.content_type or "")
        ts   = time.time()
        doc_id = id_documento or f"{id_workflow_agentico}_{id_agente}_{id_tarea}_{int(ts * 1000)}"
        metadatos = {
            "id_workflow_agentico": id_workflow_agentico,
            "id_agente":            id_agente,
            "id_tarea":             id_tarea,
            "id_sesion":            id_sesion,
            "importancia":          importancia,
            "tipo_dato":            info["tipo_dato"],
            "nombre_archivo":       info["nombre_archivo"],
            "tamano_bytes":         info["tamano_bytes"],
            "archivo_b64":          info["archivo_b64"],   # archivo completo guardado aquí
            "timestamp":            ts,
            "fecha_hora":           datetime.fromtimestamp(ts).isoformat()}
        def _guardar():
            col = get_collection()
            col.upsert(ids=[doc_id], documents=[info["texto_indexable"]], metadatas=[metadatos])
            return doc_id
        id_guardado = ejecutar_con_reintento(_guardar)
        # mensaje de guardado visible en la consola del servidor
        print(f"  [GUARDADO] {info['tipo_dato'].upper()} | ID: {id_guardado} | {info['nombre_archivo']}")
        return {
            "estado":       "éxito",
            "mensaje":      f"Archivo '{info['nombre_archivo']}' guardado correctamente",
            "id_documento": id_guardado,
            "tipo_dato":    info["tipo_dato"],
            "tamano_bytes": info["tamano_bytes"],
            "fecha_hora":   datetime.fromtimestamp(ts).isoformat()}
    except HTTPException:
        raise
    except Exception as e:
        print(f"  [ERROR /guardar] {e}")
        raise HTTPException(status_code=500, detail={
            "estado":     "error",
            "mensaje":    "No se pudo guardar el archivo",
            "error":      str(e),
            "traza":      traceback.format_exc(),
            "sugerencia": "Verifica que ChromaDB esté disponible y el archivo no esté corrupto"
        })


#  GUARDAR TEXTO 

@app.post("/guardar-texto", summary="Guarda texto libre o JSON")
async def guardar_texto(
    id_workflow_agentico: str   = Form(...),
    id_agente:            str   = Form(...),
    id_tarea:             str   = Form(...),
    id_sesion:            str   = Form(...),
    importancia:          float = Form(..., ge=0.0, le=1.0),
    tipo_dato:            str   = Form("texto"),
    contenido:            str   = Form(...),
    id_documento:         Optional[str] = Form(None)
):
    """
    Guarda texto libre o JSON.
    El cliente guardar.py llama a este endpoint automáticamente
    cuando el usuario elige guardar texto.
    """
    try:
        ts     = time.time()
        doc_id = id_documento or f"{id_workflow_agentico}_{id_agente}_{id_tarea}_{int(ts * 1000)}"

        metadatos = {
            "id_workflow_agentico": id_workflow_agentico,
            "id_agente":            id_agente,
            "id_tarea":             id_tarea,
            "id_sesion":            id_sesion,
            "importancia":          importancia,
            "tipo_dato":            tipo_dato,
            "nombre_archivo":       "",
            "tamano_bytes":         len(contenido.encode()),
            "archivo_b64":          "",
            "timestamp":            ts,
            "fecha_hora":           datetime.fromtimestamp(ts).isoformat()
        }
        def _guardar():
            col = get_collection()
            col.upsert(ids=[doc_id], documents=[contenido], metadatas=[metadatos])
            return doc_id
        id_guardado = ejecutar_con_reintento(_guardar)
        print(f"  [GUARDADO] {tipo_dato.upper()} | ID: {id_guardado}")
        return {
            "estado":       "éxito",
            "mensaje":      "Texto guardado correctamente",
            "id_documento": id_guardado,
            "fecha_hora":   datetime.fromtimestamp(ts).isoformat()
        }
    except Exception as e:
        print(f"  [ERROR /guardar-texto] {e}")
        raise HTTPException(status_code=500, detail={
            "estado":  "error",
            "mensaje": "No se pudo guardar el texto",
            "error":   str(e),
            "traza":   traceback.format_exc()
        })


#  RECUPERAR

@app.post("/recuperar", summary="Recupera documentos por IDs, fechas o búsqueda semántica")
async def recuperar(req: RecuperarRequest):
    """
    Recupera documentos de ChromaDB combinando cualquier filtro:
      - id_documento        → búsqueda por ID exacto
      - id_workflow / id_agente / id_tarea / id_sesion → filtros por campo
      - timestamp_inicio / timestamp_fin → rango de fechas
      - importancia_minima  → filtro por relevancia
      - texto_busqueda      → búsqueda semántica por similitud vectorial
      - incluir_archivo     → si True incluye el base64 del archivo en la respuesta

    Si no se encuentra nada retorna lista vacía con mensaje claro.
    """
    try:
        #  Búsqueda por ID
        if req.id_documento:
            def _por_id():
                col = get_collection()
                return col.get(ids=[req.id_documento], include=["documents", "metadatas"])

            raw = ejecutar_con_reintento(_por_id)

            if not raw["ids"]:
                return {
                    "estado":          "no_encontrado",
                    "mensaje":         f"No existe ningún documento con ID: '{req.id_documento}'",
                    "total_encontrado": 0,
                    "resultados":      []
                }

            meta = dict(raw["metadatas"][0])
            if not req.incluir_archivo:
                meta.pop("archivo_b64", None)

            print(f"  [CONSULTA] ID exacto: {req.id_documento}")
            return {
                "estado":           "éxito",
                "total_encontrado": 1,
                "resultados": [{
                    "id_documento":  raw["ids"][0],
                    "texto_preview": raw["documents"][0][:400],
                    **meta
                }]
            }

        # Busqueda por id
        condiciones = []
        if req.id_workflow_agentico:
            condiciones.append({"id_workflow_agentico": {"$eq": req.id_workflow_agentico}})
        if req.id_agente:
            condiciones.append({"id_agente": {"$eq": req.id_agente}})
        if req.id_tarea:
            condiciones.append({"id_tarea": {"$eq": req.id_tarea}})
        if req.id_sesion:
            condiciones.append({"id_sesion": {"$eq": req.id_sesion}})
        if req.importancia_minima is not None:
            condiciones.append({"importancia": {"$gte": req.importancia_minima}})
        if req.timestamp_inicio is not None:
            condiciones.append({"timestamp": {"$gte": req.timestamp_inicio}})
        if req.timestamp_fin is not None:
            condiciones.append({"timestamp": {"$lte": req.timestamp_fin}})

        # ChromaDB requiere $and cuando hay más de una condición
        if len(condiciones) == 0:
            filtro_where = None
        elif len(condiciones) == 1:
            filtro_where = condiciones[0]
        else:
            filtro_where = {"$and": condiciones}

        def _consulta():
            col   = get_collection()
            total = col.count()
            if total == 0:
                return None

            # Búsqueda semántica ChromaDB convierte el texto en vector y busca los documentos más cercanos en el espacio vectorial
            if req.texto_busqueda:
                kwargs = {
                    "query_texts": [req.texto_busqueda],
                    "n_results":   min(req.limite, total),
                    "include":     ["documents", "metadatas", "distances"]
                }
                if filtro_where:
                    kwargs["where"] = filtro_where
                return ("semantica", col.query(**kwargs))

            # Búsqueda por filtros directos sobre metadatos
            else:
                kwargs = {
                    "limit":   min(req.limite, total),
                    "include": ["documents", "metadatas"]
                }
                if filtro_where:
                    kwargs["where"] = filtro_where
                return ("filtros", col.get(**kwargs))

        resultado = ejecutar_con_reintento(_consulta)

        if resultado is None:
            return {"estado": "éxito", "total_encontrado": 0, "resultados": [],
                    "mensaje": "La base de datos está vacía"}

        tipo_busqueda, raw = resultado
        resultados = []

        if tipo_busqueda == "semantica":
            for i in range(len(raw["ids"][0])):
                meta = dict(raw["metadatas"][0][i])
                if not req.incluir_archivo:
                    meta.pop("archivo_b64", None)
                resultados.append({
                    "id_documento":  raw["ids"][0][i],
                    "similitud":     round(1 - raw["distances"][0][i], 4),
                    "texto_preview": raw["documents"][0][i][:400],
                    **meta
                })
        else:
            for i in range(len(raw["ids"])):
                meta = dict(raw["metadatas"][i])
                if not req.incluir_archivo:
                    meta.pop("archivo_b64", None)
                resultados.append({
                    "id_documento":  raw["ids"][i],
                    "texto_preview": raw["documents"][i][:400],
                    **meta
                })
        print(f"  [CONSULTA] {tipo_busqueda} → {len(resultados)} resultado(s)")
        if not resultados:
            return {
                "estado":           "no_encontrado",
                "mensaje":          "No se encontraron documentos con esos criterios. Prueba con otros valores.",
                "total_encontrado": 0,
                "resultados":       []
            }
        return {
            "estado":           "éxito",
            "mensaje":          f"Se encontraron {len(resultados)} resultado(s)",
            "total_encontrado": len(resultados),
            "resultados":       resultados
        }
    except Exception as e:
        print(f"  [ERROR /recuperar] {e}")
        raise HTTPException(status_code=500, detail={
            "estado":     "error",
            "mensaje":    "Error al recuperar datos",
            "error":      str(e),
            "traza":      traceback.format_exc(),
            "sugerencia": "Verifica los filtros enviados y que ChromaDB esté disponible"
        })


#  DESCARGAR ARCHIVO ORIGINAL

@app.get("/descargar/{id_documento}", summary="Descarga el archivo original guardado")
async def descargar(id_documento: str):
    """
    Recupera y retorna el archivo binario original (PDF, DOCX, imagen, etc.).
    El cliente consultar.py llama a este endpoint cuando el usuario
    elige descargar un archivo desde la consola.
    """
    try:
        def _obtener():
            col = get_collection()
            return col.get(ids=[id_documento], include=["metadatas"])
        raw = ejecutar_con_reintento(_obtener)
        if not raw["ids"]:
            raise HTTPException(status_code=404, detail={
                "estado":  "no_encontrado",
                "mensaje": f"No existe documento con ID: '{id_documento}'"
            })
        meta      = raw["metadatas"][0]
        b64       = meta.get("archivo_b64", "")
        nombre    = meta.get("nombre_archivo", "archivo")
        if not b64:
            raise HTTPException(status_code=404, detail={
                "estado":  "sin_archivo",
                "mensaje": "Este documento es texto/JSON y no tiene archivo adjunto para descargar"
            })
        print(f"  [DESCARGA] {nombre} | ID: {id_documento}")
        return Response(
            content=base64.b64decode(b64),
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{nombre}"'}
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"  [ERROR /descargar] {e}")
        raise HTTPException(status_code=500, detail={"estado": "error", "error": str(e)})


#  ESTADO DEL SERVIDOR

@app.get("/salud", summary="Estado del servidor y ChromaDB")
async def salud():
    """Verifica que el servidor y ChromaDB estén operativos."""
    try:
        col   = get_collection()
        total = col.count()
        print(f"  [SALUD] OK — {total} documentos en base de datos")
        return {
            "estado":                "operativo",
            "documentos_guardados":  total,
            "soporte_pdf":           PDF_DISPONIBLE,
            "timestamp":             datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(status_code=503, detail={"estado": "no_disponible", "error": str(e)})


# ───────────────────────────────────────────────────────────
#  ARRANQUE DEL SERVIDOR
# ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    print(" Servidor de Memoria de Agentes")
    print(f"  Base de datos: {os.path.abspath(CHROMA_PATH)}")
    print("  Clientes disponibles:")
    print("    python guardar.py    → para guardar datos")
    print("    python consultar.py  → para consultar y descargar")

    # reload=False en producción para no reiniciar ante cambios de archivo
    uvicorn.run("servidor:app", host="0.0.0.0", port=8000, reload=False)