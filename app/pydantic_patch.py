# app/pydantic_patch.py
# Monkey-patch pydantic v1 to expose EmailStr for FastAPI compatibility
# This must be imported BEFORE any FastAPI imports

import pydantic
from pydantic.networks import EmailStr

# Expose EmailStr at the top level of pydantic for FastAPI's openapi.models
pydantic.EmailStr = EmailStr

# Also patch AnyHttpUrl and HttpUrl if needed
from pydantic.networks import AnyHttpUrl, HttpUrl
pydantic.AnyHttpUrl = AnyHttpUrl
pydantic.HttpUrl = HttpUrl