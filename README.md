# MTG Commander Deck Analyzer

### Moxfield + Scryfall

Analizador local de mazos de Magic: The Gathering en formato Commander. Obtiene la información de mazos públicos de Moxfield, consulta los datos de Scryfall y clasifica las cartas mediante etiquetas Oracle de Scryfall Tagger.

Genera informes HTML interactivos y TXT para estudiar la composición funcional de un mazo.

---

## 1. Características actuales

### Obtención de datos

- Descarga de mazos públicos desde Moxfield.
- Identificación de cartas mediante Oracle ID.
- Consulta de los archivos Bulk Data de Scryfall.
- Descarga de etiquetas Oracle de Scryfall Tagger.
- Caché local de cartas, imágenes y etiquetas, con una antigüedad máxima de 7 días.
- Compatibilidad con cartas de doble cara para la obtención de imágenes.

### Clasificación funcional

Clasificación automática mediante etiquetas Oracle, con las siguientes categorías:

- Rampeo.
- Ventaja de cartas.
- Interacción directa.
- Boardwipes.
- Interacción indirecta.
- Protección.
- Tierras.

También incluye:

- Identificación de cartas multifunción.
- Agrupación de etiquetas por familias.
- Distinción entre etiquetas utilizadas por el analizador y otras etiquetas asignadas por Scryfall.
- Identificación de etiquetas heredadas (*Inherits*).
- Detección heurística de condiciones y requisitos en el texto Oracle.
- Identificación de motores y efectos repetibles.

### Informe HTML interactivo

El HTML es un documento autónomo que puede abrirse directamente en un navegador.

Incluye:

**Resumen funcional**
- Número de cartas por categoría.
- Número de copias.
- Cartas multifunción.
- Cartas clasificadas, sin clasificar y no encontradas.
- Etiquetas más utilizadas.

**Exploración de cartas**
- Vista Lista.
- Vista Image Grid, con tamaños Normal y Grande.
- Buscador por nombre, etiquetas y funciones.
- Filtros por categoría y estado.
- Filtros por etiquetas Oracle.
- Despliegue individual o masivo de cartas.

**Información de cartas**
- Nombre e imagen.
- Cantidad de copias.
- Funciones detectadas.
- Tipo de carta.
- Etiquetas Oracle e Inherits.
- Condiciones detectadas.
- Enlaces a Scryfall y Scryfall Tagger.

**Ficha ampliada**
- Información de la carta consultada directamente a Scryfall.
- Oracle Text.
- Coste y características de la carta.
- Imagen.
- Texto de ambientación, cuando está disponible.
- Notas y rulings publicados por Scryfall.

**Comandantes y enlaces externos**
- Imágenes de los comandantes.
- Acceso a sus fichas ampliadas.
- Enlaces a Moxfield, EDHREC y Recommander.
- Etiquetas Oracle más utilizadas en el mazo.

### Informe TXT

Se mantiene la generación de un informe de texto como formato complementario.

---

## 2. Instalación

### Requisitos

- Python 3.
- Conexión a Internet.
- Dependencias indicadas en `requirements.txt`.

Clonar el repositorio o descargar sus archivos desde GitHub.

Instalar las dependencias desde la carpeta del proyecto:

```powershell
py -m pip install -r requirements.txt
```

---

## 3. Ejecución

Desde la carpeta del proyecto:

```powershell
py analizar_mazo_moxfield.py
```

El programa solicitará una URL pública de Moxfield.

También se puede proporcionar directamente:

```powershell
py analizar_mazo_moxfield.py "https://www.moxfield.com/decks/IDENTIFICADOR"
```

Al finalizar, se generan los informes en la carpeta `Informes/` y se abre dicha carpeta automáticamente.

La primera ejecución puede tardar más porque necesita descargar los datos de Scryfall. Las siguientes ejecuciones reutilizarán la caché mientras siga vigente.

---

## 4. Estructura del proyecto

```text
MTG Commander Deck Analyzer/
│
├── analizar_mazo_moxfield.py
├── requirements.txt
├── README.md
├── LICENSE
├── .gitignore
│
└── Informes/
    └── Informes generados automáticamente
```

La caché de Scryfall se genera automáticamente en la carpeta principal del proyecto.

Los informes y la caché local no necesitan incluirse en el repositorio.

---

## 5. Mejoras previstas

### Fase 1 — Análisis de curva de maná

Incorporar estadísticas de valor de maná:

- Distribución de cartas por valor de maná.
- Valor de maná medio y mediana.
- Coste más frecuente.
- Distribución por intervalos de coste.
- Curva de criaturas.
- Curva de hechizos no criatura.
- Distribución de costes por categoría funcional.

Las tierras deben tratarse de forma diferenciada para evitar distorsionar las estadísticas.

También se deberán contemplar correctamente las cartas con X, cartas multifaceta y costes alternativos.

### Fase 2 — Integración de Cardmarket

Implementar un módulo independiente para consultar precios de Magic en Cardmarket.

Información prevista:

- Precio mínimo disponible (`low`).
- Precio de tendencia (`trend`).
- Precio medio (`avg`).
- Identificación de la impresión más barata.
- Disponibilidad de datos de precio.

Requisitos:

- Relacionar correctamente las cartas de Scryfall con los productos de Cardmarket.
- No depender exclusivamente del nombre de la carta.
- Investigar la correspondencia entre impresiones, ediciones e identificadores de producto.
- Utilizar `idMetacard` cuando sea aplicable.
- Evitar asignar precios incorrectos a cartas con nombres iguales o impresiones especiales.
- Indicar cuándo no se ha podido identificar una correspondencia fiable.
- Implementar una caché independiente para los precios.

### Fase 3 — Ampliación del análisis

Integrar los datos de curva de maná y, cuando esté disponible, la información económica en el informe HTML.

Ampliar progresivamente las estadísticas y herramientas de análisis del mazo.

---

## 6. Criterios de desarrollo

1. No romper las funcionalidades actuales.
2. Mantener la clasificación mediante Oracle Tags.
3. Reutilizar las cachés existentes.
4. Evitar peticiones repetitivas a las API.
5. No inventar datos cuando una carta no pueda identificarse.
6. Diferenciar datos confirmados de estimaciones.
7. Mantener la compatibilidad con Windows.
8. Evitar dependencias innecesarias.
9. Mantener los informes en español.
10. Validar cada fase antes de implementar la siguiente.

---

## 7. Licencia

Consulta el archivo `LICENSE` para conocer las condiciones de uso, modificación y distribución de este proyecto.