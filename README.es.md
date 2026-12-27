# PrereqFlow

[English version](README.md)

**Plataforma web para explorar y planificar rutas curriculares.** PrereqFlow modela un plan de estudios universitario como un grafo acíclico dirigido (DAG): construye tu plan semestral con tu tope de créditos y marca las materias que no te puedes dar el lujo de perder, es decir, las que retrasan tu grado si las repruebas.

![Plan por semestre con las materias críticas en naranja; reprobar IS634 en el semestre 6 corre cuatro materias y lleva el grado del semestre 10 al 11](docs/img/plan-slack.webp)

## Características principales

| Característica | Descripción |
|---|---|
| **Materias críticas** | Cada materia del plan muestra su holgura en texto y color: crítica (0), 1 semestre, o 2 o más |
| **¿Y si repruebo…?** | Elige una materia del plan y ve tu nuevo semestre de grado, las materias que se corren y los semestres que superarían tu tope de créditos |
| **Planificador semestral** | 4 modos: óptimo (programación entera, ILP), balanceado, rápido y bajo riesgo |
| **Comparación de modos** | Tabla con semestres y desviación de créditos por semestre de cada modo |
| **Visualización interactiva** | Grafo de prerrequisitos con una columna por semestre del plan, coloreado por holgura |
| **Edición en caliente** | Agregar, modificar y eliminar cursos y dependencias en tiempo real |
| **Carga de archivos** | Cargar currículos propios en JSON, validados (ciclos, referencias, orden de semestres) |
| **Seguimiento multi-periodo** | Registro de progreso semestre a semestre con métricas de avance |
| **Caso de estudio** | Plan oficial de Ingeniería de Sistemas y Computación de la UTP (81 asignaturas, 10 semestres) |

Las electivas quedan fuera del plan por defecto: el archivo lista 25 opciones pero no cuántas exige cada grupo, así que incluirlas planifica las 25 (220 créditos en vez de 184).

## Cómo funciona

- **Semestre más temprano (ES):** el primer semestre en que se puede cursar una materia según prerrequisitos, correquisitos (mismo semestre) y oferta par/impar.
- **Semestre más tardío (LS):** el último semestre en que se puede cursar sin mover el grado más allá del final del plan.
- **Holgura = LS − semestre planeado.** Holgura 0 significa que reprobar la materia en su semestre planeado retrasa el grado. No cuenta el tope de créditos, así que es una cota superior; por eso el simulador también revisa el tope.
- **Plan óptimo (ILP):** una variable binaria por materia y semestre; minimiza primero el número de semestres y luego la diferencia entre el semestre más y el menos cargado (PuLP + CBC). Si no demuestra el óptimo en 10 segundos, muestra la mejor heurística y lo indica.

Con las 56 materias obligatorias (171 créditos) y 18 créditos por semestre, el plan más corto posible es de exactamente 10 semestres; con 20 créditos, de 9. Solo por prerrequisitos, el grado no puede durar menos de 7 semestres.

## Requisitos del sistema

- Python 3.12 (versión probada; `pyproject.toml` declara `>=3.12`)
- Navegador web moderno

## Instalación y ejecución

```bash
git clone https://github.com/1594-adrs/PrereqFlow
cd PrereqFlow
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
.venv/bin/streamlit run main.py
```

La aplicación se abre en `http://localhost:8501` y siempre carga `data/utp_sistemas.json`.

**Streamlit Community Cloud:** apunta la app a `main.py` y elige Python 3.12 en *Advanced settings* (Community Cloud ignora `runtime.txt`).

## Guía de uso

### Modo Planificador

1. **Barra lateral:** créditos máximos, máximo de semestres, tipo de plan, electivas y materias ya aprobadas.
2. **Plan por semestre:** cada materia muestra créditos y holgura; las críticas van en naranja con la palabra «crítica».
3. **¿Y si repruebo…?:** elige una materia para ver el nuevo semestre de grado y las materias que se corren.
4. **Comparar modos:** semestres y desviación de créditos de los cuatro modos con los mismos parámetros.
5. **Grafo:** zoom con la rueda, arrastre para moverse; cada columna es un semestre del plan.

### Modo Editor

- **Agregar, editar o eliminar cursos**, prerrequisitos y correquisitos.
- **Guardar:** persiste los cambios en `data/utp_sistemas.json` con el botón de la barra lateral.

### Modo Carga

1. Arrastre un archivo **JSON** al área de carga.
2. El validador muestra un mensaje por cada problema (estructura, ciclos, referencias, orden de semestres).
3. Si es válido, reemplaza el currículo de la sesión.

**Formato JSON esperado:**
```json
{
  "courses": [
    { "code": "SIS001", "name": "Matemáticas I", "credits": 4, "semester": 1, "semester_offered": "odd" }
  ],
  "prerequisites": [
    { "course": "SIS005", "prereq": "SIS004" }
  ],
  "co_requisites": [
    { "course": "SIS011", "co_req": "SIS012" }
  ]
}
```

`semester_offered` acepta `"odd"` (impar), `"even"` (par) o `null` (todos los semestres).

### Modo Seguimiento

- **Progreso:** cursos aprobados, créditos acumulados y porcentaje de avance.
- **Electivas:** grupos electivos y selección.
- **Simulador:** pruebe combinaciones de cursos aprobados.

## Ejecutar pruebas

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```

## Licencia

Proyecto distribuido bajo la **licencia MIT**.

**Autor:** Andrés David Rincón Salazar
**Universidad Tecnológica de Pereira, 2026**
