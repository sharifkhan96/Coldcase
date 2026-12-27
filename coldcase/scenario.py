"""Call sequences: recorded from real tests, replayed, and written back out as tests.

A scenario is JSON data, so it can move between processes:

    {"steps": [{"do": ["new", "Rover"], "args": []},
               {"do": ["meth", 0, "drive"], "args": [[null, ["v", 5]]]}]}

Each argument is ``[keyword or null, term]``. A term is a plain value ``["v", 5]``,
an earlier result ``["ref", 0]``, an enum member, a container of terms, or a small
constructor expression such as ``["x", "Decimal('1.5')", "decimal", "Decimal"]``.
"""

from __future__ import annotations

import ast
import enum
import importlib
import inspect
import itertools
import types

from .runtime import Hang, instance_fields

_EXPR_TYPES = {("decimal", "Decimal"), ("datetime", "date"), ("datetime", "datetime"),
               ("datetime", "timedelta")}
_SCALARS = (int, float, str, bool, type(None))


class Unencodable(Exception):
    pass


class Api:
    """The callable surface of the module under test."""

    def __init__(self, module):
        self.module = module
        self.entries = {}       # code object -> (["func", name] | ["meth", cls, name] ..., fn)
        self.classes = {}
        for name, obj in list(vars(module).items()):
            if getattr(obj, "__module__", None) != module.__name__:
                continue
            if isinstance(obj, type):
                self.classes[name] = obj
                self._add_class(name, obj)
            elif callable(obj):
                self._add(["func", name], obj)

    def _add(self, target, fn):
        fn = inspect.unwrap(fn)
        code = getattr(fn, "__code__", None)
        if code is not None:
            self.entries.setdefault(code, (target, fn))

    def _add_class(self, cname, cls):
        for name, raw in list(vars(cls).items()):
            if isinstance(raw, (staticmethod, classmethod)):
                self._add(["static", cname, name], raw.__func__)
            elif isinstance(raw, property):
                self._add(["prop", cname, name], raw.fget)
            elif isinstance(raw, types.FunctionType):
                self._add(["new", cname] if name == "__init__" else ["meth", cname, name], raw)

    def describe(self) -> list[dict]:
        """Signatures, for the search to invent calls that no test makes."""
        out = []
        for target, fn in self.entries.values():
            try:
                params = list(inspect.signature(fn).parameters.values())
            except (TypeError, ValueError):
                continue
            if target[0] in ("new", "meth", "prop") or (
                    target[0] == "static" and params and params[0].name == "cls"):
                params = params[1:]
            args = []
            for p in params:
                if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
                    continue
                hint = "" if p.annotation is p.empty else (
                    p.annotation if isinstance(p.annotation, str)
                    else inspect.formatannotation(p.annotation).split(".")[-1]
                    if isinstance(p.annotation, type) else str(p.annotation))
                try:
                    default = encode(p.default, {}, self) if p.default is not p.empty else None
                except Unencodable:
                    default = None
                args.append({"name": p.name, "hint": hint, "default": default,
                             "optional": p.default is not p.empty,
                             "kw": p.kind is p.KEYWORD_ONLY})
            private = target[-1].startswith("_")
            out.append({"do": target, "qualname": fn.__qualname__, "params": args,
                        "private": private})
        for name, cls in self.classes.items():
            if cls.__init__ is object.__init__ and not issubclass(cls, enum.Enum):
                out.append({"do": ["new", name], "qualname": name, "params": [],
                            "private": False})
        return out

    def enums(self) -> dict:
        return {n: list(c.__members__) for n, c in self.classes.items()
                if issubclass(c, enum.Enum)}


def encode(v, refs, api):
    if type(v) in _SCALARS:
        if type(v) is int and v.bit_length() > 200:
            raise Unencodable
        return ["v", v]
    if id(v) in refs:
        return ["ref", refs[id(v)]]
    if isinstance(v, enum.Enum) and type(v).__name__ in api.classes:
        return ["enum", type(v).__name__, v.name]
    if type(v) in (list, tuple, set):
        return [type(v).__name__, [encode(x, refs, api) for x in v]]
    if type(v) is dict:
        return ["dict", [[encode(k, refs, api), encode(x, refs, api)] for k, x in v.items()]]
    key = (type(v).__module__, type(v).__name__)
    if key in _EXPR_TYPES:
        text = repr(v).replace("datetime.", "", 1) if key[0] == "datetime" else repr(v)
        if "tzinfo" not in text:
            return ["x", text, *key]
    raise Unencodable


