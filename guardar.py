import json
import os
import sys
import requests

# URL base del servidor — cámbiala si el servidor corre en otro host/puerto
SERVIDOR = "http://localhost:8000"


#  HELPERS DE CONSOLA

def separador(titulo=""):
    ancho = 60
    if titulo:
        print(f"\n{'─' * 3} {titulo} {'─' * (ancho - len(titulo) - 5)}")
    else:
        print("─" * ancho)


def pedir(etiqueta, obligatorio=True, por_defecto=None):
    """Pide un valor por consola. Si es obligatorio no deja pasar vacío."""
    while True:
        sufijo = f" [{por_defecto}]" if por_defecto else ""
        valor  = input(f"  {etiqueta}{sufijo}: ").strip()
        if not valor and por_defecto is not None:
            return por_defecto
        if valor or not obligatorio:
            return valor
        print(" Este campo es obligatorio.")


def pedir_float(etiqueta, minimo=0.0, maximo=1.0, por_defecto=0.5):
    """Pide un número decimal dentro de un rango."""
    while True:
        entrada = input(f"  {etiqueta} ({minimo}-{maximo}) [{por_defecto}]: ").strip()
        if not entrada:
            return por_defecto
        try:
            v = float(entrada)
            if minimo <= v <= maximo:
                return v
            print(f"    El valor debe estar entre {minimo} y {maximo}.")
        except ValueError:
            print(" Ingresa un número válido (ej: 0.8).")


def pedir_archivo():
    """Pide la ruta de un archivo y valida que exista."""
    while True:
        ruta = input("  Ruta del archivo (puedes arrastrarlo aquí): ").strip()
        ruta = ruta.strip('"').strip("'")   # limpia comillas del SO
        if os.path.isfile(ruta):
            return ruta
        print(f"    Archivo no encontrado: '{ruta}'. Intenta de nuevo.")


def verificar_servidor():
    """
    Verifica que el servidor esté corriendo antes de continuar.
    Si no responde, informa al usuario y termina el programa.
    """
    try:
        r = requests.get(f"{SERVIDOR}/salud", timeout=5)
        datos = r.json()
        print(f"    Servidor conectado | Documentos en BD: {datos.get('documentos_guardados', '?')}")
        return True
    except requests.exceptions.ConnectionError:
        print(f"    No se puede conectar al servidor en {SERVIDOR}")
        print("     Asegúrate que el servidor servidor.py esté corriendo")
        return False
    except Exception as e:
        print(f"    Error al verificar servidor: {e}")
        return False


def mostrar_respuesta_servidor(respuesta: requests.Response):
    """
    Muestra la respuesta del servidor de forma amigable.
    Si hubo error HTTP, muestra el mensaje de error detallado.
    """
    try:
        datos = respuesta.json()
    except Exception:
        print(f"    El servidor respondió con código {respuesta.status_code} (sin JSON)")
        return

    if respuesta.status_code == 200:
        print(f"\n  {datos.get('mensaje', 'Operación exitosa')}")
        if "id_documento" in datos:
            print(f"     ID guardado : {datos['id_documento']}")
        if "fecha_hora" in datos:
            print(f"     Fecha       : {datos['fecha_hora']}")
        if "tipo_dato" in datos:
            print(f"     Tipo        : {datos['tipo_dato'].upper()}")
        if "tamano_bytes" in datos:
            print(f"     Tamaño      : {datos['tamano_bytes']:,} bytes")
    else:
        detalle = datos.get("detail", datos)
        print(f"\n  Error del servidor ({respuesta.status_code})")
        if isinstance(detalle, dict):
            print(f"     {detalle.get('mensaje', detalle.get('error', str(detalle)))}")
            if "sugerencia" in detalle:
                print(f"     Sugerencia: {detalle['sugerencia']}")
        else:
            print(f"     {detalle}")


#  PEDIR METADATOS DEL AGENTE

def pedir_metadatos():
    """
    Pide al usuario los campos de identificación del agente.
    Estos se envían al servidor como parte de la petición.
    """
    separador("Metadatos del agente")
    print(" Estos campos identifican el dato dentro del sistema de agentes.\n")
    return {
        "id_workflow_agentico": pedir("ID Workflow Agentico"),
        "id_agente":            pedir("ID Agente"),
        "id_tarea":             pedir("ID Tarea"),
        "id_sesion":            pedir("ID Sesión"),
        "importancia":          pedir_float("Importancia"),
        "id_documento":         pedir("ID personalizado (vacío = automático)", obligatorio=False) or None
    }


