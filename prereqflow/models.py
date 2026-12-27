"""Modelo de datos del dominio académico.

Define Course, una asignatura con sus atributos académicos, y
ElectiveRule, cuántas materias se eligen de un grupo de electivas.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Union

_PARITY_OFFERINGS = {"odd": [1], "even": [2]}


def parse_semester_offered(value: Union[str, List[int], None]) -> Optional[List[int]]:
    """Normaliza la oferta de un curso a la lista interna de semestres.

    Acepta ``'odd'`` (impar), ``'even'`` (par), ``None`` (ambos) o una
    lista de semestres; las listas contenidas en {1, 2} se interpretan
    como paridad.

    Raises:
        ValueError: Si el valor no es una oferta reconocida.
    """
    if value is None:
        return None
    if isinstance(value, str):
        key = value.strip().lower()
        if key not in _PARITY_OFFERINGS:
            raise ValueError(
                f"semester_offered inválido: {value!r} (use 'odd', 'even' o null)"
            )
        return list(_PARITY_OFFERINGS[key])
    semesters = [int(semester) for semester in value]
    if not semesters or any(semester <= 0 for semester in semesters):
        raise ValueError(f"semester_offered inválido: {value!r}")
    return semesters


@dataclass(frozen=True)
class ElectiveRule:
    """Cuántas materias se eligen de un grupo de electivas.

    Attributes:
        required: Número de materias que hay que aprobar del grupo.
        assumed: True si el número es un supuesto y no un dato oficial.
    """
    required: int
    assumed: bool = False


@dataclass
class Course:
    """Representa una asignatura universitaria dentro del plan de estudios.

    Cada Course encapsula la información académica completa de una materia:
    código único, nombre, créditos, área, prerrequisitos y corequisitos,
    semestre sugerido, disponibilidad y metadatos adicionales.

    Attributes:
        code: Código único de la asignatura (ej. SIS018).
        name: Nombre completo de la asignatura.
        credits: Número de créditos académicos. Valor por defecto 3.
        semester: Semestre sugerido en el plan de estudios.
        area: Área académica (Matemáticas, Computación, Física, etc.).
        elective_group: Grupo electivo al que pertenece, si aplica.
        min_completed_credits: Mínimo de créditos aprobados requeridos.
        required: True si es obligatoria, False si es electiva.
        co_requisites: Conjunto de códigos de cursos que deben tomarse
            simultáneamente. Al agregar el curso a un PrereqGraph pasa a
            ser el mismo conjunto que guarda el grafo.
        difficulty: Nivel de dificultad estimado (1.0 por defecto).
        semester_offered: Semestres en que se ofrece el curso. Acepta
            'odd', 'even' o una lista; se normaliza a lista ([1] impar,
            [2] par). None = todos los semestres.
        metadata: Diccionario para metadatos adicionales extensibles.
    """
    code: str
    name: str
    credits: int = 3
    semester: Optional[int] = None
    area: Optional[str] = None
    elective_group: Optional[str] = None
    min_completed_credits: Optional[int] = None
    required: bool = True
    co_requisites: Set[str] = field(default_factory=set)
    difficulty: float = 1.0
    semester_offered: Optional[List[int]] = None
    metadata: Dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.semester_offered = parse_semester_offered(self.semester_offered)

    def to_dict(self) -> Dict[str, object]:
        """Convierte el curso a un diccionario serializable a JSON.

        Returns:
            Diccionario con todos los atributos del curso. Los conjuntos
            se convierten a listas ordenadas para serialización.
        """
        return {
            "code": self.code,
            "name": self.name,
            "credits": self.credits,
            "semester": self.semester,
            "area": self.area,
            "elective_group": self.elective_group,
            "required": self.required,
            "co_requisites": sorted(self.co_requisites),
            "min_completed_credits": self.min_completed_credits,
            "difficulty": self.difficulty,
            "semester_offered": self.semester_offered,
            "metadata": self.metadata,
        }

    def is_offered_in_semester(self, semester: int) -> bool:
        """Determina si el curso se ofrece en un semestre específico.

        Si el curso no tiene restricción de oferta (semester_offered es
        None), se considera disponible en cualquier semestre. Si la
        oferta está restringida a semestres 1 y/o 2, se normaliza el
        semestre consultado a 1 (impar) o 2 (par).

        Args:
            semester: Número de semestre a consultar (1-indexed).

        Returns:
            True si el curso se ofrece en el semestre indicado.
        """
        if self.semester_offered is None:
            return True
        offered_semesters = set(self.semester_offered)
        if offered_semesters.issubset({1, 2}):
            normalized = 2 if semester % 2 == 0 else 1
            return normalized in offered_semesters
        return semester in offered_semesters

    @staticmethod
    def from_dict(data: Dict[str, object]) -> "Course":
        """Crea una instancia de Course desde un diccionario.

        Realiza conversión de tipos y limpieza de espacios en blanco.
        Los valores ausentes se reemplazan por None o valores por defecto.

        Args:
            data: Diccionario con los atributos del curso.

        Returns:
            Nueva instancia de Course construida desde el diccionario.
        """
        return Course(
            code=str(data.get("code", "")).strip(),
            name=str(data.get("name", "")).strip(),
            credits=int(data.get("credits", 3)),
            semester=data.get("semester"),
            area=data.get("area"),
            elective_group=(data.get("elective_group") or "").strip() or None,
            required=bool(data.get("required", True)),
            co_requisites=set(data.get("co_requisites", [])),
            min_completed_credits=(int(data.get("min_completed_credits")) if data.get("min_completed_credits") is not None else None),
            difficulty=float(data.get("difficulty", 1.0)),
            semester_offered=data.get("semester_offered"),
            metadata=dict(data.get("metadata", {})),
        )
