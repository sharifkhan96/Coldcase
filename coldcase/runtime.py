"""What runs inside the program under test: probes, snapshots and the step recorder."""

from __future__ import annotations

import enum
import sys
import types
import zlib

MAX_STEPS = 4000        # recorded steps per test
MAX_PROBES = 400        # probe values kept per site and test (the checksum covers all)
_CO_OPTIMIZED = 0x1     # set on functions, not on module or class bodies
_REPR_MODULES = {"datetime", "decimal", "fractions", "uuid", "pathlib"}


class Hang(BaseException):
    """Raised when a loop runs far longer than it does in the original program."""


def snap(value, depth: int = 6, seen=()) -> str:
    """Describe a value without calling any user code and without memory addresses."""
    text = _snap(value, depth, seen)
    if len(text) > 400:
        text = f"{text[:300]}…#{zlib.crc32(text.encode('utf-8', 'replace')):08x}"
    return text


def _snap(v, depth, seen) -> str:
    t = type(v)
    if v is None or t in (bool, float, complex, str, bytes):
        return repr(v)
    if t is int:
        return repr(v) if v.bit_length() < 4000 else f"<int {hash(v)}>"
    if isinstance(v, enum.Enum):
        return f"{t.__name__}.{v._name_}"
    if isinstance(v, (type, types.FunctionType, types.BuiltinFunctionType, types.ModuleType)):
        return f"<{getattr(v, '__name__', t.__name__)}>"
    if id(v) in seen:
        return "<cycle>"
    if depth == 0:
        return "<…>"
    seen = seen + (id(v),)

    def sub(x):
        return _snap(x, depth - 1, seen)

    name = "" if t in (list, tuple, dict, set, frozenset) else t.__name__
    if isinstance(v, list):
        return f"{name}[{', '.join(map(sub, list.__iter__(v)))}]"
    if isinstance(v, tuple):
        inner = ", ".join(map(sub, tuple.__iter__(v)))
        return f"{name}({inner}{',' if len(v) == 1 else ''})"
    if isinstance(v, dict):
        return f"{name}{{{', '.join(f'{sub(k)}: {sub(x)}' for k, x in dict.items(v))}}}"
    if isinstance(v, (set, frozenset)):
        base = set if isinstance(v, set) else frozenset
        return f"{name}{{{', '.join(sorted(map(sub, base.__iter__(v))))}}}"
    if t.__module__ in _REPR_MODULES:
        return repr(v)
    if t.__module__.startswith("unittest.mock"):
        return f"<{t.__name__}>"
    fields = instance_fields(v)
    if fields is None:
        return f"<{t.__name__}>"
    return f"{t.__name__}({', '.join(f'{k}={sub(x)}' for k, x in fields.items())})"


def instance_fields(obj):
    """Instance attributes read directly, so properties and __getattr__ never run."""
    out, found = {}, False
    for cls in type(obj).__mro__:
        slots = cls.__dict__.get("__slots__", ())
        for name in (slots,) if isinstance(slots, str) else slots:
            member = cls.__dict__.get(name)
            if isinstance(member, types.MemberDescriptorType):
                found = True
                try:
                    out[name] = member.__get__(obj)
                except AttributeError:
                    pass
    try:
        out.update(object.__getattribute__(obj, "__dict__"))
        found = True
    except (AttributeError, TypeError):
        pass
    return out if found else None