#  FLUJO: GUARDAR TEXTO

def flujo_guardar_texto():
    """
    Pide el texto al usuario y lo envía al servidor
    mediante POST /guardar-texto (multipart/form-data).
    El servidor lo guarda en ChromaDB.
    """
    separador("Guardar TEXTO o JSON")
    print("  Tipo:")
    print("    1) Texto libre")
    print("    2) JSON")
    while True:
        tipo = input("  Tu elección (1/2): ").strip()
        if tipo in ("1", "2"):
            break
        print(" Elige 1 o 2.")
    tipo_dato = "texto" if tipo == "1" else "json"
    print("\n  Escribe el contenido. Termina con '---FIN---' en una línea sola:")
    lineas = []
    while True:
        linea = input()
        if linea.strip() == "---FIN---":
            break
        lineas.append(linea)
    contenido = "\n".join(lineas)
    # Validar formato JSON si corresponde
    if tipo_dato == "json":
        try:
            json.loads(contenido)
        except json.JSONDecodeError as e:
            print(f"\n  JSON inválido: {e}. Se guardará como texto.")
            tipo_dato = "texto"
    meta = pedir_metadatos()
    # Enviar al servidor como multipart/form-data
    print("\n   Enviando al servidor...")
    try:
        respuesta = requests.post(
            f"{SERVIDOR}/guardar-texto",
            data={
                "id_workflow_agentico": meta["id_workflow_agentico"],
                "id_agente":            meta["id_agente"],
                "id_tarea":             meta["id_tarea"],
                "id_sesion":            meta["id_sesion"],
                "importancia":          str(meta["importancia"]),
                "tipo_dato":            tipo_dato,
                "contenido":            contenido,
                "id_documento":         meta["id_documento"] or ""
            },
            timeout=30
        )
        mostrar_respuesta_servidor(respuesta)
    except requests.exceptions.ConnectionError:
        print(" Se perdió la conexión con el servidor.")

#  FLUJO: GUARDAR ARCHIVO

def flujo_guardar_archivo():
    """
    Pide la ruta de un archivo al usuario y lo envía al servidor
    mediante POST /guardar (multipart/form-data).
    El servidor procesa el archivo, extrae texto si aplica,
    y lo guarda en ChromaDB en base64.
    """
    separador("Guardar ARCHIVO")
    print("  Formatos soportados: PDF, TXT, CSV, JSON, DOCX, imágenes y otros.\n")
    ruta = pedir_archivo()

    nombre = os.path.basename(ruta)
    tamano = os.path.getsize(ruta)
    print(f"\n  Archivo listo: {nombre}  ({tamano:,} bytes)")
    meta = pedir_metadatos()
    # Enviar el archivo al servidor como multipart/form-data
    print("\n  Enviando al servidor...")
    try:
        with open(ruta, "rb") as f:
            respuesta = requests.post(
                f"{SERVIDOR}/guardar",
                data={
                    "id_workflow_agentico": meta["id_workflow_agentico"],
                    "id_agente":            meta["id_agente"],
                    "id_tarea":             meta["id_tarea"],
                    "id_sesion":            meta["id_sesion"],
                    "importancia":          str(meta["importancia"]),
                    "id_documento":         meta["id_documento"] or ""
                },
                # El archivo va en el campo "archivo"
                files={"archivo": (nombre, f, "application/octet-stream")},
                timeout=60   # archivos grandes pueden tardar más
            )
        mostrar_respuesta_servidor(respuesta)
    except requests.exceptions.ConnectionError:
        print(" Se perdió la conexión con el servidor.")


#  MENÚ PRINCIPAL

def menu():
    os.system("cls" if os.name == "nt" else "clear")
    print(" CLIENTE DE GUARDADO — Memoria de Agentes")
    print(f"   Servidor: {SERVIDOR}")

    # Verificar conexión con el servidor antes de continuar
    if not verificar_servidor():
        sys.exit(1)


    while True:
        separador("¿Qué deseas guardar?")
        print("1) Texto libre o JSON")
        print("2) Archivo (PDF, TXT, DOCX, imagen, etc.)")
        print("0) Salir")
        separador()

        opcion = input("\n  Tu elección: ").strip()

        if opcion == "1":
            flujo_guardar_texto()
        elif opcion == "2":
            flujo_guardar_archivo()
        elif opcion == "0":
            break
        else:
            print(" Opción no válida.")

        input("\n  Presiona ENTER para continuar...")


if __name__ == "__main__":
    try:
        menu()
    except KeyboardInterrupt:
        print("\n\n  Se presento una interrumpcion.\n")