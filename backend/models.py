from pydantic import BaseModel, Field, model_validator
from typing import Literal


class Item(BaseModel):
    id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    day: int = Field(ge=1, le=60)
    time: str = Field(default="", pattern=r"^(?:[0-2][0-9]:[0-5][0-9])?$")
    place: str = Field(min_length=1, max_length=150)
    note: str = Field(default="", max_length=2000)
    status: Literal["候选", "计划", "已预订", "已完成", "取消"] = "计划"
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def valid(self):
        if self.time and self.time > "23:59":
            raise ValueError("无效时间")
        if (self.lat is None) != (self.lng is None):
            raise ValueError("坐标须成对填写")
        return self


class Finding(BaseModel):
    member_ids: list[str] = Field(default_factory=list)
    item_id: str = ""
    category: str
    evidence: str
    impact: str
    suggestion: str
    status: Literal["待处理", "待核实", "已解决", "明确接受"] = "待核实"


class Requirement(BaseModel):
    kind: str = ""
    priority: Literal["hard", "soft", "unclassified"] = "unclassified"
    request_id: str | None = None
    member_id: str
    text: str = ""
    status: Literal["待处理", "已纳入", "待讨论", "暂不安排"] = "待讨论"
    reason: str
    item_ids: list[str] = Field(default_factory=list)


class Plan(BaseModel):
    items: list[Item] = Field(max_length=200)
    findings: list[Finding] = Field(default_factory=list, max_length=500)
    explanation: str = Field(max_length=5000)
    requirements: list[Requirement] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def unique(self):
        if len({i.id for i in self.items}) != len(self.items):
            raise ValueError("条目ID重复")
        return self
