"""Plant small faults (mutants) in Python source.

``build_plan(source)`` walks the AST once and lists every *site* (a place that can
be mutated) and every *mutant* (one concrete change at a site). ``instrument``
then turns the same source into runnable code, either the original with a probe on
every site, or one mutant with a probe on its own site.

Line numbers are never changed, so a run of the original and a run of a mutant can
be compared step by step.
"""

from __future__ import annotations

import ast
import copy
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

OPERATORS = {
    "ROR": "relational operator replaced",
    "AOR": "arithmetic operator replaced",
    "LCR": "logical connector swapped",
    "CRP": "constant changed",
    "NOT": "negation removed",
    "MMS": "min/max swapped",
    "SDL": "statement deleted",
}

_CMP_TEXT = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==",
             ast.NotEq: "!=", ast.In: "in", ast.NotIn: "not in", ast.Is: "is",
             ast.IsNot: "is not"}
# The first replacement moves the boundary; the second flips the decision.
_CMP_SWAP = {ast.Lt: (ast.LtE, ast.GtE), ast.LtE: (ast.Lt, ast.Gt),
             ast.Gt: (ast.GtE, ast.LtE), ast.GtE: (ast.Gt, ast.Lt),
             ast.Eq: (ast.NotEq,), ast.NotEq: (ast.Eq,), ast.In: (ast.NotIn,),
             ast.NotIn: (ast.In,), ast.Is: (ast.IsNot,), ast.IsNot: (ast.Is,)}
_BIN_TEXT = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/",
             ast.FloorDiv: "//", ast.Mod: "%"}
_BIN_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div,
             ast.Div: ast.Mult, ast.FloorDiv: ast.Mult, ast.Mod: ast.Mult}

# Type hints, decorators and format specs are not behaviour we want to mutate.
_SKIP_FIELDS = {"annotation", "returns", "type_params", "decorator_list",
                "format_spec", "pattern", "type_comment"}
_NOISE_CALLS = {"print", "log", "debug", "info", "warning", "warn", "error", "exception"}


@dataclass
class Site:
    id: int
    node: ast.AST
    kind: str        # "expr": its value can be probed; "stmt": only reachable or not
    func: str


@dataclass
class Mutant:
    id: int
    site: int
    kind: str
    op: str
    line: int
    end_line: int
    func: str
    before: str = ""
    after: str = ""
    make: Optional[Callable[[ast.AST], ast.AST]] = field(default=None, repr=False)

    def to_dict(self) -> dict:
        return {"id": self.id, "op": self.op, "op_title": OPERATORS[self.op],
                "line": self.line, "end_line": self.end_line, "func": self.func,
                "before": self.before, "after": self.after}


@dataclass
class Plan:
    source: str
    tree: ast.Module
    sites: list[Site]
    mutants: list[Mutant]


def _is_text(node) -> bool:
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)))


def _call_name(node) -> str:
    f = node.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


def _is_guard(node) -> bool:
    """``if __name__ == "__main__"`` and ``if TYPE_CHECKING`` never run under test."""
    if not isinstance(node, ast.If):
        return False
    names = {n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)}
    return bool(names & {"__name__", "TYPE_CHECKING"})


def _with(**changes):
    """A mutation that copies the node and changes some of its fields."""
    def make(node):
        new = copy.copy(node)
        for k, v in changes.items():
            setattr(new, k, v)
        return new
    return make


def _changed_constant(node):
    """The constant a mutant puts in place of ``node``, or None."""
    if not isinstance(node, ast.Constant) or type(node.value) not in (bool, int, float):
        return None
    v = node.value
    new = (not v) if isinstance(v, bool) else v + 1 if isinstance(v, int) else (v * 2 or 1.0)
    return ast.copy_location(ast.Constant(new), node)


