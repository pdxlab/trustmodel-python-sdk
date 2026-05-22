"""
Pydantic v1/v2 compatibility layer for the TrustModel SDK.
"""

from __future__ import annotations

from typing import Any, Dict

PYDANTIC_V2 = False
try:
    import pydantic

    PYDANTIC_V2 = int(pydantic.VERSION.split(".")[0]) >= 2
except Exception:
    pass

if PYDANTIC_V2:
    from pydantic import BaseModel, ConfigDict, Field, field_validator
else:
    from pydantic import BaseModel as _PydanticV1BaseModel
    from pydantic import Field
    from pydantic import validator as _pydantic_validator

    def ConfigDict(**kwargs: Any) -> Dict[str, Any]:  # type: ignore[no-redef]
        return kwargs

    class BaseModel(_PydanticV1BaseModel):  # type: ignore[no-redef]
        class Config:
            use_enum_values = True

        def model_dump(self, **kwargs: Any) -> Dict[str, Any]:
            # Pydantic v2's ``model_dump(mode="json", ...)`` doesn't
            # exist on v1's ``dict()`` — strip the v2-only kwarg(s)
            # before falling through so callers can write v2 idioms
            # and still run on 3.7-bound Pydantic v1.
            kwargs.pop("mode", None)
            return self.dict(**kwargs)

        @classmethod
        def model_validate(cls, obj: Any, **_kwargs: Any) -> BaseModel:  # type: ignore[override]
            """v2-style validator. Pydantic v1 exposes ``parse_obj`` for
            the same operation; this shim lets the rest of the SDK use
            the v2 idiom uniformly without branching on the runtime
            Pydantic version at every call site.

            Extra kwargs (``strict``, ``from_attributes``, ``context``,
            …) v2 supports are silently dropped on v1 — none of the
            SDK's call sites pass them, and matching the v2 signature
            keeps mypy happy when it type-checks against a v2 install.
            """
            return cls.parse_obj(obj)

    def field_validator(*fields: str, mode: str = "after") -> Any:  # type: ignore[no-redef]
        pre = mode == "before"

        def decorator(func: Any) -> Any:
            if isinstance(func, classmethod):
                func = func.__func__
            return _pydantic_validator(*fields, pre=pre, allow_reuse=True)(func)

        return decorator


__all__ = [
    "BaseModel",
    "ConfigDict",
    "Field",
    "field_validator",
    "PYDANTIC_V2",
]
