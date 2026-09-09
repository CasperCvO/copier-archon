from pydantic import BaseModel, ConfigDict


class Document(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_path: str
    content: str
    sha256: str
    size_bytes: int
