"""Plan de estudios como grafo de prerrequisitos y correquisitos.

PrereqGraph guarda las materias, sus relaciones en ambos sentidos y los
datos del programa, y se convierte desde y hacia el JSON de un plan. No
comprueba ciclos ni contradicciones: eso lo hace ``validation`` antes de
construirlo. Para editar un plan se cambia su diccionario y se construye
otro grafo.
"""

from typing import Dict, Optional, Set, Tuple

from .models import Course, ElectiveRule


class PrereqGraph:
    """Grafo dirigido que modela las relaciones de prerrequisito entre asignaturas.

    Mantiene diccionarios paralelos para consultas eficientes en ambas
    direcciones de la dependencia (prerrequisitos y dependientes), así
    como un registro de corequisitos.

    La clase garantiza que los códigos de curso se almacenan en mayúsculas
    sin espacios, normalizando toda entrada.

    Attributes:
        courses: Mapeo de código de curso a instancia de Course.
        prerequisites: Mapeo de código de curso al conjunto de sus
            prerrequisitos directos.
        dependents: Mapeo inverso: código de curso al conjunto de cursos
            que dependen directamente de él.
        co_requisites: Mapeo de código de curso al conjunto de sus
            corequisitos (relación simétrica).
        assumed_prerequisites: Pares (curso, prerrequisito) que son un
            supuesto y no un requisito oficial.
        elective_groups: Mapeo de nombre de grupo de electivas a su regla.
        program: Nombre del programa académico.
        credit_cap: Tope de créditos por semestre del programa, si se conoce.
        source: Metadatos de procedencia del currículo (clave JSON
            'source'); se conservan al guardar.
    """

    def __init__(self) -> None:
        self.courses: Dict[str, Course] = {}
        self.prerequisites: Dict[str, Set[str]] = {}
        self.dependents: Dict[str, Set[str]] = {}
        self.co_requisites: Dict[str, Set[str]] = {}
        self.assumed_prerequisites: Set[Tuple[str, str]] = set()
        self.elective_groups: Dict[str, ElectiveRule] = {}
        self.program: str = ""
        self.credit_cap: Optional[int] = None
        self.source: Dict[str, object] = {}

    def add_course(self, course: Course) -> None:
        """Agrega un curso al grafo.

        Normaliza el código a mayúsculas sin espacios. Inicializa las
        estructuras auxiliares (prerrequisitos, dependientes,
        corequisitos) si el curso es nuevo. Los corequisitos declarados
        en el objeto Course se registran automáticamente.

        Args:
            course: Instancia de Course a agregar.

        Raises:
            ValueError: Si el código del curso está vacío.

        Complejidad: O(k) donde k es el número de corequisitos del curso.
        """
        if not course.code:
            raise ValueError("Course code is required")
        code = course.code.strip().upper()
        course.code = code
        self.courses[code] = course
        self.prerequisites.setdefault(code, set())
        self.dependents.setdefault(code, set())
        declared = {co_req.strip().upper() for co_req in course.co_requisites} - {code}
        for co_req in declared:
            self.co_requisites.setdefault(co_req, set()).add(code)
        partners = self.co_requisites.setdefault(code, set())
        # Links only to known courses so a dangling code never makes this course unplannable.
        partners.update(co_req for co_req in declared if co_req in self.courses)
        for partner in partners:
            self.co_requisites[partner].add(code)
        # Shared on purpose: the course and the graph can never disagree.
        course.co_requisites = partners

    def add_prerequisite(self, course_code: str, prereq_code: str, assumed: bool = False) -> None:
        """Agrega una relación de prerrequisito entre dos cursos.

        Establece que prereq_code debe cursarse antes que course_code.

        Args:
            course_code: Código del curso que requiere el prerrequisito.
            prereq_code: Código del curso que actúa como prerrequisito.
            assumed: True si la relación es un supuesto, no un dato oficial.

        Raises:
            ValueError: Si ambos códigos son iguales (autoprerrequisito).
            KeyError: Si alguno de los códigos no existe en el grafo.

        Complejidad: O(1).
        """
        course_code = course_code.strip().upper()
        prereq_code = prereq_code.strip().upper()
        if course_code == prereq_code:
            raise ValueError("A course cannot be its own prerequisite")
        if course_code not in self.courses or prereq_code not in self.courses:
            raise KeyError("Both course and prerequisite must exist in the graph")
        self.prerequisites.setdefault(course_code, set()).add(prereq_code)
        self.dependents.setdefault(prereq_code, set()).add(course_code)
        if assumed:
            self.assumed_prerequisites.add((course_code, prereq_code))
        else:
            self.assumed_prerequisites.discard((course_code, prereq_code))

    def add_co_requisite(self, course_code: str, co_req_code: str) -> None:
        """Agrega una relación de corequisito simétrica entre dos cursos.

        Establece que ambos cursos deben cursarse simultáneamente.

        Args:
            course_code: Código del primer curso.
            co_req_code: Código del segundo curso.

        Raises:
            ValueError: Si ambos códigos son iguales.
            KeyError: Si alguno de los códigos no existe en el grafo.

        Complejidad: O(1).
        """
        course_code = course_code.strip().upper()
        co_req_code = co_req_code.strip().upper()
        if course_code == co_req_code:
            raise ValueError("A course cannot be its own co-requisite")
        if course_code not in self.courses or co_req_code not in self.courses:
            raise KeyError("Both course and co-requisite must exist in the graph")
        self.co_requisites.setdefault(course_code, set()).add(co_req_code)
        self.co_requisites.setdefault(co_req_code, set()).add(course_code)

    def get_prerequisites(self, course_code: str) -> Set[str]:
        """Retorna los prerrequisitos directos de un curso.

        Args:
            course_code: Código del curso a consultar.

        Returns:
            Conjunto de códigos de cursos prerrequisito (copia defensiva).

        Complejidad: O(1).
        """
        return set(self.prerequisites.get(course_code.strip().upper(), set()))

    def get_dependents(self, course_code: str) -> Set[str]:
        """Retorna los cursos que dependen directamente de este.

        Args:
            course_code: Código del curso a consultar.

        Returns:
            Conjunto de códigos de cursos que tienen este como prerrequisito.

        Complejidad: O(1).
        """
        return set(self.dependents.get(course_code.strip().upper(), set()))

    def get_co_requisites(self, course_code: str) -> Set[str]:
        """Retorna los corequisitos de un curso.

        Args:
            course_code: Código del curso a consultar.

        Returns:
            Conjunto de códigos de cursos corequisito.

        Complejidad: O(1).
        """
        return set(self.co_requisites.get(course_code.strip().upper(), set()))

    def get_prerequisite_closure(self, course_code: str) -> Set[str]:
        """Calcula el cierre transitivo de prerrequisitos.

        Obtiene todos los cursos que deben aprobarse directa o
        indirectamente antes de poder cursar el curso dado.

        Args:
            course_code: Código del curso a consultar.

        Returns:
            Conjunto con todos los prerrequisitos (directos e indirectos).

        Complejidad: O(V + E) en el peor caso.
        """
        closure: Set[str] = set()
        pending = [course_code.strip().upper()]
        while pending:
            new = self.get_prerequisites(pending.pop()) - closure
            closure |= new
            pending.extend(new)
        return closure

    def completed_credits(self, completed: Set[str]) -> int:
        """Calcula el total de créditos de un conjunto de cursos completados.

        Args:
            completed: Conjunto de códigos de cursos aprobados.

        Returns:
            Suma de créditos de los cursos aprobados que existen en el grafo.

        Complejidad: O(k) donde k = |completed|.
        """
        return sum(
            self.courses[code].credits
            for code in completed
            if code in self.courses
        )

    def to_dict(self) -> Dict[str, object]:
        """Convierte el grafo completo a un diccionario serializable.

        La salida es estable: no depende del orden interno de los
        conjuntos y cada par de corequisitos aparece una sola vez.

        Returns:
            Diccionario con los datos del programa, las reglas de
            electivas, los cursos y las aristas de prerrequisito y
            corequisito.

        Complejidad: O(V + E log E).
        """
        data: Dict[str, object] = {"source": self.source} if self.source else {}
        return {
            **data,
            "program": self.program,
            "credit_cap": self.credit_cap,
            "elective_groups": [
                {"name": name, "required": rule.required, "assumed": rule.assumed}
                for name, rule in self.elective_groups.items()
            ],
            "courses": [course.to_dict() for course in self.courses.values()],
            "prerequisites": [
                {"course": course, "prereq": prereq}
                | ({"assumed": True} if (course, prereq) in self.assumed_prerequisites else {})
                for course in self.courses
                for prereq in sorted(self.prerequisites[course])
            ],
            "co_requisites": [
                {"course": course, "co_req": co_req}
                for course in self.courses
                for co_req in sorted(self.co_requisites[course])
                if course < co_req
            ],
        }

    @staticmethod
    def from_dict(data: Dict[str, object]) -> "PrereqGraph":
        """Construye un PrereqGraph desde un diccionario.

        Args:
            data: Diccionario en el formato generado por to_dict(). Si
                falta 'program' se usa 'source.program'.

        Returns:
            Nueva instancia de PrereqGraph poblada con los datos.

        Complejidad: O(V + E).
        """
        graph = PrereqGraph()
        graph.source = dict(data.get("source") or {})
        graph.program = str(data.get("program") or graph.source.get("program") or "")
        graph.credit_cap = data.get("credit_cap")
        graph.elective_groups = {
            rule["name"].strip(): ElectiveRule(rule["required"], rule.get("assumed", False))
            for rule in data.get("elective_groups", [])
        }
        for entry in data.get("courses", []):
            course = Course.from_dict(entry)
            graph.add_course(course)
        for edge in data.get("prerequisites", []):
            graph.add_prerequisite(
                str(edge["course"]), str(edge["prereq"]), assumed=edge.get("assumed", False)
            )
        for edge in data.get("co_requisites", []):
            graph.add_co_requisite(str(edge["course"]), str(edge["co_req"]))
        return graph
