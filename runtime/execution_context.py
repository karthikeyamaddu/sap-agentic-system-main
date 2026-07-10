"""
runtime/execution_context.py
============================
The ExecutionContext class stores step outputs and resolves runtime variable references
between different steps of a workflow execution. It knows nothing about SAP and is
purely generic.
"""
from __future__ import annotations

from typing import Any

class ExecutionContext:
    """
    Manages variables and outputs across workflow execution steps.
    """

    def __init__(self) -> None:
        """Initialize an empty execution context."""
        self._outputs: dict[str, Any] = {}

    def store(self, step_id: str, result: Any) -> None:
        """
        Store the execution result of a step by its ID.
        
        If a result for step_id already exists, it is overwritten.
        """
        self._outputs[step_id] = result

    def get(self, step_id: str) -> Any:
        """
        Retrieve the execution result of a step by its ID.
        
        Raises RuntimeError if the step_id does not exist.
        """
        if step_id not in self._outputs:
            raise RuntimeError(f"Unknown workflow step: {step_id}")
        return self._outputs[step_id]

    def resolve(self, value: Any) -> Any:
        """
        Resolve a single value if it is a placeholder.
        
        Placeholder syntax: ${step_id.field_name}
        
        If value is a placeholder, it looks up the field inside the stored step result
        and returns it. Otherwise, returns the value unchanged.
        
        Raises RuntimeError on invalid placeholder syntax, unknown steps, or unknown fields.
        """
        if not isinstance(value, str):
            return value

        # Check if the string matches the placeholder format
        if value.startswith("${") and value.endswith("}"):
            content = value[2:-1].strip()
            if not content:
                raise RuntimeError(f"Bad syntax in placeholder: '{value}'")

            if "." not in content:
                raise RuntimeError(f"Bad syntax in placeholder: '{value}' (missing field separator)")

            step_id, field_name = content.split(".", 1)
            step_id = step_id.strip()
            field_name = field_name.strip()

            if not step_id or not field_name:
                raise RuntimeError(f"Bad syntax in placeholder: '{value}'")

            # Look up step_id. Raises RuntimeError if unknown step.
            step_result = self.get(step_id)

            # Resolve the field from the step result.
            return self._lookup_field(step_result, field_name)

        return value

    def resolve_args(self, val: Any) -> Any:
        """
        Recursively walk through dict, list, tuple, set, and nested structures,
        resolving any placeholder values.
        """
        if isinstance(val, dict):
            return {k: self.resolve_args(v) for k, v in val.items()}
        elif isinstance(val, list):
            return [self.resolve_args(item) for item in val]
        elif isinstance(val, tuple):
            return tuple(self.resolve_args(item) for item in val)
        elif isinstance(val, set):
            return {self.resolve_args(item) for item in val}
        else:
            return self.resolve(val)

    def _lookup_field(self, obj: Any, field_name: str) -> Any:
        """
        Recursively look up a field name inside an object or dictionary.
        Supports standard dictionary keys, attributes, nested data fields
        in response results, and list indexing for the first element.
        
        Raises RuntimeError if the field cannot be found.
        """
        # 1. If obj is a dict / Mapping
        if isinstance(obj, dict) or (hasattr(obj, "__getitem__") and hasattr(obj, "get") and hasattr(obj, "__contains__")):
            if field_name in obj:
                return obj[field_name]

        # 2. If obj has the field as a direct attribute
        if hasattr(obj, field_name):
            val = getattr(obj, field_name)
            if not callable(val):
                return val

        # If not found directly and contains dot, try nested resolution
        if "." in field_name:
            first, rest = field_name.split(".", 1)
            try:
                parent = self._lookup_field(obj, first)
                return self._lookup_field(parent, rest)
            except RuntimeError:
                pass

        # 3. If obj has a 'data' attribute (such as SAPResponseResult)
        if hasattr(obj, "data"):
            data_val = getattr(obj, "data")
            try:
                return self._lookup_field(data_val, field_name)
            except RuntimeError:
                pass

        # 4. If obj is a collection of items (such as a list of entities), check the first item
        if isinstance(obj, (list, tuple)) and len(obj) > 0:
            try:
                return self._lookup_field(obj[0], field_name)
            except RuntimeError:
                pass

        # 5. If obj supports to_dict()
        if hasattr(obj, "to_dict") and callable(getattr(obj, "to_dict")):
            try:
                d = obj.to_dict()
                if isinstance(d, dict):
                    return self._lookup_field(d, field_name)
            except RuntimeError:
                pass

        # Field not found
        raise RuntimeError(f"Unknown output field: {field_name}")
