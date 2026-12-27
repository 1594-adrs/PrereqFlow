# PrereqFlow

[Versión en español](README.es.md)

<!-- TODO(user): add "Live demo: <url>" here once the app is deployed on Streamlit Community Cloud. -->

**How fast can you really finish your degree, and which route protects your results?** PrereqFlow reads a curriculum as a prerequisite graph and compares three complete routes to graduation: Fast, Balanced and Safe. For every semester it shows the load in hours, the risk, and the key courses to look after. The interface is in Spanish.

![Route comparison for the UTP curriculum: realistic duration, repeated credits and weekly hours of the Fast, Balanced and Safe routes](docs/img/routes.webp)

## What it answers

- **How long will it take?** The shortest possible route, with a proof when it is the minimum, next to a realistic range that counts failed courses.
- **Which route fits me?** What you gain and what you give up with each one: semesters, credits you will likely repeat, and hours per week.
- **What matters this semester?** The key courses, with the reason: how many courses they open, how much of the load they are, and whether repeating one pushes graduation back.
- **What if I repeat a course?** The whole route is planned again without exceeding its load.
- **What about the curriculum itself?** The Programa page lists contradictions, overloaded semesters, bottlenecks and requirements without an official source, so an institution can fix or publish them.

![One semester: load, risk, key courses and the full route as a graph](docs/img/semester.webp)

You can mark the courses you have passed, choose electives, edit the curriculum or upload your own, and download the route as a printable document. Your progress lives in the page address, so a bookmark restores it and anyone with the link can see it.

## The UTP example

`data/utp_sistemas.json` is the Ingeniería de Sistemas y Computación curriculum of the Universidad Tecnológica de Pereira: 61 courses and 184 credits to graduate. Starting from zero, with up to 21 credits per semester:

| Route | If you pass everything | Realistic | Credits repeated, on average | Busiest semester |
|---|---|---|---|---|
| Fast | 9 semesters | 11 or 12 | 26.7 | 63 h per week |
| Balanced | 10 semesters | 12 or 13 | 24.4 | 57 h per week |
| Safe | 11 semesters | 13 or 14 | 22.1 | 51 h per week |

The Safe route repeats less and asks for fewer hours, but the Fast route still finishes earlier. The app says so instead of hiding it.

## What is data and what is assumed

- **Data:** courses, credits, suggested semesters and most prerequisites come from the official plan page and the course syllabi. The `source` key of the file lists every source and what was not found.
- **Assumed, and editable in the app:** a 10 % chance of failing each course, and 5 % higher odds of failing for each credit above 15 in a semester. These are not university statistics. The studies we found do not measure failure per added credit, and several find no harm from heavier loads.
- **Assumed in the UTP file:** how many electives each group requires, and that Proyecto de Grado I comes before Proyecto de Grado II. The 21-credit cap is the busiest semester of the official plan, not an enrolment rule.
- **Hours:** 48 hours of work per credit (Colombian Decreto 1330 of 2019) over 16 weeks, which is also an assumption.

## How it works

1. **Routes.** A list scheduler places courses by the length of the chain they open, respecting prerequisites, co-requisites, odd or even offering, minimum earned credits and the load limit. A lower bound on the number of semesters proves when the result is the minimum.
2. **Risk.** Candidate routes are screened with a short simulation, and the chosen ones run 2,401 times with a fixed seed. A failed course is taken again and the rest is replanned within the load of the route.
3. **Choice.** Fast takes the fewest semesters. Safe is among those that repeat the fewest credits and, of these, the likeliest to finish on time. Balanced is the compromise between both. When two of them are the same route, the app says so.

It needs only Streamlit and NumPy: there is no solver and no database.

## Run it

Requires **Python 3.12**.

```bash
git clone https://github.com/1594-adrs/PrereqFlow
cd PrereqFlow
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
.venv/bin/streamlit run main.py
```

The app opens at `http://localhost:8501` and never writes to disk. Uploaded curricula stay in the server's memory and can be opened by anyone with their link, so download yours to keep it.

**Streamlit Community Cloud:** point the app at `main.py` and pick Python 3.12 under *Advanced settings*.

## Your own curriculum

Upload a JSON file on the Programa page (256 KB and 150 courses at most). `examples/` has 11 sample curricula. Only `code`, `name` and `credits` are required for each course:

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

`semester_offered` accepts `"odd"`, `"even"` or `null` (every semester). Add `"assumed": true` to a prerequisite or an elective group that has no official source, and the app will label it.

## Tests

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```

## Project layout

```
main.py                    entry point and navigation
prereqflow/
  models.py, graph.py      courses and prerequisite graph
  validation.py, io.py     curriculum checks and loading
  routes.py                the three routes and the key courses
  simulation.py            planning and repeat simulation
  diagnosis.py             curriculum findings for institutions
  route_graph.py           the route as an SVG graph
  state.py, style.py       session, address and shared formatting
  pages/                   one file per page, plus the printable document
data/utp_sistemas.json     UTP curriculum with its sources
examples/                  other curricula
```

## License

MIT. Author: Andrés David Rincón Salazar.
