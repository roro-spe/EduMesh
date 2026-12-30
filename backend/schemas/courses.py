from uuid import UUID, uuid4

from pydantic import BaseModel, Field, ConfigDict, model_validator


class Chapter(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    id: UUID = Field(default_factory=uuid4)
    title: str = Field("", max_length=160, pattern=r"^[^\x00]*$")
    content: str = Field("", max_length=30000, pattern=r"^[^\x00]*$")


class CourseDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120, pattern=r"^[^\x00]+$")
    description: str = Field("", max_length=1000, pattern=r"^[^\x00]*$")
    chapters: list[Chapter] = Field(default_factory=list, max_length=80)

    @model_validator(mode="after")
    def check_chapters(self):
        if len({c.id for c in self.chapters}) != len(self.chapters):
            raise ValueError("章节编号不能重复")
        if sum(len(c.content) for c in self.chapters) > 300000:
            raise ValueError("课程内容不能超过 30 万字")
        return self


class CourseChange(BaseModel):
    revision: int = Field(ge=0)


class UpdateCourse(CourseChange):
    draft: CourseDraft


class PublishCourse(CourseChange):
    class_ids: list[UUID] = Field(min_length=1, max_length=100)