class Recorder:
    """Turns the calls a test makes into a scenario, through the tracer's hooks."""

    def __init__(self, api: Api):
        self.api = api
        self.start()

    def start(self):
        self.steps, self.refs, self.alive, self.open = [], {}, [], None

    def _bind(self, obj, index):
        if type(obj).__name__ in self.api.classes and id(obj) not in self.refs:
            self.refs[id(obj)] = index
            self.alive.append(obj)      # keep it alive so its id is not reused

    def enter(self, frame):
        self.open = None
        entry = self.api.entries.get(frame.f_code)
        if entry is None:
            return
        target, fn = entry
        code, values = frame.f_code, frame.f_locals
        names = list(code.co_varnames[:code.co_argcount])
        kwonly = list(code.co_varnames[code.co_argcount:code.co_argcount + code.co_kwonlyargcount])
        rest = code.co_argcount + code.co_kwonlyargcount
        star = code.co_varnames[rest] if code.co_flags & 0x04 else None
        starstar = code.co_varnames[rest + bool(star)] if code.co_flags & 0x08 else None
        try:
            do = list(target)
            if target[0] in ("new", "meth", "prop"):
                me = values[names.pop(0)]
                if target[0] == "new":
                    do = ["new", type(me).__name__]
                    if do[1] not in self.api.classes:
                        return
                else:
                    if id(me) not in self.refs and type(me).__init__ is object.__init__ \
                            and type(me).__name__ in self.api.classes:
                        self.steps.append({"do": ["new", type(me).__name__], "args": []})
                        self._bind(me, len(self.steps) - 1)
                    do = [target[0], self.refs[id(me)], target[2]]
            elif target[0] == "static" and names and names[0] == "cls":
                names.pop(0)
            extra = list(values[star]) if star else []
            defaults = {p.name: p.default for p in inspect.signature(fn).parameters.values()
                        if p.default is not inspect.Parameter.empty}
            args, by_name = [], False
            for n in names + kwonly:
                v = values[n]
                if not extra and n in defaults and type(defaults[n]) is type(v) \
                        and defaults[n] == v:
                    by_name = True
                    continue
                args.append([n if by_name or n in kwonly else None, encode(v, self.refs, self.api)])
            args += [[None, encode(v, self.refs, self.api)] for v in extra]
            if starstar:
                args += [[k, encode(v, self.refs, self.api)] for k, v in values[starstar].items()]
            self.open = ({"do": do, "args": args}, values[code.co_varnames[0]]
                         if do[0] == "new" else None)
        except (Unencodable, KeyError, ValueError):
            self.open = None            # e.g. a mock argument: this call cannot be replayed

    def leave(self, _frame, value, exc):
        if self.open is None:
            return
        step, me = self.open
        self.open = None
        self.steps.append(step)
        if exc is None:
            self._bind(me if me is not None else value, len(self.steps) - 1)


# --- replay ---------------------------------------------------------------


def decode(term, env, module):
    kind = term[0]
    if kind == "v":
        return term[1]
    if kind == "ref":
        return env[term[1]]
    if kind == "enum":
        return getattr(getattr(module, term[1]), term[2])
    if kind == "dict":
        return {decode(k, env, module): decode(v, env, module) for k, v in term[1]}
    if kind == "x":
        source = importlib.import_module(term[2])
        call = ast.parse(term[1], mode="eval").body
        return getattr(source, term[3])(*[ast.literal_eval(a) for a in call.args],
                                        **{k.arg: ast.literal_eval(k.value) for k in call.keywords})
    return {"list": list, "tuple": tuple, "set": set}[kind](
        [decode(x, env, module) for x in term[1]])


