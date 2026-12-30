from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints


_TEXT = StringConstraints(strip_whitespace=True, min_length=1, max_length=120)


class ClassRequest(BaseModel):
    name: Annotated[str, _TEXT]
    course_id: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] = None
    course_ids: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]] = Field(default_factory=list)

    @property
    def selected_courses(self) -> list[str]:
        return list(dict.fromkeys(([self.course_id] if self.course_id else []) + self.course_ids))


class ClassCourses(BaseModel):
    course_ids: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]]


class ExamCourse(BaseModel):
    course_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class RemediationRequest(BaseModel):
    knowledge_tag: Annotated[str, StringConstraints(min_length=1, max_length=128)]
