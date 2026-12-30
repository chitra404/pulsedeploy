from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["requested", "deploying", "healthy", "failed", "rolled_back"]


class DeploymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Must be a valid Kubernetes name, with room left for the environment suffix.
    app_name: str = Field(max_length=40, pattern=r"^[a-z]([a-z0-9-]*[a-z0-9])?$")
    image: str = Field(max_length=300, pattern=r"^[a-zA-Z0-9._/@:-]+$")
    environment: Literal["development", "staging", "production"] = "development"
    replicas: int = Field(default=1, ge=1, le=5)
    port: int = Field(default=8080, ge=1, le=65535)


class Deployment(DeploymentCreate):
    id: int
    status: Status
    message: str
    created_at: datetime