def replay(module, scenario):
    """Run a scenario. Returns (observations, stop), where stop is None or [step, name]."""
    env, stop = [], None
    for i, step in enumerate(scenario["steps"]):
        do = step["do"]
        try:
            pos = [decode(t, env, module) for k, t in step["args"] if k is None]
            kws = {k: decode(t, env, module) for k, t in step["args"] if k is not None}
            if do[0] == "prop":
                result = getattr(env[do[1]], do[2])
            else:
                owner = module if do[0] in ("func", "new") else (
                    env[do[1]] if do[0] == "meth" else getattr(module, do[1]))
                result = getattr(owner, do[-1])(*pos, **kws)
            if isinstance(result, types.GeneratorType):
                result = list(itertools.islice(result, 200))
            elif inspect.iscoroutine(result):
                result.close()
                stop = [i, "<coroutine>"]
                break
        except Hang:
            stop = [i, "<hang>"]
            break
        except Exception as exc:
            stop = [i, type(exc).__name__]
            break
        env.append(result)
    observed = {}
    for i, value in enumerate(env):
        observed[(i, "")] = value
        if type(value).__module__ == module.__name__ and not isinstance(value, enum.Enum):
            for name, v in (instance_fields(value) or {}).items():
                if not name.startswith("_"):
                    observed[(i, name)] = v
    return observed, stop


def literal(v, module, depth=4) -> bool:
    if type(v) is float:
        return v == v and abs(v) != float("inf")
    if type(v) is int:
        return v.bit_length() < 200
    if type(v) in _SCALARS:
        return True
    if isinstance(v, enum.Enum):
        return getattr(module, type(v).__name__, None) is type(v)
    if type(v) in (list, tuple, set) and depth:
        return all(literal(x, module, depth - 1) for x in v)
    if type(v) is dict and depth:
        return all(literal(k, module, depth - 1) and literal(x, module, depth - 1)
                   for k, x in v.items())
    return False


def agree(a, b) -> bool:
    """Would ``assert b == a`` pass, given how tests are written out below?"""
    if a is None or type(a) is bool:
        return a is b
    if type(a) is float and type(b) in (int, float):
        return abs(a - b) <= max(2e-6 * abs(a), 1e-9)
    if isinstance(a, enum.Enum):
        return isinstance(b, enum.Enum) and (type(a).__name__, a.name) == (type(b).__name__, b.name)
    if type(a) is type(b) and type(a) in (list, tuple):
        return len(a) == len(b) and all(agree(x, y) for x, y in zip(a, b))
    if type(a) is dict and type(b) is dict:
        return len(a) == len(b) and all(
            any(agree(k, j) and agree(x, y) for j, y in b.items()) for k, x in a.items())
    try:
        return bool(a == b)
    except Exception:
        return False


def compare(module, original, mutated, allowed):
    """How a test could tell the two runs apart, or None.

    ``allowed`` holds the exceptions the module raises on purpose. Any other exception
    in the original means the input was nonsense, which proves nothing.
    """
    (oseen, ostop), (mseen, mstop) = original, mutated
    if ostop and ostop[1] not in allowed:
        return "invalid"
    if ostop:
        return None if ostop == mstop else {"raises": ostop[1], "step": ostop[0]}
    # Prefer the latest visible result: it reads best as the assertion of a test.
    for key in sorted(oseen, key=lambda k: (-k[0], k[1])):
        value = oseen[key]
        if not literal(value, module):
            continue
        if key not in mseen:
            if mstop and key[0] >= mstop[0]:
                return {"at": list(key), "expect": render_value(value), "float": type(value) is float,
                        "mutant": mstop[1]}
        elif not agree(value, mseen[key]):
            seen = mseen[key]
            return {"at": list(key), "expect": render_value(value), "float": type(value) is float,
                    "mutant": render_value(seen) if literal(seen, module) else type(seen).__name__}
    if mstop:
        return {"at": None, "mutant": mstop[1]}
    return None


# --- writing tests --------------------------------------------------------


def render_value(v) -> str:
    if isinstance(v, enum.Enum):
        return f"{type(v).__name__}.{v.name}"
    if type(v) in (list, tuple):
        inner = ", ".join(map(render_value, v))
        return f"[{inner}]" if type(v) is list else f"({inner}{',' if len(v) == 1 else ''})"
    if type(v) is dict:
        return "{" + ", ".join(f"{render_value(k)}: {render_value(x)}" for k, x in v.items()) + "}"
    if type(v) is set:
        return "{" + ", ".join(sorted(map(render_value, v))) + "}" if v else "set()"
    return repr(v)


