# PrereqFlow

[Versión en español](README.es.md)

<!-- TODO(user): add "Live demo: <url>" here once the app is deployed on Streamlit Community Cloud. -->

**Which courses can't you afford to fail?** A university degree is a prerequisite graph: fail one course and every course that depends on it moves back a semester, sometimes pushing back graduation. PrereqFlow models a curriculum as a directed acyclic graph, builds a semester plan under your credit cap, and marks every course whose failure delays your degree.

![Semester plan with critical courses in orange; failing IS634 in semester 6 pushes four courses back and graduation from semester 10 to 11](docs/img/plan-slack.webp)

## The answer for the UTP curriculum

Source: `data/utp_sistemas.json`, Ingeniería de Sistemas y Computación (SNIES 269), Universidad Tecnológica de Pereira. Semester layout, codes and credits come from the official plan page (retrieved 2026-11-07; the page publishes no plan version or agreement number), and prerequisites come from the 2018 course syllabi. The full list of sources is in the file's `source` key.

Prerequisites alone force a degree of at least **7 semesters**, even with unlimited credits. These chains set that minimum; every semester you lose on one of them comes out of the buffer the official 10-semester layout gives you (3 semesters for each of these courses). Solid arrows are prerequisites, dotted links are co-requisites (taken in the same semester), and `S` is the semester in the official layout.

```mermaid
flowchart LR
    CB1B3["CB1B3 Matemáticas Fundamentales<br/>S1"]
    IS105["IS105 Programación I<br/>S1"]
    CB234["CB234 Física I<br/>S2"]
    CB2A3["CB2A3 Cálculo Diferencial<br/>S2"]
    IS284["IS284 Programación II<br/>S2"]
    CB334["CB334 Física II<br/>S3"]
    CB342["CB342 Laboratorio de Física II<br/>S3"]
    CB3A4["CB3A4 Cálculo Integral<br/>S3"]
    IS304["IS304 Estructura de Datos<br/>S3"]
    CB434["CB434 Física III<br/>S4"]
    CB442["CB442 Laboratorio de Física III<br/>S4"]
    IS644["IS644 Base de Datos I<br/>S6"]
    IS714["IS714 Ingeniería de Software I<br/>S7"]
    IS723["IS723 Comunicaciones I<br/>S7"]
    IS823["IS823 Comunicaciones II<br/>S8"]
    IS842["IS842 Legislación, Ética y Contratación<br/>S8"]
    IS873["IS873 Laboratorio de Software<br/>S9"]
    IS953["IS953 Administración de Proyectos de Software<br/>S9"]
    IS023["IS023 Auditoría de Sistemas<br/>S10"]
    IS042["IS042 Planeación Estratégica de Sistemas<br/>S10"]
    IS923["IS923 Comunicaciones III<br/>S9"]
    IS924["IS924 Arquitectura Cliente Servidor<br/>S9"]
    IS962["IS962 Proyecto de Grado I<br/>S9"]
    CB1B3 --> CB2A3
    CB2A3 --> CB3A4
    IS105 --> IS284
    IS284 --> IS304
    IS304 --> IS644
    IS644 --> IS714
    IS714 --> IS842
    IS842 --> IS042
    IS714 --> IS873
    IS873 --> IS962
    IS714 --> IS953
    IS953 --> IS023
    CB234 --> CB334
    CB334 --> CB434
    CB434 --> IS723
    IS723 --> IS823
    IS823 --> IS923
    IS823 --> IS924
    CB234 --> CB342
    CB342 --> CB442
    CB234 -.- CB2A3
    CB334 -.- CB342
    CB334 -.- CB3A4
    CB434 -.- CB442
    classDef critical fill:#fff1e0,stroke:#fb8500,stroke-width:2px,color:#023047
    class CB1B3,IS105,CB234,CB2A3,IS284,CB334,CB342,CB3A4,IS304,CB434,CB442,IS644,IS714,IS723,IS823,IS842,IS873,IS953,IS023,IS042,IS923,IS924,IS962 critical
```

The credit cap is what eats that buffer. With the 56 required courses (171 credits) and 18 credits per semester, the shortest possible plan is exactly 10 semesters, so a dozen or more courses end up with no slack at all; in the screenshot above, failing IS634 Electrónica Digital moves graduation to semester 11. At 20 credits per semester the shortest plan is 9 semesters.

