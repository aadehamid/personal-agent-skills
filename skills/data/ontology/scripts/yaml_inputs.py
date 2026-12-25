"""Translate PyYAML scalar conversion errors into the readers' YAML error path."""
import yaml


def load_yaml(stream, *, text_only=False):
    try:
        if text_only:
            return yaml.load(stream, Loader=yaml.BaseLoader)
        return yaml.safe_load(stream)
    except (ValueError, OverflowError, KeyError, IndexError, AttributeError, TypeError, RecursionError) as exc:
        # Invalid dates and explicit tags can escape SafeLoader as Python errors.
        raise yaml.YAMLError(f"invalid YAML value: {exc}") from exc
