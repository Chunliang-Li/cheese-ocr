"""Dictionary validation from the CPU engine; training APIs intentionally omitted."""
from __future__ import annotations
import dataclasses, hashlib, os
from pathlib import Path
from typing import Dict, List, Sequence


class MissingCharacterError(ValueError):
    def __init__(self, missing: Sequence[str]):
        self.missing = list(dict.fromkeys(missing))
        self.codepoints = [f"U+{ord(ch):04X}" for ch in self.missing]
        super().__init__("characters missing from dictionary: " + ", ".join(self.missing))


@dataclasses.dataclass
class CharSet:
    entries: List[str]
    use_space_char: bool
    characters: List[str]
    char_to_id: Dict[str, int]
    sha256: str
    path: str

    @classmethod
    def from_file(cls, path: os.PathLike | str, use_space_char: bool = True) -> "CharSet":
        p = Path(path)
        raw = p.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(f"dictionary {p} is not valid UTF-8: {exc}") from exc
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        entries = [ln[:-1] if ln.endswith("\r") else ln for ln in lines]
        if not entries:
            raise ValueError(f"dictionary {p} is empty")
        empties = [i + 1 for i, ch in enumerate(entries) if ch == ""]
        if empties:
            raise ValueError(f"dictionary {p} has empty entries at lines {empties[:10]}")
        seen: Dict[str, int] = {}
        for i, ch in enumerate(entries):
            if ch in seen:
                raise ValueError(f"dictionary {p} has duplicate entry {ch!r} at lines {seen[ch] + 1} and {i + 1}")
            seen[ch] = i
        if "blank" in seen:
            raise ValueError(f"dictionary {p} contains the reserved token 'blank'")
        if use_space_char and " " in seen:
            raise ValueError(
                f"dictionary {p} contains a literal space entry and --use-space-char is on; "
                "PaddleOCR appends the space class itself. Pass --no-use-space-char ONLY if "
                "the training config really had use_space_char=false."
            )
        characters = ["blank"] + entries + ([" "] if use_space_char else [])
        char_to_id = {ch: i for i, ch in enumerate(characters)}
        if len(char_to_id) != len(characters):
            raise ValueError("dictionary classes are not unique after adding blank/space")
        return cls(entries=entries, use_space_char=use_space_char, characters=characters,
                   char_to_id=char_to_id, sha256=digest, path=str(p))

    @property
    def num_classes(self) -> int:
        return len(self.characters)
