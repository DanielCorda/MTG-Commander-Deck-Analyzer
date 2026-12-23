# MTG Commander Deck Analyzer

**Moxfield + Scryfall**

Analizador local de mazos de *Magic: The Gathering* en formato Commander. Obtiene la información de mazos públicos de Moxfield, consulta los datos de Scryfall y clasifica las cartas mediante las etiquetas Oracle de Scryfall Tagger.

Genera dos informes complementarios:

- **HTML interactivo**, para explorar visualmente la composición funcional del mazo.
- **TXT**, pensado para copiarlo y compartirlo con una IA y recibir ayuda para analizar o mejorar el deck.

---

## 1. Requisitos

Antes de empezar, comprueba que tienes lo siguiente:

- **Windows 10 u 11.**
- **Python 3.10 o superior.** Si no lo tienes instalado, puedes hacerlo directamente desde la Terminal de Windows mediante este comando:

  ```powershell
  winget install --id Python.Python.3 -e
  ```

  También puedes descargarlo manualmente desde [python.org/downloads](https://www.python.org/downloads/).

  Una vez instalado, cierra y vuelve a abrir la Terminal para que Windows reconozca la instalación.

- **Terminal de Windows.** Para abrirla, accede a la carpeta donde hayas descomprimido el proyecto desde el Explorador de archivos. Haz clic derecho en un espacio vacío de la carpeta y selecciona **Abrir en Terminal**. En algunas versiones de Windows tendrás que seleccionar primero **Mostrar más opciones**.

- **Conexión a Internet**, necesaria para obtener el mazo de Moxfield y los datos de Scryfall.
- El mazo de Moxfield debe estar configurado como **público**. Los mazos privados no se pueden descargar mediante este analizador.

### Problemas habituales

- **Windows no reconoce el comando `py`:** instala Python desde [python.org](https://www.python.org/downloads/), asegurándote de incluir el lanzador de Python si el instalador ofrece esa opción. Cierra y vuelve a abrir la Terminal y prueba de nuevo.
- **Moxfield devuelve un error 403 o Cloudflare:** comprueba que el mazo es público y que has instalado las dependencias del apartado 3. En ocasiones, Moxfield puede bloquear temporalmente las peticiones automatizadas o cambiar el funcionamiento de su API pública.
- **Falla la instalación de dependencias:** comprueba que tienes conexión a Internet y que has abierto la Terminal dentro de la carpeta del proyecto. Si sigue fallando, actualiza `pip` con `py -m pip install --upgrade pip` y vuelve a ejecutar el comando de instalación del apartado 3.
- **El enlace no funciona:** utiliza la URL completa de un mazo de Moxfield y comprueba que puedes abrirlo en el navegador sin iniciar sesión.

---

## 2. Descargar e instalar

No necesitas clonar el repositorio ni utilizar Git. Puedes descargar el proyecto directamente como un archivo ZIP.

### 2.1. Descargar el proyecto

1. Entra en la página del proyecto en GitHub: [MTG Commander Deck Analyzer](https://github.com/DanielCorda/MTG-Commander-Deck-Analyzer).
2. Pulsa el botón verde **Code**.
3. Selecciona **Download ZIP**.
4. Espera a que termine la descarga.

![Descargar el proyecto desde GitHub](docs/images/descarga-github.png)

### 2.2. Descomprimir los archivos

1. Busca el ZIP que acabas de descargar.
2. Haz clic derecho sobre él.
3. Selecciona **Extraer todo...** o utiliza la opción equivalente de tu programa de compresión.
4. Abre la carpeta que se ha creado al descomprimirlo.

![Extraer el contenido del ZIP](docs/images/extraer.png)

Dentro de la carpeta encontrarás, entre otros, estos archivos:

- `analizar_mazo_moxfield.py`: el programa principal.
- `requirements.txt`: las dependencias necesarias para ejecutarlo.
- `README.md`: esta guía.
- `LICENSE`: la licencia del proyecto.

**Importante:** mantén estos archivos juntos y ejecuta el programa desde esa carpeta.

### 2.3. Abrir la Terminal en la carpeta del proyecto

Con la carpeta del proyecto abierta en el Explorador de archivos:

1. Haz clic derecho en un espacio vacío de la carpeta.
2. Si aparece el menú reducido de Windows 11, selecciona **Mostrar más opciones**.
3. Pulsa **Abrir en Terminal**.

![Abrir la Terminal desde la carpeta del proyecto](docs/images/abrir-terminal.jpg)

Se abrirá una ventana de consola. Los comandos que aparecen a continuación se deben introducir en esa ventana.

---

## 3. Ejecutar el analizador

### 3.1. Instalar las dependencias

La primera vez que utilices el programa, instala los componentes que necesita para funcionar.

Copia este comando en la Terminal y pulsa ENTER:

```bash
py -m pip install -r requirements.txt
```

![Instalación de las dependencias](docs/images/dependencias.png)

Espera a que termine el proceso. **Este paso solo es necesario la primera vez**, salvo que se actualicen las dependencias del proyecto.

### 3.2. Iniciar el programa

Cuando termine la instalación, introduce el siguiente comando y pulsa ENTER:

```bash
py analizar_mazo_moxfield.py
```

![Inicio del analizador](docs/images/analizador.png)

El programa te pedirá que pegues la URL pública del mazo de Moxfield. Introduce el enlace y pulsa ENTER.

El analizador descargará la información del mazo y consultará los datos de Scryfall para clasificar sus cartas.

> **Primera ejecución:** puede tardar algo más porque necesita descargar los datos de Scryfall. El programa guarda una caché local que se reutiliza durante los siguientes 7 días para acelerar futuros análisis.

### 3.3. Consultar los informes

Al terminar el análisis, se crearán dos archivos dentro de una carpeta llamada `Informes`:

| Archivo | Contenido |
|---|---|
| **TXT** | Informe de texto con los datos y el análisis funcional del mazo. Está pensado para copiarlo y pegarlo en una IA como contexto para pedir análisis, detectar carencias o proponer mejoras. |
| **HTML** | Informe interactivo para consultar visualmente las estadísticas, categorías, cartas, etiquetas y demás información del mazo. |

![Ejemplo del informe HTML generado](docs/images/resultado.png)

El programa abrirá automáticamente la carpeta `Informes` al finalizar. Si ya tienes esa carpeta abierta, no abrirá una ventana duplicada.

---

## 4. Características

### Obtención de datos

- Descarga la información de mazos públicos de Moxfield.
- Obtiene los datos de cartas y etiquetas Oracle de Scryfall.
- Utiliza la caché local de Scryfall, con una validez de 7 días, para reducir descargas y acelerar ejecuciones posteriores.

### Clasificación funcional

Clasifica las cartas mediante etiquetas Oracle de Scryfall Tagger y las organiza en las siguientes categorías:

- Rampeo.
- Ventaja de cartas.
- Interacción directa.
- Boardwipes.
- Interacción indirecta.
- Protección.
- Tierras.

También contempla:

- Cartas multifunción, que pueden contribuir a varias funciones.
- Agrupación de etiquetas relacionadas en familias y subcategorías.
- Etiquetas heredadas (*Inherits*).
- Detección heurística de condiciones y requisitos.
- Identificación de motores y efectos repetibles.

La clasificación es una herramienta de análisis: no pretende determinar por sí sola si una carta es buena o mala ni sustituir el criterio de construcción del jugador.

### Informe HTML

El informe HTML permite explorar el mazo de forma interactiva e incluye:

- Resumen de la composición funcional.
- Distribución por categorías y subcategorías.
- Filtros y búsqueda de cartas.
- Vista de lista y vista de cuadrícula de imágenes (*Image Grid*).
- Tamaños de imagen normal y grande.
- Etiquetas Oracle y detalles de las cartas.
- Fichas ampliadas con texto Oracle y rulings cuando están disponibles.
- Enlaces al mazo original en Moxfield y a recursos externos como EDHREC y Recommander.

### Informe TXT

Genera un informe de texto complementario con la información del mazo y su clasificación. Su formato está pensado para compartirlo fácilmente con herramientas de IA y utilizarlo como punto de partida para estudiar posibles cambios.

---

## 5. Estructura del proyecto

```text
MTG-Commander-Deck-Analyzer/
├── docs/
│   └── images/
│       ├── descarga-github.png
│       ├── extraer.png
│       ├── abrir-terminal.jpg
│       ├── dependencias.png
│       ├── analizador.png
│       └── resultado.png
├── analizar_mazo_moxfield.py
├── requirements.txt
├── README.md
├── LICENSE
└── .gitignore
```

Durante la ejecución, el programa también puede crear:

- `scryfall_oracle_tags_cache.json`: caché local de datos de Scryfall.
- `Informes/`: carpeta con los informes TXT y HTML generados.

Estos archivos generados no forman parte del código fuente del proyecto.

---

## 6. Mejoras previstas

- Análisis y visualización de la curva de maná.
- Integración de información de precios de Cardmarket.

---

## 7. Licencia

Este proyecto se distribuye bajo la licencia **MIT**. Consulta el archivo [`LICENSE`](LICENSE) para conocer sus condiciones.

## 8. Aviso

Este es un proyecto independiente y no está afiliado, respaldado ni mantenido por Wizards of the Coast, Moxfield o Scryfall.

La obtención de datos de Moxfield depende de su API pública, que no es oficial y puede cambiar. El funcionamiento del analizador puede verse afectado por cambios en los servicios externos.