The official layout puts IS873 Laboratorio de Software and its dependent IS962 Proyecto de Grado I in the same semester (9), which the prerequisite graph does not allow.

To regenerate the diagram from the data:

```bash
python -c "from prereqflow.io import load_graph_from_json as l; from prereqflow.critical_path import critical_path as c, earliest_semesters as e; from prereqflow.visualization import critical_chain_mermaid as m; g = l('data/utp_sistemas.json'); print(m(g, c(g, max(e(g).values())), {k: v.semester for k, v in g.courses.items()}))"
```

## Features

- **Critical courses.** Every course in your plan shows its slack in text and colour: critical (0), 1 semester, or 2 or more. The prerequisite graph uses the same colours, one column per planned semester.
- **"What if I fail…"** Pick any course in the plan to see your new graduation semester, every course that gets pushed back, and the semesters where the shifted courses would exceed your credit cap.

  ![Failing IS634 in semester 6: graduation moves from semester 10 to 11 and the table lists the five courses that move](docs/img/what-if.webp)

- **Four plan modes and a comparison.** Optimal (integer programming), Balanced, Fast and Low risk, compared on number of semesters and how even the credit load is.

  ![Mode comparison: the optimal plan proves 10 semesters with a 0.3-credit standard deviation](docs/img/mode-comparison.webp)

- **Already passed courses.** Mark them and everything is recomputed for the rest of your degree.
- **Editor, upload and progress tracking.** Edit courses and requisites live and save them to JSON, load your own curriculum (validated: cycles, missing references, semester order), and record completed semesters.

Electives are left out of the plan by default: the data lists 25 elective options but not how many of each group you must take, so including them plans all 25 (220 credits instead of 184).

## How it works

- **Earliest semester (ES):** the first semester a course can be taken, following prerequisites, co-requisites (same semester) and odd/even offering.
- **Latest semester (LS):** the last semester a course can be taken without moving graduation past the end of the plan.
- **Slack = LS − planned semester.** Slack 0 means failing the course in its planned semester delays graduation, whatever else you do. This ignores the credit cap, so slack is an upper bound: with a full load, a course with slack can still cause a delay, which is why the what-if view also checks the cap.
- **Optimal plan (ILP):** one binary variable per course and semester; prerequisites, co-requisites, offering parity, minimum earned credits and the credit cap are constraints. It first minimises the number of semesters, then the gap between the heaviest and lightest semester, solved with PuLP and CBC. If the solver cannot prove the optimum within 10 seconds, the app shows the best heuristic plan and says so. On the UTP data it proves the optimum in under a second.

## Run it

Requires **Python 3.12** (the version tested; `pyproject.toml` declares `>=3.12` because current networkx and Streamlit need it).

```bash
git clone https://github.com/1594-adrs/PrereqFlow
cd PrereqFlow
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
.venv/bin/streamlit run main.py
```

The app opens at `http://localhost:8501`. The only file it writes is `data/utp_sistemas.json`, when you save from the editor; the CBC solver uses temporary files in the system temp directory and deletes them after each solve.

**Streamlit Community Cloud:** point the app at `main.py` and pick Python 3.12 under *Advanced settings* (Community Cloud ignores `runtime.txt`). `requirements.txt` has the runtime dependencies and `.streamlit/config.toml` the light and dark theme.

## Tests

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```

## Project layout

```
main.py                  Streamlit entry point
prereqflow/
  models.py, graph.py    Course and PrereqGraph (DAG)
  planner.py             heuristic planner (balanced, fast, low risk)
  optimizer.py           optimal planner (ILP) and mode comparison
  critical_path.py       ES, LS, slack, critical chains, failure simulation
  validation.py          curriculum checks for uploads
  visualization.py       PyVis graph and Mermaid critical chain
  editor.py, uploader.py, tracker.py, io.py, utils.py
  modes/                 one Streamlit screen per mode
data/utp_sistemas.json   UTP curriculum with sources
examples/                other curricula in JSON
docs/                    architecture notes and screenshots
tests/                   pytest suite
```

## License

MIT. Author: Andrés David Rincón Salazar.
