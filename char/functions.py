"""The library's cells as the characterizer needs them: pins, kind and Liberty
functions, from cells/<node>/cells.json (written by cells/netlist.py). A cell's
Liberty function is made from its Python one and checked to agree on every input
(as ptm22's tools/liberty.py does)."""
import ast
import itertools
import json

import common

# Functions clearer written out than made from the Python ones.
SPELLED = {
    "MUX2_X1": {"X": "(A0&!S) | (A1&S)"},
    "MUX4_X1": {"X": "(A0&!S0&!S1) | (A1&S0&!S1) | (A2&!S0&S1) | (A3&S0&S1)"},
    "FA_X1": {"SUM": "A^B^CIN", "COUT": "(A&B) | (A&CIN) | (B&CIN)"},
    "TIEHI_X1": {"HI": "1"},
    "TIELO_X1": {"LO": "0"},
}


def liberty_function(expr):
    def walk(node):
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Constant):
            return "1" if node.value else "0"
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            inner = walk(node.operand)
            return f"!{inner}" if isinstance(node.operand, ast.Name) else f"!({inner})"
        if isinstance(node, ast.BoolOp):
            op = "&" if isinstance(node.op, ast.And) else "|"
            return op.join(walk(v) if isinstance(v, ast.Name) else f"({walk(v)})" for v in node.values)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            a, b = walk(node.left), walk(node.comparators[0])
            if isinstance(node.ops[0], ast.NotEq):
                return f"{a}^{b}"
            if isinstance(node.ops[0], ast.Eq):
                return f"!({a}^{b})"
        raise ValueError(f"no Liberty for {ast.dump(node)}")
    return walk(ast.parse(expr, mode="eval").body)


def same(python, liberty, inputs):
    # bitwise on 0/1: every compound part of these functions is in parentheses, so
    # Python's precedence of ~ & ^ | doesn't change their meaning
    as_python = liberty.replace("!", "~")
    for values in itertools.product((0, 1), repeat=len(inputs)):
        env = dict(zip(inputs, values))
        if bool(eval(python, {}, dict(env))) != bool(eval(as_python, {}, dict(env)) & 1):
            return False
    return True


def table(node_name):
    """{cell: {"kind", "inputs", "outputs": {pin: Liberty function}, "flop": bool}}."""
    cells = json.loads((common.ROOT / "cells" / node_name / "cells.json").read_text())
    out = {}
    for name, c in cells.items():
        if c["kind"] == "comb":
            outs = {}
            for pin, python in c["function"].items():
                lib = SPELLED.get(name, {}).get(pin) or liberty_function(python)
                if not same(python, lib, c["inputs"]):
                    raise SystemExit(f"{name}.{pin}: {lib} is not {python}")
                outs[pin] = lib
        elif c["kind"] in ("flop", "latch"):
            outs = {"Q": "IQ"}
        else:
            outs = {}
        out[name] = {"kind": c["kind"], "inputs": c["inputs"], "outputs": outs,
                     "flop": c["kind"] == "flop", "sequential": c["kind"] in ("flop", "latch")}
    return out
