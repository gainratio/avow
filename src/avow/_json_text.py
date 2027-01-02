"""Read JSON text without letting a repeated field through.

JSON readers keep the last copy of a repeated field and drop the others without a word.
Anyone could then put a second copy in front of a signed one: a person reads the first,
while the signature covers the last. RFC 8785 forbids repeated names, so text that has one
is refused like any other text that is not valid, rather than resolved to either copy."""

from __future__ import annotations

import json
from collections import Counter
from typing import Self

from pydantic import BaseModel, ValidationError
from pydantic_core import InitErrorDetails, PydanticCustomError

from avow.errors import AvowError

type JsonText = str | bytes | bytearray


def _require_distinct_names(fields: list[tuple[str, object]]) -> None:
    """Refuse one object in which two names are equal once their escapes are decoded."""
    if len(dict(fields)) == len(fields):
        return
    [(name, _)] = Counter(name for name, _ in fields).most_common(1)
    message = "The field {name} appears twice in one object"
    problem = PydanticCustomError("field_repeated", message, {"name": repr(name)})
    details = InitErrorDetails(type=problem, input=name)
    raise ValidationError.from_exception_data("JSON text", [details])


def refuse_repeated_fields(text: JsonText) -> None:
    """Refuse valid JSON text in which any object, at any depth, repeats a field.

    Call it after the text has been validated: ``json`` accepts some text that the
    validating parser does not, so it must never be the one to decide what is JSON.
    Only names matter here, so integers stay text: Python may refuse to convert a long one."""
    json.loads(text, object_pairs_hook=_require_distinct_names, parse_int=str)


class JsonTextModel(BaseModel):
    """A model whose JSON text may give each field only once.

    Only a model that is handed the text can tell. One that is a field of another model, or
    that is built from what ``json.loads`` returned, never sees more than the last copy."""

    @classmethod
    def model_validate_json(cls, json_data: JsonText, **options: object) -> Self:
        """Validate exactly as Pydantic does, and refuse text that repeats a field.

        ``options`` are Pydantic's own. Their names differ between the versions Avow supports."""
        try:
            model = super().model_validate_json(json_data, **options)  # type: ignore[arg-type]
        except AvowError:
            # The model judged the last copy of some field. If there are two, say that instead.
            refuse_repeated_fields(json_data)
            raise
        refuse_repeated_fields(json_data)
        return model
