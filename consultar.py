import os
import sys
import time
from datetime import datetime
import requests

# URL base del servidor — cámbiala si el servidor corre en otro host/puerto
SERVIDOR      = "http://localhost:8000"
DESCARGAS_DIR = "./descargas"   # carpeta local donde se guardan los archivos descargados


# ───────────────────────────────────────────────────────────
#  HELPERS DE CONSOLA
# ───────────────────────────────────────────────────────────

def separador(titulo=""):
    ancho = 60
    if titulo:
        print(f"\n{'─' * 3} {titulo} {'─' * (ancho - len(titulo) - 5)}")
    else:
        print("─" * ancho)


def verificar_servidor():
    """
    Verifica que el servidor esté corriendo y muestra cuántos documentos hay.
    Si no responde, informa al usuario y termina el programa.
    """
    try:
        r     = requests.get(f"{SERVIDOR}/salud", timeout=5)
        datos = r.json()
        total = datos.get("documentos_guardados", 0)
        print(f"  Servidor conectado | Documentos disponibles: {total}")
        if total == 0:
            print("    La base de datos está vacía.")
        return total > 0
    except requests.exceptions.ConnectionError:
        print(f"   No se puede conectar al servidor en {SERVIDOR}")
        print("    Asegúrate que el servidor servidor.py esté corriendo")
        return False



#  MOSTRAR RESULTADO

def mostrar_resultado(indice, doc):
    """
    Imprime en consola la información de un documento encontrado.
    Omite el campo archivo_b64 (es muy largo) si está presente.
    """
    separador(f"Resultado {indice + 1}")
    print(f"   ID documento     : {doc.get('id_documento', '—')}")
    print(f"   Workflow         : {doc.get('id_workflow_agentico', '—')}")
    print(f"   Agente           : {doc.get('id_agente', '—')}")
    print(f"   Tarea            : {doc.get('id_tarea', '—')}")
    print(f"   Sesión           : {doc.get('id_sesion', '—')}")
    print(f"   Importancia      : {doc.get('importancia', '—')}")
    print(f"   Tipo             : {str(doc.get('tipo_dato', '—')).upper()}")
    print(f"   Fecha guardado   : {doc.get('fecha_hora', '—')}")

    # Mostrar archivo adjunto si existe
    if doc.get("nombre_archivo"):
        print(f"   Archivo adjunto  : {doc['nombre_archivo']}  ({doc.get('tamano_bytes', 0):,} bytes)")

    # Mostrar similitud si es búsqueda semántica
    if "similitud" in doc:
        print(f"   Similitud        : {doc['similitud']:.1%}")

    # Mostrar preview del contenido
    preview = doc.get("texto_preview", "")
    if preview and preview.strip():
        print(f"\n   Contenido:\n  {preview}")


def ofrecer_descarga(doc):
    """
    Si el documento tiene archivo adjunto, pregunta si el usuario
    quiere descargarlo. Llama a GET /descargar/{id} en el servidor
    y guarda el archivo localmente en ./descargas/
    """
    nombre_archivo = doc.get("nombre_archivo", "")
    doc_id         = doc.get("id_documento", "")
    # Solo ofrecer descarga si hay archivo adjunto
    if not nombre_archivo or not doc_id:
        return
    # Verificar si tiene archivo b64 (si incluir_archivo=True) o asumirlo
    tiene_archivo = doc.get("archivo_b64") or doc.get("tamano_bytes", 0) > 0
    # Verificar que el tipo no sea texto/json puro (sin archivo binario)
    tipo = doc.get("tipo_dato", "")
    if tipo in ("texto", "json") and not nombre_archivo:
        return
    print(f"\n   Archivo adjunto disponible: '{nombre_archivo}'")
    respuesta = input("  ¿Deseas descargarlo? (s/n): ").strip().lower()
    if respuesta != "s":
        return
    # Llamar al endpoint de descarga del servidor
    print("  Descargando desde el servidor...")
    try:
        r = requests.get(f"{SERVIDOR}/descargar/{doc_id}", timeout=60, stream=True)
        if r.status_code == 200:
            # Crear carpeta de descargas si no existe
            os.makedirs(DESCARGAS_DIR, exist_ok=True)
            # Evitar sobreescribir archivos existentes
            ruta_destino = os.path.join(DESCARGAS_DIR, nombre_archivo)
            if os.path.exists(ruta_destino):
                base, ext    = os.path.splitext(nombre_archivo)
                ruta_destino = os.path.join(DESCARGAS_DIR, f"{base}_{doc_id[:8]}{ext}")
            # Guardar el archivo recibido del servidor
            with open(ruta_destino, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)
            print(f"   Descargado en: {os.path.abspath(ruta_destino)}")
        elif r.status_code == 404:
            detalle = r.json().get("detail", {})
            print(f"   {detalle.get('mensaje', 'Archivo no encontrado en el servidor')}")
        else:
            print(f"   Error del servidor ({r.status_code})")

    except requests.exceptions.ConnectionError:
        print("   Se perdió la conexión con el servidor.")


