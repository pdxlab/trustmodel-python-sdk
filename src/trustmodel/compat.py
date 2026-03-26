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
            return self.dict(**kwargs)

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
