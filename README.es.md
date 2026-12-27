# PrereqFlow

[English version](README.md)

**¿Qué tan rápido puedes terminar de verdad la carrera y qué ruta protege tus resultados?** PrereqFlow lee un plan de estudios como un grafo de prerrequisitos y compara tres rutas completas hasta el grado: Rápida, Equilibrada y Segura. En cada semestre muestra la carga en horas, el peligro y las materias clave que conviene cuidar.

![Comparación de rutas del plan de la UTP: duración realista, créditos repetidos y horas por semana de la Rápida, la Equilibrada y la Segura](docs/img/routes.webp)

## Qué responde

- **¿Cuánto me va a tomar?** La ruta más corta posible, con demostración cuando es el mínimo, junto a un rango realista que cuenta con tropiezos.
- **¿Qué ruta me conviene?** Qué ganas y qué cedes con cada una: semestres, créditos que probablemente repitas y horas por semana.
- **¿Qué importa este semestre?** Las materias clave y su razón: cuántas materias abren, cuánto pesan en la carga y si repetirlas corre tu grado.
- **¿Y si repito una materia?** La ruta entera se vuelve a planear sin pasar de su carga.
- **¿Y el plan de estudios?** La página Programa muestra contradicciones, semestres sobrecargados, cuellos de botella y requisitos sin fuente oficial, para que la institución los corrija o los publique.

![Un semestre: carga, peligro, materias clave y la ruta completa como grafo](docs/img/semester.webp)

Puedes marcar las materias aprobadas, elegir electivas, editar el plan o subir el tuyo, y descargar la ruta como documento para imprimir. Tu avance va en la dirección de la página: si la guardas en favoritos lo recuperas, y quien tenga el enlace puede verlo.

## El ejemplo de la UTP

`data/utp_sistemas.json` es el plan de Ingeniería de Sistemas y Computación de la Universidad Tecnológica de Pereira: 61 materias y 184 créditos para graduarse. Desde cero y con hasta 21 créditos por semestre:

| Ruta | Si apruebas todo | Lo realista | Créditos que repites, en promedio | Semestre más exigente |
|---|---|---|---|---|
| Rápida | 9 semestres | 11 o 12 | 26,7 | 63 h por semana |
| Equilibrada | 10 semestres | 12 o 13 | 24,4 | 57 h por semana |
| Segura | 11 semestres | 13 o 14 | 22,1 | 51 h por semana |

Con la Segura repites menos y estudias menos horas por semana, pero la Rápida termina antes de todas formas. La aplicación lo dice en vez de esconderlo.

## Qué es dato y qué es supuesto

- **Dato:** las materias, los créditos, los semestres sugeridos y la mayoría de los prerrequisitos salen de la página oficial del plan y de los programas de las asignaturas. La clave `source` del archivo lista cada fuente y lo que no se encontró.
- **Supuesto, editable en la aplicación:** 10 % de probabilidad de reprobar cada materia, y 5 % más de posibilidades (*odds*) por cada crédito que pase de 15 en un semestre. No son estadísticas de la universidad. Los estudios que encontramos no miden la reprobación por crédito añadido, y varios no hallan que cargar más perjudique.
- **Supuesto en el archivo de la UTP:** cuántas electivas pide cada grupo y que Proyecto de Grado I va antes que Proyecto de Grado II. El tope de 21 créditos es el semestre más cargado del plan oficial, no una norma de matrícula.
- **Horas:** 48 horas de trabajo por crédito (Decreto 1330 de 2019) repartidas en 16 semanas, que también son un supuesto.

## Cómo funciona

1. **Rutas.** Un planificador ubica las materias según la cadena que abren, respetando prerrequisitos, correquisitos, oferta par o impar, créditos mínimos y límite de carga. Una cota inferior del número de semestres demuestra cuándo el resultado es el mínimo.
2. **Peligro.** Las rutas candidatas se filtran con una simulación corta y las elegidas se simulan 2.401 veces con una semilla fija. La materia que se reprueba se vuelve a cursar y lo demás se reacomoda sin pasar de la carga de la ruta.
3. **Elección.** La Rápida toma menos semestres. La Segura es de las que menos créditos repiten. La Equilibrada es el punto medio entre las dos. Si dos coinciden, la aplicación lo dice.

Solo necesita Streamlit y NumPy: no hay solver ni base de datos.

## Instalación y ejecución

Requiere **Python 3.12**.

```bash
git clone https://github.com/1594-adrs/PrereqFlow
cd PrereqFlow
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
.venv/bin/streamlit run main.py
```

La aplicación se abre en `http://localhost:8501` y no escribe en el disco. Los planes que subes quedan en la memoria del servidor y los puede abrir quien tenga su enlace: descarga el tuyo para conservarlo.

**Streamlit Community Cloud:** apunta la aplicación a `main.py` y elige Python 3.12 en *Advanced settings*.

## Tu propio plan

Sube un archivo JSON en la página Programa (máximo 256 KB y 150 materias). En `examples/` hay 11 planes de muestra. De cada materia solo son obligatorios `code`, `name` y `credits`:

```json
{
  "program": "Biología",
  "credit_cap": 18,
  "elective_groups": [{ "name": "Electiva", "required": 1 }],
  "courses": [
    { "code": "BIO1", "name": "Biología I", "credits": 4, "semester": 1, "semester_offered": "odd" },
    { "code": "BIO2", "name": "Biología II", "credits": 4, "semester": 2 },
    { "code": "LAB2", "name": "Laboratorio II", "credits": 1, "semester": 2 },
    { "code": "ECO", "name": "Ecología", "credits": 3, "semester": 3, "required": false, "elective_group": "Electiva" }
  ],
  "prerequisites": [{ "course": "BIO2", "prereq": "BIO1" }],
  "co_requisites": [{ "course": "LAB2", "co_req": "BIO2" }]
}
```

`semester_offered` acepta `"odd"` (impar), `"even"` (par) o `null` (todos los semestres). Agrega `"assumed": true` al prerrequisito o al grupo de electivas que no tenga fuente oficial, y la aplicación lo marcará como supuesto.

## Pruebas

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```

## Licencia

MIT. Autor: Andrés David Rincón Salazar.