class _Finder:
    def __init__(self):
        self.sites: list[Site] = []
        self.mutants: list[Mutant] = []
        self.scope: list[str] = []
        self.handled: set[int] = set()      # constants mutated as part of their parent

    def add(self, node, kind, changes):
        func = ".".join(self.scope) or "<module>"
        site = Site(len(self.sites), node, kind, func)
        self.sites.append(site)
        for op, make in changes:
            self.mutants.append(Mutant(len(self.mutants) + 1, site.id, kind, op, node.lineno,
                                       node.end_lineno, func, make=make))

    def walk(self, node):
        if _is_guard(node):
            return
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id.startswith("__") for t in targets):
                return
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) \
                and _call_name(node.value) in _NOISE_CALLS:
            return
        changes = self.changes(node)
        if changes:
            self.add(node, "stmt" if isinstance(node, ast.stmt) else "expr", changes)
        if isinstance(node, ast.Raise):
            return                      # error-message text is not worth mutating
        scoped = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        if scoped:
            self.scope.append(node.name)
        for name, value in ast.iter_fields(node):
            if name in _SKIP_FIELDS:
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    self.walk(child)
        if scoped:
            self.scope.pop()

    def changes(self, node):
        out = []
        if isinstance(node, ast.Compare):
            for i, op in enumerate(node.ops):
                for new in _CMP_SWAP[type(op)]:
                    ops = list(node.ops)
                    ops[i] = new()
                    out.append(("ROR", _with(ops=ops)))
            out += self.constants(node, [("left", None)] + [
                ("comparators", i) for i in range(len(node.comparators))])
        elif isinstance(node, ast.BinOp) and type(node.op) in _BIN_SWAP:
            if not (_is_text(node.left) or _is_text(node.right)):
                out.append(("AOR", _with(op=_BIN_SWAP[type(node.op)]())))
                out += self.constants(node, [("left", None), ("right", None)])
        elif isinstance(node, ast.BoolOp):
            out.append(("LCR", _with(op=ast.Or() if isinstance(node.op, ast.And) else ast.And())))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            out.append(("NOT", lambda n: n.operand))
        elif isinstance(node, ast.Constant):
            new = _changed_constant(node)
            if new is not None and id(node) not in self.handled:
                out.append(("CRP", _with(value=new.value)))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in ("min", "max"):
            swapped = "max" if node.func.id == "min" else "min"
            out.append(("MMS", _with(func=ast.copy_location(
                ast.Name(swapped, ast.Load()), node.func))))
        elif isinstance(node, ast.AugAssign):
            if type(node.op) in _BIN_SWAP and not _is_text(node.value):
                out.append(("AOR", _with(op=_BIN_SWAP[type(node.op)]())))
            out.append(("SDL", _drop))
        elif isinstance(node, (ast.Raise, ast.Continue, ast.Break)):
            out.append(("SDL", _drop))
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            out.append(("SDL", _drop))
        elif isinstance(node, ast.Assign) and all(
                isinstance(t, (ast.Attribute, ast.Subscript)) for t in node.targets):
            out.append(("SDL", _drop))
        return out


    def constants(self, node, slots):
        """Constant changes judged at the operation that uses the constant.

        A different constant is not an infection by itself. ``age < 12`` and
        ``age < 13`` only disagree when age is 12.
        """
        out = []
        for name, i in slots:
            old = getattr(node, name) if i is None else getattr(node, name)[i]
            new = _changed_constant(old)
            if new is None:
                continue
            self.handled.add(id(old))

            def make(n, name=name, i=i, new=new):
                value = new
                if i is not None:
                    value = list(getattr(n, name))
                    value[i] = new
                return _with(**{name: value})(n)
            out.append(("CRP", make))
        return out


def _drop(node):
    return ast.copy_location(ast.Pass(), node)


# --- showing a mutant as source text --------------------------------------


class _Text:
    """Maps AST positions (utf-8 byte columns) to string offsets."""

    def __init__(self, source: str):
        self.source = source
        self.lines = source.splitlines(keepends=True)
        self.starts = [0]
        for line in self.lines:
            self.starts.append(self.starts[-1] + len(line))

    def offset(self, line: int, col: int) -> int:
        raw = self.lines[line - 1].encode("utf-8")[:col]
        return self.starts[line - 1] + len(raw.decode("utf-8"))

    def span(self, node) -> tuple[int, int]:
        return (self.offset(node.lineno, node.col_offset),
                self.offset(node.end_lineno, node.end_col_offset))

    def of(self, node) -> str:
        a, b = self.span(node)
        return self.source[a:b]


def _swap_between(text: _Text, left, right, old: str, new: str) -> tuple[int, int, str]:
    a, b = text.span(left)[1], text.span(right)[0]
    pattern = r"\s+".join(re.escape(w) for w in old.split())
    return a, b, re.sub(pattern, lambda _m: new, text.source[a:b], count=1)


def _operand_edits(text: _Text, old, new) -> list:
    return [(*text.span(a), ast.unparse(b)) for a, b in zip(old, new) if a is not b]


