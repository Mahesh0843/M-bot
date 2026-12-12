from typing import Literal

from pydantic import BaseModel

MediaType = Literal["movie", "tv"]


class TitleSummary(BaseModel):
    id: int
    media_type: MediaType
    title: str
    year: str = ""
    rating: float = 0.0
    poster_path: str | None = None
    overview: str = ""


class Title(TitleSummary):
    runtime: int | None = None
    genres: list[str] = []
    cast: list[str] = []
    tagline: str = ""
    seasons: int | None = None


class Provider(BaseModel):
    id: int
    name: str
    logo_path: str | None = None
    may_have_4k: bool = False


class WatchOptions(BaseModel):
    region: str
    link: str | None = None
    stream: list[Provider] = []
    free: list[Provider] = []
    rent: list[Provider] = []
    buy: list[Provider] = []

    @property
    def is_empty(self) -> bool:
        return not (self.stream or self.free or self.rent or self.buy)
