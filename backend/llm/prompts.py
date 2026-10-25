import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Template

from backend.config import get_settings

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
FILE_NAME = re.compile(r"^(?P<name>[a-z0-9_]+)\.(?P<version>v\d+)\.md$")


class PromptError(LookupError):
    pass


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    text: str

    @property
    def id(self):
        return f"{self.name}.{self.version}"

    def render(self, **values):
        try:
            return Template(self.text).substitute(**values)
        except KeyError as e:
            raise PromptError(f"prompt {self.id} needs value {e}") from e


@lru_cache(maxsize=1)
def catalog():
    prompts = {}
    for path in sorted(PROMPTS_DIR.glob("*.md")):
        match = FILE_NAME.match(path.name)
        if match:
            prompts.setdefault(match["name"], {})[match["version"]] = path.read_text(encoding="utf-8").strip()
    return prompts


def get(name, version=None):
    versions = catalog().get(name)
    if not versions:
        raise PromptError(f"prompt {name} not found in {PROMPTS_DIR}")
    version = version or get_settings().prompt_variants.get(name) or max(versions, key=lambda v: int(v[1:]))
    if version not in versions:
        raise PromptError(f"prompt {name} has no version {version}")
    return Prompt(name=name, version=version, text=versions[version])
