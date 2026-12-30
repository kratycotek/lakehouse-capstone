"""Write a Power BI model as TMDL: one text file per table, the format that Power BI Desktop saves."""

import json
import re
import shutil
import textwrap
import uuid
from collections.abc import Mapping
from pathlib import Path

# Objects inside another object, and the word TMDL uses for them.
CHILDREN = {
    "columns": "column",
    "measures": "measure",
    "partitions": "partition",
    "annotations": "annotation",
    "extendedProperties": "extendedProperty",
}
EXPRESSIONS = {"measure", "expression"}  # their formula follows the name


def write_model(folder: Path, compatibility_level: int, model: Mapping[str, object]) -> None:
    """Replace the whole definition, so a table that was removed doesn't stay behind."""
    if folder.exists():
        shutil.rmtree(folder)
    tables, relationships = _objects(model["tables"]), _objects(model["relationships"])
    _write(folder / "database.tmdl", [f"database\n\tcompatibilityLevel: {compatibility_level}"])
    _write(folder / "relationships.tmdl", [_relationship(link) for link in relationships])
    _write(folder / "expressions.tmdl", [_describe("expression", e) for e in _objects(model["expressions"])])
    for table in tables:
        _write(folder / "tables" / f"{table['name']}.tmdl", [_describe("table", table)])
    settings = {
        key: value for key, value in model.items() if key not in ("tables", "relationships", "expressions")
    }
    order = "\n".join(f"ref table {_quoted(str(table['name']))}" for table in tables)
    _write(folder / "model.tmdl", [_describe("model", {"name": "Model", **settings}), order])


def _describe(kind: str, item: Mapping[str, object], path: str = "", indent: str = "") -> str:
    """One object with its properties and everything inside it."""
    name, inside = str(item["name"]), indent + "\t"
    path = f"{path}/{kind}:{name}"
    if kind == "annotation":
        return f"{indent}annotation {name} = {item['value']}"
    if kind == "extendedProperty":
        return f"{indent}extendedProperty {name} =\n{_block(json.dumps(item['value'], indent=2), inside)}"
    head = f"{indent}{kind} {_quoted(name)}"
    if kind in EXPRESSIONS or item.get("type") == "calculated" and kind == "column":
        head += _assigned(item["expression"], inside)
    if kind == "partition":
        head += f" = {_source(item)['type']}"
    description = item.get("description")
    lines = [f"{indent}/// {line}" for line in str(description).splitlines()] if description else []
    lines += [head, *_properties(item, inside)]
    if kind in ("table", "column", "measure", "expression"):  # the same object keeps its tag in every build
        lines.append(f"{inside}lineageTag: {uuid.uuid5(uuid.NAMESPACE_URL, path)}")
    if kind == "partition":
        lines.append(f"{inside}source{_assigned(_source(item)['expression'], inside, own_lines=True)}")
    if "formatStringDefinition" in item:
        definition = item["formatStringDefinition"]
        assert isinstance(definition, Mapping)
        lines.append(f"\n{inside}formatStringDefinition{_assigned(definition['expression'], inside)}")
    if "relatedColumnDetails" in item:  # only field parameters have these
        columns: list[str] = re.findall(r"'groupingColumn': '([^']+)'", str(item["relatedColumnDetails"]))
        lines.append(f"\n{inside}relatedColumnDetails\n{inside}\tgroupByColumn: {_quoted(columns[0])}")
    children = [
        _describe(child, entry, path, inside)
        for key, child in CHILDREN.items()
        for entry in _objects(item.get(key, []))
    ]
    return "\n\n".join(["\n".join(lines), *children])


def _properties(item: Mapping[str, object], indent: str) -> list[str]:
    skipped = {
        "name",
        "description",
        "expression",
        "source",
        "type",
        "kind",
        "formatStringDefinition",
        "relatedColumnDetails",
        *CHILDREN,
    }
    lines: list[str] = []
    for key, value in item.items():
        if key in skipped or value is False:
            continue
        if value is True:
            lines.append(f"{indent}{key}")
        else:
            lines.append(f"{indent}{key}: {_quoted(str(value)) if key == 'sortByColumn' else value}")
    return lines


def _relationship(link: Mapping[str, object]) -> str:
    ends = [
        f"\t{side}Column: {_quoted(str(link[f'{side}Table']))}.{_quoted(str(link[f'{side}Column']))}"
        for side in ("from", "to")
    ]
    many = ["\ttoCardinality: many"] if link.get("toCardinality") == "many" else []
    return "\n".join([f"relationship {link['name']}", *many, *ends])


def _assigned(formula: object, indent: str, *, own_lines: bool = False) -> str:
    """Put a short formula on the same line, and a longer one in a block below."""
    text = "\n".join(str(line) for line in formula) if isinstance(formula, list) else str(formula)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    first, _, rest = text.strip().partition("\n")
    text = f"{first}\n{textwrap.dedent(rest)}" if rest and not isinstance(formula, list) else text.strip()
    return f" =\n{_block(text, indent + '\t')}" if own_lines or "\n" in text else f" = {text}"


def _block(text: str, indent: str) -> str:
    return "\n".join(f"{indent}\t{line}".rstrip() for line in text.splitlines())


def _quoted(name: str) -> str:
    return name if re.fullmatch(r"\w+", name) else "'" + name.replace("'", "''") + "'"


def _source(partition: Mapping[str, object]) -> Mapping[str, object]:
    source = partition["source"]
    assert isinstance(source, Mapping)
    return source  # pyright: ignore[reportUnknownVariableType]


def _objects(items: object) -> list[Mapping[str, object]]:
    assert isinstance(items, list)
    return items  # pyright: ignore[reportUnknownVariableType]


def _write(path: Path, parts: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text("\n\n".join(parts) + "\n")
