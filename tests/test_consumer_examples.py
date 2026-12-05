"""Generic consumer-example runner (no step — becomes live at S3).

Loads every YAML example under ``specs/architecture/consumers`` and, for each example
whose ``app.mapping`` function now exists, asserts it maps the example's input to its
output byte-for-byte. Unimplemented mappings are skipped until their story builds them,
which keeps spec_check green (this file cites the literal ``architecture/consumers``
path so spec_check treats it as the generic runner).

This file is not scoped to one story: it is the one place every consumer example is
checked, and it grows as each story adds its mapping functions.
"""

import importlib
import re
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parent.parent
_CONSUMER_DIR = _ROOT / "specs" / "architecture" / "consumers"

_YAML_BLOCK = re.compile(r"```yaml\n(.*?)```", re.DOTALL)


def _load_examples():
    examples = []
    for path in sorted(_CONSUMER_DIR.glob("*.md")):
        if path.name == "README.md":
            continue
        module_name = f"app.mapping.{path.stem.replace('-', '_')}"
        for match in _YAML_BLOCK.findall(path.read_text()):
            data = yaml.safe_load(match)
            if not isinstance(data, dict) or "id" not in data:
                continue
            examples.append((str(data["id"]), module_name, data))
    return examples


_EXAMPLES = _load_examples()


@pytest.mark.parametrize(
    ("example_id", "module_name", "example"),
    _EXAMPLES,
    ids=[example[0] for example in _EXAMPLES],
)
def test_consumer_example(example_id, module_name, example):
    """Run one consumer example through its (existing) mapping function."""
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            pytest.skip(f"{module_name} has no mapping module yet")
        raise

    fn = getattr(module, example["mapping"], None)
    if fn is None:
        pytest.skip(f"{module_name}.{example['mapping']} is not implemented yet")

    assert fn(**example["input"]) == example["output"]