#  MOSTRAR LISTA DE RESULTADOS

def procesar_respuesta(respuesta: requests.Response):
    """
    Procesa la respuesta del servidor al endpoint /recuperar.
    Muestra los resultados y ofrece descarga si hay archivos adjuntos.
    """
    try:
        datos = respuesta.json()
    except Exception:
        print(f"    Respuesta inesperada del servidor ({respuesta.status_code})")
        return

    if respuesta.status_code != 200:
        detalle = datos.get("detail", datos)
        print(f"\n   Error del servidor ({respuesta.status_code})")
        if isinstance(detalle, dict):
            print(f"     {detalle.get('mensaje', detalle.get('error', str(detalle)))}")
        return

    estado = datos.get("estado", "")
    total  = datos.get("total_encontrado", 0)

    if estado == "no_encontrado" or total == 0:
        # El servidor respondió pero no encontró nada
        print(f"\n   {datos.get('mensaje', 'No se encontraron resultados.')}")
        print("     Prueba con otro valor o cambia el tipo de búsqueda.")
        return

    print(f"\n   {datos.get('mensaje', f'Se encontraron {total} resultado(s)')}\n")

    for i, doc in enumerate(datos.get("resultados", [])):
        mostrar_resultado(i, doc)
        ofrecer_descarga(doc)


#  FLUJOS DE CONSULTA

def flujo_por_id():
    """
    Consulta un documento usando su ID exacto.
    Llama a POST /recuperar con el campo id_documento.
    """
    separador("Buscar por ID exacto")
    doc_id = input("  ID del documento: ").strip()
    if not doc_id:
        print("    Debes ingresar un ID.")
        return

    print("  Consultando al servidor...")
    try:
        r = requests.post(
            f"{SERVIDOR}/recuperar",
            json={"id_documento": doc_id},
            timeout=30
        )
        procesar_respuesta(r)
    except requests.exceptions.ConnectionError:
        print(" Se perdió la conexión con el servidor.")


def flujo_por_campo():
    """
    Busca documentos por cualquier campo de identificación del agente.
    El usuario ingresa un solo valor y el cliente lo busca en todos
    los campos (workflow, agente, tarea, sesión) enviando una petición
    por cada campo al servidor y combinando los resultados.

    Esto evita pedirle al usuario que especifique exactamente
    en qué campo está el valor que busca.
    """
    separador("Buscar por campo")
    print("  Puedes buscar por cualquiera de estos campos:")
    print("    • ID Workflow  (ej: wf001)")
    print("    • ID Agente    (ej: a001)")
    print("    • ID Tarea     (ej: t001)")
    print("    • ID Sesión    (ej: s001)")
    print()
    valor = input("  Ingresa el valor a buscar: ").strip()
    if not valor:
        print("    Debes ingresar un valor.")
        return
    limite_str = input("  ¿Cuántos resultados quieres ver? [10]: ").strip()
    try:
        limite = max(1, min(100, int(limite_str))) if limite_str else 10
    except ValueError:
        limite = 10
    print("  Consultando al servidor...")
    # Buscar en cada campo por separado y combinar sin duplicados
    campos = {
        "id_workflow_agentico": valor,
        "id_agente":            valor,
        "id_tarea":             valor,
        "id_sesion":            valor
    }
    todos_los_docs = {}   # doc_id → doc  (evita duplicados)
    for campo, val in campos.items():
        try:
            r = requests.post(
                f"{SERVIDOR}/recuperar",
                json={campo: val, "limite": limite},
                timeout=30
            )
            if r.status_code == 200:
                datos = r.json()
                for doc in datos.get("resultados", []):
                    doc_id = doc.get("id_documento")
                    if doc_id and doc_id not in todos_los_docs:
                        todos_los_docs[doc_id] = doc
        except requests.exceptions.ConnectionError:
            print("   Se perdió la conexión con el servidor.")
            return
    if not todos_los_docs:
        print(f"\n   No se encontraron documentos con el valor: '{valor}'")
        print("     Prueba con otro ID o usa la búsqueda semántica.")
        return
    lista = list(todos_los_docs.values())
    print(f"\n   Se encontraron {len(lista)} resultado(s):\n")
    for i, doc in enumerate(lista):
        mostrar_resultado(i, doc)
        ofrecer_descarga(doc)