def _render_term(t, names) -> str:
    kind = t[0]
    if kind == "v":
        return repr(t[1])
    if kind == "ref":
        return names[t[1]]
    if kind == "enum":
        return f"{t[1]}.{t[2]}"
    if kind == "x":
        return t[1]
    if kind == "dict":
        return "{" + ", ".join(f"{_render_term(k, names)}: {_render_term(v, names)}"
                               for k, v in t[1]) + "}"
    inner = ", ".join(_render_term(x, names) for x in t[1])
    if kind == "tuple":
        return f"({inner}{',' if len(t[1]) == 1 else ''})"
    return f"[{inner}]" if kind == "list" else (f"{{{inner}}}" if inner else "set()")


def refs_in(term) -> set:
    if term[0] == "ref":
        return {term[1]}
    if term[0] == "dict":
        return set().union(*[refs_in(k) | refs_in(v) for k, v in term[1]], set())
    if term[0] in ("list", "tuple", "set"):
        return set().union(*[refs_in(x) for x in term[1]], set())
    return set()


def step_refs(step) -> set:
    own = {step["do"][1]} if step["do"][0] in ("meth", "prop") else set()
    return own.union(*[refs_in(t) for _, t in step["args"]], set())


def render_test(scenario, check, name, note) -> dict:
    """{"code": test function, "names": names to import, "imports": extra imports}"""
    steps = scenario["steps"]
    used = set().union(*[step_refs(s) for s in steps], set())
    names, imports, varnames, taken = set(), set(), {}, set()
    body = [f'    """{note}"""']

    def collect(term):
        if term[0] == "enum":
            names.add(term[1])
        elif term[0] == "x":
            imports.add((term[2], term[3]))
        elif term[0] == "dict":
            for k, v in term[1]:
                collect(k), collect(v)
        elif term[0] in ("list", "tuple", "set"):
            for x in term[1]:
                collect(x)

    at = tuple(check["at"]) if check.get("at") else None
    for i, step in enumerate(steps):
        do = step["do"]
        for _, t in step["args"]:
            collect(t)
        args = ", ".join((f"{k}=" if k else "") + _render_term(t, varnames)
                         for k, t in step["args"])
        if do[0] in ("func", "new"):
            names.add(do[1])
            call = f"{do[1]}({args})"
        elif do[0] == "static":
            names.add(do[1])
            call = f"{do[1]}.{do[2]}({args})"
        else:
            call = f"{varnames[do[1]]}.{do[2]}" + ("" if do[0] == "prop" else f"({args})")
        if check.get("step") == i:
            body += [f"    with pytest.raises({check['raises']}):", f"        {call}"]
            names.add(check["raises"])
            break
        watched = at and at[0] == i
        if watched and i == len(steps) - 1 and i not in used and not at[1]:
            body.append(_assertion(call, check))
            break
        if i in used or watched:
            base = do[1].lower() if do[0] == "new" else "result"
            if base in names or base == do[-1]:
                base += "_"
            var, n = base, 2
            while var in taken:
                var, n = f"{base}{n}", n + 1
            taken.add(var)
            varnames[i] = var
            body.append(f"    {var} = {call}")
        else:
            body.append(f"    {call}")
    else:
        if at:
            body.append(_assertion(varnames[at[0]] + (f".{at[1]}" if at[1] else ""), check))
    if at:
        head = check["expect"].split(".")[0]
        if head.isidentifier() and head not in ("None", "True", "False"):
            names.add(head)
        for node in ast.walk(ast.parse(check["expect"], mode="eval")):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                names.add(node.value.id)
    return {"code": f"def {name}():\n" + "\n".join(body), "names": sorted(names),
            "imports": sorted(map(list, imports))}


def _assertion(subject, check) -> str:
    want = check["expect"]
    if want in ("None", "True", "False"):
        return f"    assert {subject} is {want}"
    if check.get("float"):
        return f"    assert {subject} == pytest.approx({want})"
    return f"    assert {subject} == {want}"