def _surgical(text: _Text, node, new) -> Optional[str]:
    """Rewrite only the changed token, keeping the author's formatting."""
    edits = []
    if isinstance(node, ast.Compare):
        operands = [node.left] + node.comparators
        for i, (o, n) in enumerate(zip(node.ops, new.ops)):
            if type(o) is not type(n):
                edits.append(_swap_between(text, operands[i], operands[i + 1],
                                           _CMP_TEXT[type(o)], _CMP_TEXT[type(n)]))
        edits += _operand_edits(text, operands, [new.left] + new.comparators)
    elif isinstance(node, ast.BinOp):
        if type(node.op) is not type(new.op):
            edits.append(_swap_between(text, node.left, node.right,
                                       _BIN_TEXT[type(node.op)], _BIN_TEXT[type(new.op)]))
        edits += _operand_edits(text, [node.left, node.right], [new.left, new.right])
    elif isinstance(node, ast.AugAssign) and isinstance(new, ast.AugAssign):
        edits.append(_swap_between(text, node.target, node.value,
                                   _BIN_TEXT[type(node.op)] + "=", _BIN_TEXT[type(new.op)] + "="))
    elif isinstance(node, ast.BoolOp):
        o, n = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
        edits += [_swap_between(text, a, b, o, n) for a, b in zip(node.values, node.values[1:])]
    elif isinstance(node, ast.Call):
        edits.append((*text.span(node.func), new.func.id))
    else:
        return None
    start, end = text.span(node)
    out, pos = "", start
    for a, b, replacement in edits:
        out += text.source[pos:a] + replacement
        pos = b
    return out + text.source[pos:end]


def _patched_source(text: _Text, node, new, wanted: str) -> str:
    """Source of the mutant. A candidate counts only if it parses to the mutated AST."""
    start, end = text.span(node)
    surgical = _surgical(text, node, new)
    candidates = [surgical, f"({surgical})"] if surgical else []
    candidates += [ast.unparse(new), f"({ast.unparse(new)})"]
    for c in candidates:
        patched = text.source[:start] + c + text.source[end:]
        try:
            if ast.dump(ast.parse(patched)) == wanted:
                return patched
        except SyntaxError:
            pass
    return text.source[:start] + candidates[-1] + text.source[end:]


class _ReplaceOne(ast.NodeTransformer):
    def __init__(self, target, new):
        self.target, self.new = target, new

    def visit(self, node):
        return self.new if node is self.target else self.generic_visit(node)


def patched_source(source: str, mutant_id: int) -> tuple[str, str]:
    """(mutant source, dump of the AST that source is meant to have)."""
    plan = _enumerate(source)
    m = plan.mutants[mutant_id - 1]
    node = plan.sites[m.site].node
    text = _Text(source)
    new = m.make(node)
    wanted = ast.dump(_ReplaceOne(node, new).visit(plan.tree))
    return _patched_source(text, node, new, wanted), wanted


def _enumerate(source: str) -> Plan:
    tree = ast.parse(source)
    finder = _Finder()
    finder.walk(tree)
    return Plan(source, tree, finder.sites, finder.mutants)


def build_plan(source: str) -> Plan:
    plan = _enumerate(source)
    old = source.splitlines()
    for m in plan.mutants:
        new = patched_source(source, m.id)[0].splitlines()
        grown = len(new) - len(old)
        m.before = "\n".join(old[m.line - 1:m.end_line])
        m.after = "\n".join(new[m.line - 1:m.end_line + grown])
    return plan


# --- runnable, instrumented code ------------------------------------------


def _hook(name: str, args: list, at: ast.AST) -> ast.Call:
    call = ast.Call(ast.Name(name, ast.Load()), args, [])
    return ast.fix_missing_locations(ast.copy_location(call, at))


class _Instrument(ast.NodeTransformer):
    def __init__(self, plan: Plan, mutant: Optional[Mutant]):
        chosen = [plan.sites[mutant.site]] if mutant else plan.sites
        self.sites = {id(s.node): s for s in chosen}
        self.mutant = mutant

    def visit(self, node):
        site = self.sites.get(id(node))
        node = self.generic_visit(node)
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            tick = ast.copy_location(ast.Expr(_hook("__cc_tick__", [], node.body[0])),
                                     node.body[0])
            node.body.insert(0, tick)
        if site is None:
            return node
        sid = ast.Constant(site.id)
        if site.kind == "stmt":
            reach = ast.copy_location(ast.Expr(_hook("__cc_reach__", [sid], node)), node)
            if not self.mutant:
                return [reach, node]
            new = self.mutant.make(node)
            return [reach] if isinstance(new, ast.Pass) else [reach, new]
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            # The search uses the operands to measure how close it is to a boundary.
            node = self.mutant.make(node) if self.mutant else node
            node.left = _hook("__cc_operand__", [sid, ast.Constant(0), node.left], node.left)
            right = node.comparators[0]
            node.comparators = [_hook("__cc_operand__", [sid, ast.Constant(1), right], right)]
            return _hook("__cc_probe__", [sid, node], node)
        new = self.mutant.make(node) if self.mutant else node
        return _hook("__cc_probe__", [sid, new], node)


def instrument(source: str, filename: str, mutant_id: Optional[int] = None):
    plan = _enumerate(source)
    mutant = plan.mutants[mutant_id - 1] if mutant_id else None
    tree = _Instrument(plan, mutant).visit(plan.tree)
    return compile(ast.fix_missing_locations(tree), filename, "exec", dont_inherit=True)