def flujo_semantico():
    """
    Búsqueda semántica: envía el texto al servidor que lo convierte
    en un vector y encuentra los documentos más similares en ChromaDB,
    aunque no compartan palabras exactas con el texto buscado.
    """
    separador("Búsqueda semántica por contenido")
    print("  Escribe cualquier texto relacionado con lo que buscas.")
    print("  El servidor encontrará los documentos más similares.\n")
    texto = input("  Texto de búsqueda: ").strip()
    if not texto:
        print("    Debes ingresar texto.")
        return

    limite_str = input("  ¿Cuántos resultados quieres ver? [5]: ").strip()
    try:
        limite = max(1, min(100, int(limite_str))) if limite_str else 5
    except ValueError:
        limite = 5

    print("  Consultando al servidor...")
    try:
        r = requests.post(
            f"{SERVIDOR}/recuperar",
            json={"texto_busqueda": texto, "limite": limite},
            timeout=30
        )
        procesar_respuesta(r)
    except requests.exceptions.ConnectionError:
        print("   Se perdió la conexión con el servidor.")


def flujo_avanzado():
    """
    Búsqueda avanzada: filtra por rango de fechas e importancia mínima.
    Útil para recuperar todo lo que un agente procesó en un período dado.
    """
    separador("Búsqueda avanzada — fechas e importancia")
    print("  Todos los campos son opcionales — deja vacío para omitir.\n")

    body = {}

    imp = input("  Importancia mínima (0.0-1.0 — vacío para omitir): ").strip()
    if imp:
        try:
            body["importancia_minima"] = float(imp)
        except ValueError:
            print("    Valor inválido, se omitirá.")

    print("\n  Rango de fechas (formato: YYYY-MM-DD HH:MM):")
    desde = input("  Desde (vacío para omitir): ").strip()
    hasta = input("  Hasta (vacío para omitir): ").strip()

    # Convertir fechas a UNIX timestamp para enviar al servidor
    for campo, valor in [("timestamp_inicio", desde), ("timestamp_fin", hasta)]:
        if valor:
            for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    body[campo] = datetime.strptime(valor, fmt).timestamp()
                    break
                except ValueError:
                    continue
            else:
                print(f"    Fecha inválida: '{valor}', se omitirá.")

    limite_str = input("\n  ¿Cuántos resultados quieres ver? [10]: ").strip()
    try:
        body["limite"] = max(1, min(100, int(limite_str))) if limite_str else 10
    except ValueError:
        body["limite"] = 10

    if not body:
        print("    No ingresaste ningún filtro.")
        return

    print("  Consultando al servidor...")
    try:
        r = requests.post(f"{SERVIDOR}/recuperar", json=body, timeout=30)
        procesar_respuesta(r)
    except requests.exceptions.ConnectionError:
        print("   Se perdió la conexión con el servidor.")


# ───────────────────────────────────────────────────────────
#  MENÚ PRINCIPAL
# ───────────────────────────────────────────────────────────

def menu():
    os.system("cls" if os.name == "nt" else "clear")
    print("     CLIENTE DE CONSULTA — Memoria de Agentes")
    print(f"   Servidor: {SERVIDOR}")

    # Verificar que el servidor esté activo
    tiene_datos = verificar_servidor()

    while True:
        separador("¿Cómo deseas consultar?")
        print("    1)   Por ID exacto del documento")
        print("    2)   Por campo  (workflow / agente / tarea / sesión)")
        print("    3)   Búsqueda semántica por texto o tema")
        print("    4)   Búsqueda avanzada  (fechas + importancia)")
        print("    0)   Salir")
        separador()

        opcion = input("\n  Tu elección: ").strip()

        if opcion == "1":
            flujo_por_id()
        elif opcion == "2":
            flujo_por_campo()
        elif opcion == "3":
            flujo_semantico()
        elif opcion == "4":
            flujo_avanzado()
        elif opcion == "0":
            break
        else:
            print("   Opción no válida.")
        input("\n  Presiona ENTER para continuar...")


if __name__ == "__main__":
    try:
        menu()
    except KeyboardInterrupt:
        print("\n\n   Se presento una interrumpcion!\n\n\n")