class Runtime:
    """Receives everything the instrumented module reports."""

    def __init__(self, tick_limit: int = 2_000_000):
        self.tick_limit = tick_limit
        self.start()

    def start(self):
        self.ticks = 0
        self.hits = {}          # site id -> [checksum, count, [(call, step, value), ...]]
        self.operands = {}      # site id -> [left, right]
        self.distance = {}      # site id -> smallest |left - right| seen
        self.position = (-1, -1)

    def install(self, namespace: dict):
        namespace["__cc_probe__"] = self.probe
        namespace["__cc_reach__"] = self.reach
        namespace["__cc_tick__"] = self.tick
        namespace["__cc_operand__"] = self.operand

    def probe(self, sid, value):
        text = snap(value)
        hit = self.hits.setdefault(sid, [0, 0, []])
        hit[0] = zlib.crc32(text.encode("utf-8", "replace"), hit[0])
        hit[1] += 1
        if len(hit[2]) < MAX_PROBES:
            hit[2].append([*self.position, text])
        return value

    def reach(self, sid):
        self.probe(sid, None)

    def tick(self):
        self.ticks += 1
        if self.ticks > self.tick_limit:
            raise Hang(f"more than {self.tick_limit} loop iterations")

    def operand(self, sid, side, value):
        if side == 0:
            self.operands[sid] = value
        else:
            left = self.operands.get(sid)
            if type(left) in (int, float) and type(value) in (int, float):
                gap = abs(left - value)
                if gap == gap and gap < self.distance.get(sid, float("inf")):
                    self.distance[sid] = gap
        return value


class Tracer:
    """Records every step inside the module under test.

    A *call* here is one entry from the test into the module. Its steps are the
    executed lines with the local variables as they were just *before* each line,
    then one final step holding the variables on exit.
    """

    def __init__(self, runtime: Runtime, on_enter=None, on_exit=None):
        self.rt = runtime
        self.on_enter, self.on_exit = on_enter, on_exit
        self.start()

    def start(self):
        self.calls, self.depth, self.steps, self.raising = [], 0, 0, {}
        self.truncated = False

    def run_with(self, on: bool):
        sys.settrace(self._global if on else None)

    def _global(self, frame, event, _arg):
        if event != "call" or "__cc_probe__" not in frame.f_globals \
                or not frame.f_code.co_flags & _CO_OPTIMIZED:
            return None
        if self.depth == 0:
            self.calls.append({"func": frame.f_code.co_name, "steps": [],
                               "outcome": None, "after": {}})
            if self.on_enter:
                self.on_enter(frame)
        self.depth += 1
        self.rt.position = (len(self.calls) - 1, len(self.calls[-1]["steps"]))
        return self._local

    @staticmethod
    def _state(frame):
        return {k: snap(v) for k, v in dict(frame.f_locals).items()
                if not k.startswith((".", "__cc"))}

    def _step(self, frame, final=False):
        call = self.calls[-1]
        if self.steps >= MAX_STEPS:
            self.truncated = True
            return
        self.steps += 1
        self.rt.position = (len(self.calls) - 1, len(call["steps"]))
        # Dataclasses generate methods at run time; those have no line in the file.
        generated = frame.f_code.co_filename.startswith("<")
        call["steps"].append([frame.f_code.co_name, 0 if generated else frame.f_lineno, self.depth,
                              self._state(frame), final])

    def _local(self, frame, event, arg):
        if event == "line":
            self.raising.pop(id(frame), None)
            self._step(frame)
        elif event == "exception":
            self.raising[id(frame)] = arg[1] if isinstance(arg[1], BaseException) else arg[0]
        elif event == "return":
            exc = self.raising.pop(id(frame), None) if arg is None else None
            self._step(frame, final=True)
            self.depth -= 1
            if self.depth == 0:
                self._leave(frame, arg, exc)
        return self._local

    def _leave(self, frame, value, exc):
        call = self.calls[-1]
        if exc is not None:
            kind = exc if isinstance(exc, type) else type(exc)
            call["outcome"] = ["raise", f"{kind.__name__}: {exc}"]
        else:
            call["outcome"] = ["return", snap(value)]
        code = frame.f_code
        params = code.co_varnames[:code.co_argcount + code.co_kwonlyargcount]
        # Only objects the caller still holds can carry a difference out.
        for name in params:
            v = frame.f_locals.get(name)
            if not isinstance(v, (int, float, str, bytes, tuple, type(None))):
                call["after"][name] = snap(v)
        if self.on_exit:
            self.on_exit(frame, value, exc)
