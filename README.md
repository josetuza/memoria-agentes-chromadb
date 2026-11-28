# Memoria de Agentes: servicio web con FastAPI y ChromaDB

Servicio que funciona como **memoria persistente para agentes de IA**. Permite guardar texto, JSON y archivos
(PDF, DOCX, imágenes, etc.) y recuperarlos después por identificador, por campos del agente o mediante
**búsqueda semántica**, aunque el texto buscado no comparta palabras exactas con el contenido guardado.

Incluye un servidor REST y dos clientes de consola.

## Características

- API REST con **FastAPI** (documentación interactiva automática en `/docs`).
- Almacenamiento persistente en **ChromaDB**: los datos sobreviven al reinicio del servidor.
- **Búsqueda semántica** sobre el contenido guardado.
- Extracción de texto de **PDF** con `pypdf` para poder buscar dentro de ellos.
- Archivos guardados en base64 y descargables íntegros desde el servidor.
- Reintentos automáticos ante errores de conexión con la base de datos.
- Búsqueda por ID, por campo (workflow, agente, tarea, sesión) y filtros por fecha e importancia.

## Tecnologías

Python · FastAPI · Uvicorn · ChromaDB · Pydantic · pypdf · Requests

## Estructura

```
├── servidor.py        # API REST (FastAPI + ChromaDB)
├── guardar.py         # Cliente de consola para guardar texto o archivos
├── consultar.py       # Cliente de consola para consultar y descargar datos
├── requirements.txt
└── README.md
```

## Instalación

```bash
git clone https://github.com/josetuza/NOMBRE_DEL_REPO.git
cd NOMBRE_DEL_REPO
python -m venv .venv
source .venv/bin/activate        # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Uso

1. Inicia el servidor (queda en `http://localhost:8000`):

```bash
python servidor.py
```

2. En otra terminal, guarda información:

```bash
python guardar.py
```

3. En otra terminal, consulta o descarga lo guardado:

```bash
python consultar.py
```

La documentación interactiva de la API está en `http://localhost:8000/docs`.

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/guardar` | Guarda un archivo con sus metadatos |
| `POST` | `/guardar-texto` | Guarda texto libre o JSON |
| `POST` | `/recuperar` | Recupera por ID, por campo, por texto (semántica) o por fechas e importancia |
| `GET` | `/descargar/{id_documento}` | Descarga el archivo original |
| `GET` | `/salud` | Estado del servicio y cantidad de documentos |

## Metadatos de cada documento

Cada dato guardado se identifica con: `id_workflow_agentico`, `id_agente`, `id_tarea`, `id_sesion`,
`importancia` (0.0 a 1.0) y, opcionalmente, un `id_documento` personalizado.

## Notas

- Es un prototipo para desarrollo local: la API **no tiene autenticación**. No la expongas en una red pública.
- ChromaDB crea la carpeta `chroma_data/` al ejecutar el servidor. No se incluye en el repositorio.

## Autor

José Ricardo Tuza Pacheco · Ingeniero en Ciencias de la Computación · Cuenca, Ecuador
