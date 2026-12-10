"""The project stage's repair rules. Each works on the exported YAML and files (or the game's own data, read only),
never inside the editor, so the same rules can feed a converter that replaces the editor step (docs/plan.md, U2).

A rule is a function (ctx) -> None that adds to ctx.overlay ({project-relative posix path: bytes, str, or None to
leave the file out}) and logs what it changed. ctx.text(rel) is a file's current text: the overlay's if a rule
already changed it, else the export's.
"""
